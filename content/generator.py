import logging
import random
import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

import httpx

from config import OPENROUTER_API_KEY, OPENROUTER_MODEL, OPENROUTER_URL, FALLBACK_MODELS, PROXY_URL
from content.prompts import (
    SYSTEM_PROMPT, PREMIUM_SYSTEM_PROMPT, get_prompt, get_random_content_type,
    get_content_type_for_slot, get_rubric_tag, get_hashtags, get_min_words, get_premium_content_type, get_premium_prompt, get_premium_rubric_tag,
    get_premium_min_words,
)
from content.style_guide import (
    BANNED_PHRASES,
    MEDICAL_LIMITS,
    OPENING_VARIETY,
    STYLE_REMINDER,
)
from content.topic_pool import get_next_topic, get_next_premium_topic

logger = logging.getLogger(__name__)

TIMEOUT = 60
MAX_GENERATION_RETRIES = 2

# Words that appear in the disabled-medical list but are also needed to
# describe a *refusal* to give medical advice ("это не лечение"). Flagging
# them would make honest posts fail, so the style check ignores them.
BANNED_CHECK_EXCEPTIONS = {"лечение", "лечить", "вылечить", "диагноз"}


@dataclass
class PollPost:
    """A structured Telegram poll.

    Polls must be sent with send_poll, not as plain text: a text post with
    answer options on separate lines looks like a poll but has no buttons.
    """

    question: str
    options: List[str]
    intro: str = ""      # optional context shown above the poll
    hashtags: str = ""

    @property
    def context_text(self) -> str:
        """Text posted together with the poll (context + hashtags)."""
        parts = [p for p in (self.intro.strip(), self.hashtags.strip()) if p]
        return "\n\n".join(parts)


_FOREIGN_SCRIPT_RE = re.compile(
    r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af\u0600-\u06ff]"
)


def _has_foreign_script(text: str) -> bool:
    """Detect leaked CJK/Japanese/Korean/Arabic characters in Russian output."""
    return bool(text and _FOREIGN_SCRIPT_RE.search(text))


def _clean_text(text: str) -> str:
    """Remove markdown artifacts from generated text.

    The bot posts with parse_mode=None, so any markdown the model emits
    would show up in the channel as literal symbols. Em dashes and Russian
    quotation marks are left alone; only real markdown markers are stripped.
    """
    text = text.replace("```", "")
    text = re.sub(r"`([^`]*)`", r"\1", text)          # inline code
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)    # bold
    text = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"\1", text)  # italic
    text = re.sub(r"__([^_]+)__", r"\1", text)        # bold underscore
    text = text.replace("**", "").replace("~~", "").replace("*", "").replace("`", "")
    # Heading markers like "## Заголовок" — only when followed by a space,
    # so real hashtags (#нейронаука) survive.
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    lines = [line.strip() for line in text.splitlines()]
    cleaned = []
    prev_blank = False
    for line in lines:
        if not line:
            if not prev_blank:
                cleaned.append("")
            prev_blank = True
        else:
            cleaned.append(line)
            prev_blank = False
    return "\n".join(cleaned).strip()


def _banned_hits(text: str) -> list:
    """Return stylistic clichés found in the text (the 'sounds like a bot' tells).

    These trigger one regeneration attempt. Medical vocabulary is not checked
    here on purpose — see MEDICAL_LIMITS and _medical_notes.
    """
    lowered = text.lower()
    hits = []
    for phrase in BANNED_PHRASES:
        if phrase in BANNED_CHECK_EXCEPTIONS:
            continue
        if phrase in lowered:
            hits.append(phrase)
    return hits


def _medical_notes(text: str) -> list:
    """Advisory-only scan for medical framing (never blocks publication)."""
    lowered = text.lower()
    return [phrase for phrase in MEDICAL_LIMITS if phrase in lowered]


def _is_hashtag_line(line: str) -> bool:
    """True for lines that are basically only hashtags."""
    tokens = line.split()
    if not tokens:
        return False
    tags = [t for t in tokens if t.startswith("#")]
    return len(tags) >= max(2, len(tokens) - 1)


def _ensure_hashtags(text: str, content_type: str) -> str:
    """End the post with the rubric's hashtags, replacing whatever the model wrote.

    Left to itself the model mixes hashtags freely, so a supplement post could
    end up tagged #сон. Swapping in the rubric's own set keeps the channel's
    tagging consistent and makes every post findable by rubric.
    """
    tags = get_hashtags(content_type)
    if not tags:
        return text.rstrip()

    lines = text.rstrip().split("\n")
    while lines and (not lines[-1].strip() or _is_hashtag_line(lines[-1])):
        lines.pop()

    body = "\n".join(lines).rstrip()
    return f"{body}\n\n{tags}" if body else tags


def _hashtags_in(text: str) -> list:
    return re.findall(r"#[\w\u0400-\u04FF]+", text)


def count_words(text: str) -> int:
    """Count real words, ignoring the hashtag block and the HTML-ish artifacts.

    Hashtags must not count towards the length floor: a post could otherwise
    pass the completeness check on hashtags alone.
    """
    stripped = re.sub(r"#[\w\u0400-\u04FF]+", " ", text)
    stripped = re.sub(r"[-—–]{3,}", " ", stripped)
    return len(stripped.split())


def _is_complete(text: str, min_words: int = 40) -> bool:
    """Check if generated text looks complete (not truncated)."""
    if not text:
        return False

    word_count = count_words(text)
    if word_count < min_words:
        logger.warning("Text too short: %d words (min %d)", word_count, min_words)
        return False

    # Check if text ends with hashtags or proper punctuation
    stripped = text.rstrip()
    last_line = stripped.split("\n")[-1].strip()

    # Ends with hashtags (common pattern for TG posts)
    if re.search(r"#\S+$", last_line):
        return True

    # Ends with proper sentence-ending punctuation
    if stripped.endswith((".", "!", "?", ":", ")", "\u201d", "\u00ab")):
        return True

    # Last line is a single word without punctuation — likely cut off
    if len(last_line.split()) <= 2 and not last_line.endswith((".", "!", "?")):
        logger.warning("Text appears truncated, last line: %r", last_line[:60])
        return False

    logger.warning("Text completeness uncertain, last 30 chars: %r", stripped[-30:])
    return False


def _trim_incomplete_tail(text: str, min_words: int = 40) -> str:
    """Trim incomplete trailing content, keeping only complete paragraphs."""
    if not text:
        return text

    # Split into paragraphs (double newline separated)
    paragraphs = text.split("\n\n")

    # Find the last paragraph that ends with proper punctuation
    last_complete = len(paragraphs)
    for i in range(len(paragraphs) - 1, -1, -1):
        para = paragraphs[i].strip()
        if para and (para.endswith((".", "!", "?", ")", "\u201d")) or re.search(r"#\S+$", para)):
            last_complete = i + 1
            break

    trimmed = "\n\n".join(paragraphs[:last_complete])

    # If we trimmed too aggressively, return original rather than a stub
    if count_words(trimmed) < min_words:
        logger.warning("Trimming too aggressive (%d words), keeping original", count_words(trimmed))
        return text

    logger.info("Trimmed from %d to %d words", count_words(text), count_words(trimmed))
    return trimmed


def _add_rubric_tag(text: str, content_type: str) -> str:
    """Prepend a short rubric tag to the post if not already present."""
    tag = get_rubric_tag(content_type)
    if not tag:
        return text
    # Compare the rubric word, ignoring case, against the opening line
    first_line = text.split("\n", 1)[0].strip().lower()
    if tag.split()[-1] in first_line:
        return text
    return f"{tag}\n\n{text}"


def _style_variation() -> str:
    """Return a per-post nudge so consecutive posts don't open identically."""
    return f"\n\nДополнительно к тону: {random.choice(OPENING_VARIETY)}"


def _build_prompt(topic: str, base_prompt: str, hashtags: str = "") -> str:
    """Assemble the final user prompt: topic, rubric brief, style, hashtags."""
    parts = [
        f"ТЕМА ПОСТА: {topic}",
        "",
        base_prompt,
        "",
        "Напоминание, оно важнее привычек модели:",
        STYLE_REMINDER.strip(),
    ]
    if hashtags:
        parts += [
            "",
            f"В самом конце поста поставь эти хештеги одной строкой: {hashtags}",
        ]
    parts += [
        "",
        "Объём поста: строго 60–90 слов (максимум 100 слов). Пост должен читаться за 20–30 секунд с экрана смартфона. 2–3 коротких абзаца по 1–2 предложения.",
        "Никаких водянистых вступлений, докладов и лекторского тона. Пиши живо, ёмко, как живой человек в личном блоге.",
        "Тему сверху не пересказывай дословно и не копируй её формулировку как заголовок — "
        "перепиши её живой фразой своими словами.",
        "Пиши строго про указанную тему.",
        _style_variation(),
    ]
    return "\n".join(parts)


async def _generate_with_fallback(
    topic: str,
    content_type: str,
    base_prompt: str,
    system_prompt: str,
    min_words: int,
    max_tokens: int,
    premium: bool = False,
) -> Tuple[str, str]:
    """Shared generation pipeline: retries, fallbacks, style and tag checks."""
    hashtags = get_hashtags(content_type)
    prompt = _build_prompt(topic, base_prompt, hashtags)
    models = [OPENROUTER_MODEL] + list(FALLBACK_MODELS)
    kind = "premium type" if premium else "type"

    async def attempt_generation(model: str) -> Optional[str]:
        return await _call_openrouter(
            model, prompt, system_prompt=system_prompt, max_tokens=max_tokens
        )

    def finish(text: str, model: str, note: str = "") -> Tuple[str, str]:
        text = _trim_incomplete_tail(text, min_words) if note == "trimmed" else text
        text = _ensure_hashtags(text, content_type)
        medical = _medical_notes(text)
        if medical:
            logger.info("Medical-framing note for %s: %s (published as is)",
                        content_type, ", ".join(medical[:4]))
        if premium:
            tag = get_premium_rubric_tag(content_type)
            if tag and tag.split()[-1] not in text.split("\n", 1)[0].strip().lower():
                text = f"{tag}\n\n{text}"
        else:
            text = _add_rubric_tag(text, content_type)
        logger.info("Post ready [%s] via %s%s (%d words)",
                    content_type, model, f" [{note}]" if note else "", count_words(text))
        return content_type, text

    for model in models:
        for attempt in range(MAX_GENERATION_RETRIES + 1):
            logger.info("Trying model %s for %s %s, topic: %s (attempt %d)",
                        model, kind, content_type, topic[:40], attempt + 1)
            result = await attempt_generation(model)
            if not result:
                logger.info("Failed with %s (API error), trying next model", model)
                break  # API error — move to next model

            if _has_foreign_script(result):
                logger.warning("Foreign script/CJK detected in %s output (attempt %d), retrying",
                               model, attempt + 1)
                continue

            if not _is_complete(result, min_words):
                logger.warning("Incomplete text from %s (attempt %d), retrying",
                               model, attempt + 1)
                continue

            hits = _banned_hits(result)
            if hits:
                # Cliches are the main "written by a bot" tell. Retry once to
                # clean them up, then publish anyway rather than post nothing.
                logger.warning("Cliché check: %s in text from %s (attempt %d)",
                               ", ".join(hits[:4]), model, attempt + 1)
                if attempt < MAX_GENERATION_RETRIES:
                    continue

            return finish(result, model)

        logger.info("All attempts exhausted for %s, trying next model", model)

    # Last resort: accept a partially truncated post rather than skip the day.
    logger.warning("All models produced imperfect text, falling back to trimmed result")
    for model in models:
        result = await attempt_generation(model)
        if result and not _has_foreign_script(result) and count_words(result) >= min_words:
            return finish(result, model, note="trimmed")

    raise RuntimeError("All models failed to generate content")


POLL_MARKER = "ВАРИАНТЫ:"


def _is_question_line(line: str) -> bool:
    """True for the poll question, false for preamble or an answer option."""
    stripped = line.strip()
    if not stripped or len(stripped.split()) < 4:
        return False
    if "?" in stripped:
        return True
    return stripped.startswith(("\U0001f4ca", "\u2753", "\u2754"))


def _clean_option(line: str) -> str:
    """Turn a generated answer line into a bare poll option."""
    text = line.strip()
    # Срезаем маркеры списков (-, •, *, 1., 2)), но не ломаем числа вроде «6-7 часов»
    text = re.sub(r"^(?:(?:[-–—•*]|\d+[.)])\s*)+", "", text)
    text = re.sub(r"^[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]+\s*", "", text)  # leading emoji
    text = re.sub(r"^(?:(?:[-–—•*]|\d+[.)])\s*)+", "", text)
    text = text.strip(" .,;:—-")
    return text


_POLL_CTA_NOISE = (
    "голосуй", "проголосуй", "выбирай", "комментар", "напиши", "подпиш", "делись",
)


def _is_poll_noise_line(line: str) -> bool:
    """True for trailing hashtags or CTA sentences that must never become options."""
    low = line.lower()
    if "#" in line:
        return True
    if any(marker in low for marker in _POLL_CTA_NOISE):
        return True
    if line.rstrip().endswith("!") and len(line.split()) >= 3:
        return True
    return False


def _extract_poll_options_from_line(line: str) -> List[str]:
    """Extract 1 clean option, or split a single-line comma-separated list."""
    option = _clean_option(line)
    if not option or _is_poll_noise_line(option):
        return []

    # Защита от сбоя модели: «Спорт, Медитация, Сон, Чтение» в одной строке
    if "," in option or ";" in option:
        parts = [_clean_option(p) for p in re.split(r"[,;]+", option)]
        parts = [p for p in parts if p and not _is_poll_noise_line(p)]
        if 2 <= len(parts) <= 4 and all(len(p.split()) <= 4 for p in parts):
            return parts
        if len(parts) > 4 or len(option.split()) > 6:
            return []

    if len(option.split()) > 6:
        return []
    return [option]


def _parse_poll_text(text: str, content_type: str) -> Optional[PollPost]:
    """Build a PollPost from generated text.

    The model is asked for "ВОПРОС:", an optional context paragraph, the marker
    ВАРИАНТЫ: and 4 answer lines. Anything that does not fit that shape returns
    None, and the caller falls back to a retry.
    """
    if POLL_MARKER not in text or _has_foreign_script(text):
        logger.warning("Poll output invalid (no %s marker or foreign script)", POLL_MARKER)
        return None

    body, _, tail = text.partition(POLL_MARKER)
    question = ""
    intro_lines = []
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.upper().startswith("ВОПРОС:"):
            question = stripped.split(":", 1)[1].strip()
        elif not question and _is_question_line(stripped):
            question = stripped
        else:
            intro_lines.append(stripped)

    if not question:
        logger.warning("Poll output has no question")
        return None

    options = []
    seen_opts = set()
    for line in tail.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if _is_poll_noise_line(stripped):
            if options:
                break
            continue
        extracted = _extract_poll_options_from_line(stripped)
        if not extracted:
            continue
        for opt in extracted:
            key = opt.lower()
            if key in seen_opts:
                continue
            seen_opts.add(key)
            options.append(opt)
            if len(options) == 4:
                break
        if len(options) == 4:
            break

    if len(options) < 2:
        logger.warning("Poll output has only %d options", len(options))
        return None

    intro = " ".join(intro_lines).strip()
    return PollPost(
        question=question[:255],           # Telegram limit
        options=[opt[:100] for opt in options],  # Telegram limit per option
        intro=intro,
        hashtags=get_hashtags(content_type),
    )


async def generate_poll() -> Tuple[str, PollPost]:
    """Generate a native Telegram poll (question + options), not plain text."""
    content_type = "poll"
    topic = get_next_topic(content_type)
    prompt = _build_prompt(topic, get_prompt(content_type), hashtags="")
    models = [OPENROUTER_MODEL] + list(FALLBACK_MODELS)
    last_problem = "нет ответа"

    def build_poll(text: str) -> Optional[PollPost]:
        poll = _parse_poll_text(text, content_type)
        if poll is None:
            return None
        if _banned_hits(poll.question):
            logger.warning("Poll question contains a cliche, retrying")
            return None
        return poll

    for model in models:
        for attempt in range(MAX_GENERATION_RETRIES + 1):
            logger.info("Trying model %s for poll, topic: %s (attempt %d)",
                        model, topic[:40], attempt + 1)
            result = await _call_openrouter(model, prompt, max_tokens=800)
            if not result:
                last_problem = "модель не ответила"
                break

            poll = build_poll(result)
            if poll:
                logger.info("Poll ready via %s: %r (%d options)",
                            model, poll.question[:60], len(poll.options))
                return content_type, poll

            last_problem = "ответ не похож на опрос нужного вида"
            logger.warning("Poll output rejected (attempt %d), retrying", attempt + 1)

    raise RuntimeError(f"Poll generation failed: {last_problem}")


async def generate_content(content_type: Optional[str] = None) -> Tuple[str, "str | PollPost"]:
    """Generate a free-channel post. Returns (content_type, post).

    For every rubric except "poll" the post is a plain string. For "poll" it is
    a PollPost, so the caller can publish a real Telegram poll with buttons
    instead of a text post that merely looks like one.
    """
    if content_type is None:
        content_type = get_random_content_type()

    if content_type == "poll":
        return await generate_poll()

    topic = get_next_topic(content_type)
    return await _generate_with_fallback(
        topic=topic,
        content_type=content_type,
        base_prompt=get_prompt(content_type),
        system_prompt=SYSTEM_PROMPT,
        min_words=get_min_words(content_type),
        max_tokens=1600,
    )


async def generate_for_slot(hour: int) -> Tuple[str, str]:
    """Generate content appropriate for the given hour (MSK).

    Morning (before 10): protocol rubrics get double weight, the rest of
    the rotation (habits, supplements, health news, brain trivia) stays possible.
    Day/Evening: weighted random rotation.
    """
    content_type = get_content_type_for_slot(hour)
    return await generate_content(content_type)


async def generate_premium_content(content_type: Optional[str] = None) -> Tuple[str, str]:
    """Generate a premium post. Returns (content_type, post_text).

    Uses the premium topic pool, premium prompts and higher token limits.
    """
    if content_type is None:
        content_type = get_premium_content_type()

    topic = get_next_premium_topic(content_type)
    return await _generate_with_fallback(
        topic=topic,
        content_type=content_type,
        base_prompt=get_premium_prompt(content_type),
        system_prompt=PREMIUM_SYSTEM_PROMPT,
        min_words=get_premium_min_words(),
        max_tokens=2500,
        premium=True,
    )


async def generate_for_premium_slot(hour: int) -> Tuple[str, str]:
    """Generate premium content for the given hour."""
    content_type = get_premium_content_type()
    return await generate_premium_content(content_type)


async def check_api_health() -> list:
    """Probe every configured model with a tiny request.

    Returns a list of (status, model, detail) tuples. Used by /diagnose so a
    dead proxy or a wrong model id can be found without reading server logs.
    """
    results = []
    candidates = [OPENROUTER_MODEL] + list(FALLBACK_MODELS)
    for model in candidates:
        try:
            text = await _call_openrouter(
                model, "Ответь одним словом: работает", max_tokens=20
            )
        except Exception as exc:  # noqa: BLE001 - report any transport failure
            results.append(("error", model, f"{type(exc).__name__}: {exc}"[:120]))
            continue
        if text:
            results.append(("ok", model, text.replace("\n", " ")[:60]))
        else:
            results.append(("fail", model, "нет ответа или ошибка API"))
    return results


async def _call_openrouter(model: str, user_prompt: str, system_prompt: str = None, max_tokens: int = 1600) -> Optional[str]:
    """Call OpenRouter API and return generated text or None on failure."""
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://spectrmind.ru",
        "X-Title": "SpectrMind Bot",
    }
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt or SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.8,
        "max_tokens": max_tokens,
    }

    async with httpx.AsyncClient(timeout=TIMEOUT, proxy=PROXY_URL or None) as client:
        resp = await client.post(OPENROUTER_URL, json=payload, headers=headers)

        if resp.status_code == 429:
            logger.warning("Rate-limited by %s", model)
            return None
        if resp.status_code >= 400:
            logger.error("OpenRouter %s returned %d: %s", model, resp.status_code, resp.text[:300])
            return None

        try:
            data = resp.json()
        except ValueError:
            logger.error("OpenRouter %s returned non-JSON response", model)
            return None

        # OpenRouter can return an error object with HTTP 200
        api_error = data.get("error")
        if api_error:
            message = api_error.get("message") if isinstance(api_error, dict) else str(api_error)
            logger.warning("OpenRouter %s error: %s", model, str(message)[:200])
            return None

        choices = data.get("choices") or []
        if not choices:
            logger.warning("OpenRouter %s returned no choices", model)
            return None

        choice = choices[0]
        finish_reason = choice.get("finish_reason", "unknown")
        logger.info("Model %s finish_reason: %s", model, finish_reason)

        # If truncated by token limit, treat as failure to trigger retry
        if finish_reason == "length":
            logger.warning("Output truncated by token limit for %s", model)
            return None
        if finish_reason in ("content_filter", "error"):
            logger.warning("Output refused by %s (finish_reason=%s)", model, finish_reason)
            return None

        # message.content can be null (empty completion, refusal) or a list of
        # parts on some providers — never assume it is a string.
        content = (choice.get("message") or {}).get("content")
        if isinstance(content, list):
            content = " ".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        if not isinstance(content, str) or not content.strip():
            logger.warning("OpenRouter %s returned empty content (finish_reason=%s)",
                           model, finish_reason)
            return None

        cleaned = _clean_text(content)
        if _has_foreign_script(cleaned):
            logger.warning("OpenRouter %s leaked foreign/CJK characters — rejecting output", model)
            return None
        return cleaned

