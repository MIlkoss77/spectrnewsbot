"""Offline self-check for the SpectrMind content pipeline.

Runs the whole generation path with a stubbed OpenRouter call, so the
prompt/validation/rotation logic can be verified without network access.

Usage:
    python tools_selfcheck.py
"""
import asyncio
import hashlib
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from content import generator, topic_pool  # noqa: E402
import config  # noqa: E402
from content.prompts import (  # noqa: E402
    CONTENT_TYPES, PREMIUM_CONTENT_TYPES, PROMPTS, PREMIUM_PROMPTS, RUBRIC_TAGS,
    SYSTEM_PROMPT, PREMIUM_SYSTEM_PROMPT, DAY_EVENING_TYPES, get_content_type_for_slot,
    get_hashtags, get_min_words,
)

STATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".selfcheck_state")

# Captured before any test replaces generator._call_openrouter with a stub.
ORIGINAL_CALL_OPENROUTER = generator._call_openrouter

PASSED = []
FAILED = []


def check(name: str, condition: bool, detail: str = "") -> None:
    if condition:
        PASSED.append(name)
        print(f"  ok   {name}")
    else:
        FAILED.append(f"{name}{': ' + detail if detail else ''}")
        print(f"  FAIL {name}{': ' + detail if detail else ''}")


# A realistic, cliché-free post used to exercise the happy path.
GOOD_POST = """Кофе сразу после пробуждения кажется логичным. Кофеин блокирует аденозин — вещество, которое создаёт ощущение сонливости, и на короткое время это действительно работает.

Проблема в том, что аденозин никуда не девается. Он просто ждёт, пока кофеин перестанет занимать рецепторы, и потом накрывает сильнее.

В исследованиях по сну эффект заметнее у тех, кто пьёт кофе в первые 30 минут после подъёма: они дольше засыпают вечером и чаще просыпаются ночью. Отсрочка первой чашки на 60–90 минут помогает мягче.

Попробуйте на этой неделе подождать с кофе до конца первого рабочего часа. Заметили разницу к вечеру?

#нейронаука #сон #кофеин"""

SHORT_POST = "Короткий обрывок текста без концовки"

# Structured poll output, as the poll prompt requests it.
POLL_POST = """ВОПРОС: Как вы засыпаете чаще всего?

Засыпание — маркер состояния нервной системы.

ВАРИАНТЫ:
Быстро, за 10 минут
20-30 минут
Дольше часа
По-разному

Голосуй и напиши в комментариях, что помогает именно тебе."""

# Long-form fixture for the premium pipeline (needs >= 250 real words).
PREMIUM_POST = """Сколько часов вы спите в будни? Большинство отвечает «семь» и удивляется, почему к четвергу голова работает хуже, чем в понедельник. Разница между семью часами и восемью кажется мелочью, но именно на этом промежутке меняется работа памяти.

В экспериментах с ограничением сна участников делили на группы: одним давали спать по восемь часов, другим по шесть, третьим по четыре. Каждые сутки все проходили тесты на внимание и запоминание слов. Через две недели группа с восемью часами держала результат, группа с шестью теряла около четверти точности, группа с четырьмя падала почти вдвое.

Самое интересное в другом. Участники из группы шести часов оценивали своё состояние как нормальное. Они привыкли к новой планке и перестали замечать снижение. Это называют субъективной адаптацией: ощущение бодрости восстанавливается быстрее, чем реальные когнитивные функции.

Механизм связан с консолидацией памяти. Во время медленноволнового сна гиппокамп проигрывает дневной опыт и передаёт его в кору, где воспоминания закрепляются. Сократите сон на пару часов, и последний цикл, где как раз преобладает быстрый сон с медленными волнами, просто не состоится. Информация за день остаётся в промежуточном хранилище и частично теряется.

Что это значит на практике. Недельный долг по сну нельзя закрыть одной длинной ночью в субботу: исследования показывают, что внимание после отсыпания восстанавливается, а метаболические показатели и точность работы с текстом отстают. Устойчивее работает сдвиг времени отхода ко сну на тридцать минут и фиксированное время подъёма без исключений на выходных.

Есть и ограничение, о котором честно говорят сами авторы. Часть этих работ проводилась в лабораториях, где люди спали под датчиками в непривычных условиях, а участники были молодыми и здоровыми. Переносить выводы на всех подряд нельзя: индивидуальная потребность во сне колеблется от шести до девяти часов, и редкие люди переносят недосып заметно легче остальных.

Проверьте на себе простым способом. Если через пять минут после будильника вы снова засыпаете, а к обеду нужен второй кофе, чтобы просто читать, вы, скорее всего, недосыпаете. Попробуйте две недели ложиться на полчаса раньше, не меняя время подъёма, и посмотрите на разницу в конце второй недели.

#нейронаука #сон #память #исследования"""

STATS = {"calls": 0}


async def fake_good(model, user_prompt, system_prompt=None, max_tokens=1600):
    STATS["calls"] += 1
    return GOOD_POST


async def fake_short(model, user_prompt, system_prompt=None, max_tokens=1600):
    STATS["calls"] += 1
    return SHORT_POST


async def fake_poll(model, user_prompt, system_prompt=None, max_tokens=1600):
    STATS["calls"] += 1
    return POLL_POST


async def fake_premium(model, user_prompt, system_prompt=None, max_tokens=1600):
    STATS["calls"] += 1
    return PREMIUM_POST


class FakeResponse:
    def __init__(self, status_code=200, payload=None, bad_json=False):
        self.status_code = status_code
        self._payload = payload
        self._bad_json = bad_json

    @property
    def text(self):
        """The generator logs this on error responses."""
        if self._payload is None:
            return ""
        return json.dumps(self._payload, ensure_ascii=False)

    def json(self):
        if self._bad_json:
            raise ValueError("not json")
        return self._payload


class FakeClient:
    def __init__(self, response):
        self._response = response

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, *args, **kwargs):
        return self._response


def patch_response(response):
    generator.httpx.AsyncClient = lambda **kwargs: FakeClient(response)


class FakeBot:
    """Records what the publisher would send to Telegram."""

    def __init__(self):
        self.messages = []
        self.polls = []

    async def send_message(self, **kwargs):
        self.messages.append(kwargs)
        return None

    async def send_poll(self, **kwargs):
        self.polls.append(kwargs)
        return None


class FakeUser:
    def __init__(self, user_id=555, username="tester", first_name="Test"):
        self.id = user_id
        self.username = username
        self.first_name = first_name


class FakeMessage:
    """Minimal Message stand-in that records what the handler sends."""

    def __init__(self, user_id=555, text="/start"):
        self.from_user = FakeUser(user_id)
        self.text = text
        self.answers = []
        self.documents = []
        self.bot = None

    async def answer(self, text=None, **kwargs):
        self.answers.append({"text": text, **kwargs})

    async def answer_document(self, document=None, **kwargs):
        self.documents.append({"document": document, **kwargs})


async def main() -> int:
    print("1. Prompt and content-type wiring")
    for key in CONTENT_TYPES:
        check(f"prompt exists for {key}", key in PROMPTS)
        check(f"rubric tag exists for {key}", key in RUBRIC_TAGS)
        check(f"hashtags exist for {key}", bool(get_hashtags(key)))
        check(f"topic pool exists for {key}", bool(topic_pool.TOPIC_POOL.get(key)),
              "pool missing")
    for key in PREMIUM_CONTENT_TYPES:
        check(f"premium prompt exists for {key}", key in PREMIUM_PROMPTS)
    for key in DAY_EVENING_TYPES:
        check(f"rotation lists {key}", key in CONTENT_TYPES)

    print("\n2. Off-topic rubrics are reachable in the 09:00 slot")
    seen = set()
    for _ in range(4000):
        seen.add(get_content_type_for_slot(9))
    for key in ("supplement_recap", "health_news", "brain_curiosity"):
        check(f"{key} can be picked at 09:00", key in seen)
    check("protocols stay dominant at 09:00",
          len([1 for _ in range(2000) if get_content_type_for_slot(9) in ("micro_protocol", "morning_routine")]) > 600)

    print("\n3. Style rules actually reach the model prompt")
    check("system prompt bans cliches", "в современном мире" in SYSTEM_PROMPT)
    check("medical limits are enforced verbatim on supplements",
          "НЕ называешь дозы" in PROMPTS["supplement_recap"]
          and "пропейте курс" in PROMPTS["supplement_recap"])
    check("premium prompt has voice block", "умный друг" in PREMIUM_SYSTEM_PROMPT)
    check("supplement brief forbids dosing",
          "дозы" in PROMPTS["supplement_recap"] and "пропейте курс" in PROMPTS["supplement_recap"])

    print("\n4. Text cleaning keeps Russian punctuation")
    raw = "## Заголовок\n\nТекст **жирный** и *курсив*, `код`, тире — вот такое, кавычки «ёлочки».\n\n#хештег"
    cleaned = generator._clean_text(raw)
    check("heading markers removed", "## " not in cleaned)
    check("asterisks removed", "*" not in cleaned)
    check("backticks removed", "`" not in cleaned)
    check("em dash preserved", "—" in cleaned)
    check("guillemets preserved", "«ёлочки»" in cleaned)
    check("hashtag preserved", "#хештег" in cleaned)

    print("\n5. Completeness thresholds per rubric")
    check("poll is treated as short-form", get_min_words("poll") < get_min_words("micro_protocol"),
          f"poll={get_min_words('poll')} protocol={get_min_words('micro_protocol')}")
    check("news is shorter than research", get_min_words("health_news") < get_min_words("research_digest"))
    check("premium needs long-form", generator.get_premium_min_words() > get_min_words("research_digest"))
    check("hashtags do not count as words",
          generator.count_words("Текст один два.\n\n#бады #исследования #здоровье") == 3,
          str(generator.count_words("Текст один два.\n\n#бады #исследования #здоровье")))
    check("short text rejected", not generator._is_complete(SHORT_POST))
    check("good text accepted", generator._is_complete(GOOD_POST))
    check("truncated tail trimmed", generator._trim_incomplete_tail(
        GOOD_POST + "\n\nИ тут модель оборвалась на полуслов") != GOOD_POST + "\n\nИ тут модель оборвалась на полуслов")

    print("\n6. Cliché detection")
    check("clean post has no hits", generator._banned_hits(GOOD_POST) == [])
    check("cliche detected", "в современном мире" in generator._banned_hits("В современном мире это важно."))
    check("cancelerit detected", "является" in generator._banned_hits("Сон является важным фактором."))
    check("honest refusal is not a style hit", generator._banned_hits("Это не лечение и не диагноз.") == [])
    check("medical framing is advisory only",
          "дозировки" in generator._medical_notes("Дозировки подбирают индивидуально."))
    check("medical words do not block publishing", generator._banned_hits("Дозировки подбирают индивидуально.") == [])

    print("\n7. Hashtag normalisation")
    tagged = generator._ensure_hashtags("Текст без хештегов.", "supplement_recap")
    check("hashtags appended", "#бады" in tagged)
    replaced = generator._ensure_hashtags(GOOD_POST, "supplement_recap")
    check("model hashtags replaced by rubric set", "#бады" in replaced and "#сон" not in replaced)
    check("replacement does not leave duplicates", replaced.count("#бады") == 1)
    check("body text preserved", "Кофеин блокирует аденозин" in replaced)

    print("\n8. Full generation path (stubbed API)")
    if os.path.isdir(STATE_DIR):
        shutil.rmtree(STATE_DIR)
    os.makedirs(STATE_DIR, exist_ok=True)
    topic_pool.POOL_STATE_FILE = os.path.join(STATE_DIR, "topic_state.json")
    topic_pool.RECENT_TOPICS_FILE = os.path.join(STATE_DIR, "recent_topics.json")

    generator._call_openrouter = fake_good
    ctype, text = await generator.generate_content("supplement_recap")
    check("returns requested rubric", ctype == "supplement_recap")
    check("rubric tag prepended", text.split("\n", 1)[0].strip().lower().startswith("\U0001f9ea"))
    check("hashtags present", "#бады" in text)
    check("word count sane", len(text.split()) > 60)

    generator._call_openrouter = fake_poll
    ctype, poll = await asyncio.wait_for(generator.generate_content("poll"), timeout=30)
    check("poll rubric returns a PollPost", ctype == "poll" and isinstance(poll, generator.PollPost))
    check("poll has question and options", bool(poll.question) and len(poll.options) == 4)

    generator._call_openrouter = fake_short
    failed = False
    try:
        await generator.generate_content("brain_curiosity")
    except RuntimeError:
        failed = True
    check("stub short output exhausts retries and raises", failed)

    generator._call_openrouter = fake_premium
    ctype, text = await asyncio.wait_for(generator.generate_premium_content(), timeout=30)
    check("premium generation works", ctype in PREMIUM_CONTENT_TYPES)
    check("premium tag lowercase", "глубокий разбор" in text.lower() or "протокол+" in text.lower()
          or "дайджест" in text.lower())
    check("premium hashtags present", "#" in text.rstrip().split("\n")[-1])

    print("\n9. Topic rotation avoids identical topics")
    topics = [topic_pool.get_next_topic("health_news") for _ in range(12)]
    check("no duplicates in first rotation", len(set(topics)) == len(topics),
          f"{len(set(topics))}/{len(topics)} unique")
    state = json.load(open(topic_pool.POOL_STATE_FILE, encoding="utf-8"))
    check("rotation state persisted", "health_news" in state)

    print("\n10. Markdown never reaches a post")
    check("clean post stays clean",
          not re.search(r"(?<!\w)\*|`|^\s*#\s", generator._clean_text(GOOD_POST), re.M))

    print("\n11. Broken API responses never crash generation")
    # Sections 8-9 replaced _call_openrouter on the module with stubs, so the
    # real function has to be taken from source, not from the patched module.
    real_call = ORIGINAL_CALL_OPENROUTER
    real_client = generator.httpx.AsyncClient
    try:
        # OpenRouter can answer 200 with null content (observed with
        # deepseek/deepseek-v4-flash on the production server).
        patch_response(FakeResponse(200, {"choices": [{"message": {"content": None},
                                                      "finish_reason": "stop"}]}))
        check("null content returns None", await real_call("m", "p") is None)

        patch_response(FakeResponse(200, {"error": {"message": "model not found"}}))
        check("200 with error object returns None", await real_call("m", "p") is None)

        patch_response(FakeResponse(200, {}))
        check("missing choices returns None", await real_call("m", "p") is None)

        patch_response(FakeResponse(404, {"error": {"message": "no endpoints"}}))
        check("404 returns None", await real_call("m", "p") is None)

        patch_response(FakeResponse(200, None, bad_json=True))
        check("non-JSON returns None", await real_call("m", "p") is None)

        patch_response(FakeResponse(200, {"choices": [{"message": {"content": ""},
                                                      "finish_reason": "content_filter"}]}))
        check("refused completion returns None", await real_call("m", "p") is None)

        patch_response(FakeResponse(200, {"choices": [{
            "message": {"content": [{"type": "text", "text": "Частичный ответ."}]},
            "finish_reason": "stop"}]}))
        check("list content is joined", (await real_call("m", "p")) == "Частичный ответ.")

        patch_response(FakeResponse(200, {"choices": [{
            "message": {"content": "Нейроны работают 的 быстро и чётко."},
            "finish_reason": "stop"}]}))
        check("CJK/Chinese leak is rejected by API wrapper", await real_call("m", "p") is None)
        check("foreign script detector catches Chinese", generator._has_foreign_script("Тест 的 тест"))
        check("foreign script detector allows Russian and Latin",
              not generator._has_foreign_script("Тест Nature и HRV — всё ок."))
    finally:
        generator.httpx.AsyncClient = real_client
        generator._call_openrouter = real_call

    print("\n12. Poll rendering goes through send_poll, not text")
    poll_text = """ВОПРОС: Сколько часов вы спите в среднем?

Сон — базовая функция, от которой зависит почти всё остальное.

ВАРИАНТЫ:
До 6 часов
6-7 часов
7-8 часов
Больше 9 часов

Голосуй и расскажи в комментариях, как у тебя с режимом."""

    poll = generator._parse_poll_text(poll_text, "poll")
    check("poll parsed", poll is not None)
    check("question extracted", poll.question == "Сколько часов вы спите в среднем?",
          repr(poll.question))
    check("four options extracted", len(poll.options) == 4, str(poll.options))
    check("numeric range options keep digits",
          poll.options == ["До 6 часов", "6-7 часов", "7-8 часов", "Больше 9 часов"],
          str(poll.options))
    check("options have no bullets or emoji",
          all(not re.match(r"^(?:[-–—•*]|\d+[.)]|[\U0001F300-\U0001FAFF\u2600-\u27BF])", o) for o in poll.options),
          str(poll.options))
    check("invitation line is not an option",
          not any("комментар" in o.lower() for o in poll.options))
    check("intro captured", "базовая функция" in poll.intro)
    check("hashtags attached to poll", "#" in poll.hashtags)

    broken = generator._parse_poll_text("Просто текст без структуры опроса.", "poll")
    check("malformed poll rejected", broken is None)
    few = generator._parse_poll_text("ВОПРОС: Тест?\n\nВАРИАНТЫ:\nДа\n", "poll")
    check("poll with one option rejected", few is None)

    collapsed_poll = generator._parse_poll_text(
        "ВОПРОС: Как ты расслабляешься?\n\nВАРИАНТЫ:\nСпорт, Медитация, Сон, Чтение\nПроголосуй прямо сейчас! #восстановление #релаксация",
        "poll",
    )
    check("comma-collapsed poll options are split cleanly",
          collapsed_poll is not None and len(collapsed_poll.options) == 4,
          str(collapsed_poll.options if collapsed_poll else None))
    check("CTA and hashtag line never becomes a poll option",
          collapsed_poll is not None and not any("#" in o or "голосуй" in o.lower() for o in collapsed_poll.options))

    only_one_and_cta = generator._parse_poll_text(
        "ВОПРОС: Работает ли?\n\nВАРИАНТЫ:\nДа\nПроголосуй прямо сейчас! #опрос",
        "poll",
    )
    check("single real option + CTA noise line is rejected", only_one_and_cta is None)
    check("question detection rejects short lines",
          not generator._is_question_line("Да"))
    check("question detection accepts a question",
          generator._is_question_line("Сколько часов вы спите?"))

    print("\n13. Publisher sends polls and attaches CTA buttons")
    import scheduler as sched

    bot = FakeBot()
    await sched.send_post(bot, "poll", poll, with_cta=False)
    check("one context message sent", len(bot.messages) == 1)
    check("one poll sent", len(bot.polls) == 1)
    check("poll carries question", bot.polls[0]["question"] == poll.question)
    check("poll carries 4 options", len(bot.polls[0]["options"]) == 4)
    check("poll is anonymous single-choice",
          bot.polls[0]["is_anonymous"] is True and bot.polls[0]["allows_multiple_answers"] is False)

    bot = FakeBot()
    await sched.send_post(bot, "micro_protocol", GOOD_POST, with_cta=True)
    check("text post uses send_message", len(bot.messages) == 1 and not bot.polls)
    check("CTA text attached", "21-дневный протокол" in bot.messages[0]["text"])
    check("buttons attached to text post", bot.messages[0]["reply_markup"] is not None)

    bot = FakeBot()
    await sched.send_post(bot, "micro_protocol", GOOD_POST, with_cta=False)
    check("no CTA when not a CTA post", "21-дневный протокол" not in bot.messages[0]["text"])

    print("\n13b. Carousel rebrand & asterisk rendering")
    from carousel_tool import carousel_ai
    from carousel_tool.spectr_carousel_generator import SpectrCarouselGenerator
    fb = carousel_ai._get_fallback_deck({"title": "Тест"})
    check("carousel topics avoid soviet framing",
          all("совет" not in t["title"].lower() and "ссср" not in t["title"].lower() for t in carousel_ai.CAROUSEL_TOPICS))
    check("carousel fallback avoids soviet framing",
          "совет" not in str(fb).lower() and "ссср" not in str(fb).lower())
    fb_chol = carousel_ai._get_fallback_deck({"title": "холестерол"})
    check("custom topic fallback keeps requested topic instead of coffee",
          "холестерол" in fb_chol["slides"][0]["title"].lower()
          and "кофе" not in fb_chol["slides"][0]["title"].lower()
          and "холестерол" in fb_chol["caption"].lower())
    parsed_noisy = carousel_ai._parse_carousel_json(
        'Вот JSON:\n```json\n{"slides": [{"type": "cover",},], "topic": "холестерол",}\n```'
    )
    check("carousel json parser handles fences and trailing commas",
          parsed_noisy is not None and parsed_noisy.get("topic") == "холестерол")
    short_bad_cap = "Холестерин — это не просто слово. Он может *строить* или *разрушать* мозг."
    rich_cap = carousel_ai._finalize_carousel_caption(fb_chol, "холестерол", short_bad_cap)
    check("short caption is expanded with emoji, hashtags and no asterisks",
          "*" not in rich_cap and "#" in rich_cap and "🧠" in rich_cap and len(rich_cap) >= 350,
          f"len={len(rich_cap)}")
    norm_custom = carousel_ai.normalize_deck({
        "meta": {"issue_code": "ВЫПУСК №11", "classification": "РАЗБОР"},
        "slides": [
            {"type": "cover", "title": "Тест", "subtitle": "Подзаголовок"},
            {"type": "content", "title": "Факт 1", "body": "Текст"},
            {"type": "content", "title": "Факт 2", "body": "Текст"},
            {"type": "protocol", "title": "3 шага", "steps": [
                {"code": "01 // *ПИТАНИЕ*", "heading": "Диета с *оптимальным* липидным профилем", "text": "Тест *акцента*."},
                {"code": "02 // ДВИЖЕНИЕ", "heading": "Регулярная *нагрузка*", "text": "Тест."},
                {"code": "03 // СОН", "heading": "Качественный *сон*", "text": "Тест."},
            ]},
            {"type": "cta"},
        ],
    }, "Тест")
    check("normalized slide badges strip stray asterisks",
          "*" not in norm_custom["slides"][3]["steps"][0]["code"])
    rendered_files = SpectrCarouselGenerator(theme="cyan").render_deck(
        norm_custom, output_dir=os.path.join(STATE_DIR, "carousel_rebrand_test")
    )
    check("carousel renders all 5 slides cleanly", len(rendered_files) == 5)

    print("\n14. CTA buttons and rotation")
    kb = sched.build_keyboard(with_pay_buttons=True)
    kb_urls = [btn.url for row in kb.inline_keyboard for btn in row]
    check("CTA keyboard leads to the bot buy flow", f"{config.BOT_LINK}?start=buy" in kb_urls)
    check("free-channel invite is off by default",
          config.CHANNEL_LINK not in kb_urls and config.SHOW_CHANNEL_BUTTON is False)

    # Same call with the channel button switched on — the flag is read from
    # config at import time, so patch it on the scheduler module.
    sched.SHOW_CHANNEL_BUTTON = True
    try:
        kb_on = sched.build_keyboard(with_pay_buttons=True)
        urls_on = [btn.url for row in kb_on.inline_keyboard for btn in row]
        check("channel button appears when enabled", config.CHANNEL_LINK in urls_on)
    finally:
        sched.SHOW_CHANNEL_BUTTON = False

    plain_kb = sched.build_keyboard(with_pay_buttons=False)
    check("plain posts carry no keyboard at all", plain_kb is None,
          repr(plain_kb))

    texts = {config.get_cta_text(i) for i in range(len(config.CTA_VARIANTS))}
    check("CTA variants differ", len(texts) == len(config.CTA_VARIANTS))
    check("CTA variants mention the pain",
          all(any(w in t for w in ("тревог", "сон", "стресс", "голов")) for t in texts))
    check("CTA variants name the bot", all(config.BOT_USERNAME in t for t in texts))
    check("CTA offers the 21-day protocol", all("21-дневный" in t for t in texts))
    check("CTA cycles", config.get_cta_text(len(config.CTA_VARIANTS)) == config.get_cta_text(0))

    print("\n15. Startup post is silent by default")
    check("STARTUP_POST defaults to false", config.STARTUP_POST is False)

    bot = FakeBot()
    await sched.send_post(bot, "micro_protocol", GOOD_POST, with_cta=False, with_buttons=False)
    check("bare post has no text CTA", "21-дневный" not in bot.messages[0]["text"])
    check("bare post has no buttons", bot.messages[0]["reply_markup"] is None)

    bot = FakeBot()
    await sched.send_post(bot, "micro_protocol", GOOD_POST, with_cta=False, with_buttons=True)
    check("plain scheduled post also has no keyboard", bot.messages[0]["reply_markup"] is None)

    print("\n16. Воронка: /start выдаёт гайд и три кнопки")
    import database
    import handlers as handlers_module

    check("PDF гайда существует", os.path.exists(config.PDF_PATH), config.PDF_PATH)

    guide_kb = config.build_lead_magnet_keyboard()
    guide_rows = guide_kb.inline_keyboard if guide_kb else []
    check("под гайдом три кнопки", len(guide_rows) == 3, str(len(guide_rows)))
    labels = [row[0].text for row in guide_rows]
    urls = [row[0].url for row in guide_rows]
    check("первая кнопка — бесплатный канал", "Бесплатный канал" in labels[0])
    check("вторая кнопка — закрытый канал с ценой",
          "Закрытый канал" in labels[1] and bool(config.PAID_CHANNEL_PRICE))
    check("третья кнопка — нейрогайд с ценой",
          "нейрогайд" in labels[2].lower() and bool(config.NEUROGUIDE_PRICE))
    check("кнопки ведут на разные цели", len(set(urls)) == 3, str(urls))

    db_file = os.path.join(STATE_DIR, "subscribers_test.db")
    if os.path.exists(db_file):
        os.remove(db_file)

    real_db_path = config.DB_PATH
    handlers_module.DB_PATH = db_file
    try:
        await database.init_db(db_file)

        # Голый /start без метки по умолчанию сразу открывает сценарий /buy
        default_msg = FakeMessage()
        await handlers_module.cmd_start(default_msg)
        default_kb = default_msg.answers[0]["reply_markup"].inline_keyboard
        default_labels = [row[0].text for row in default_kb]
        check("голый /start по умолчанию открывает оффер /buy",
              not default_msg.documents and len(default_msg.answers) == 1)
        check("на старте по умолчанию есть кнопка полного курса 1990",
              any("1990" in lbl or "1 990" in lbl for lbl in default_labels))
        check("подписчик записан в базу",
              await database.get_subscriber_count(db_file) == 1)

        # Повторный /start не должен создавать дубль
        await handlers_module.cmd_start(FakeMessage())
        check("повторный /start не дублирует подписчика",
              await database.get_subscriber_count(db_file) == 1)

        # ?start=ig выдаёт бесплатный PDF-гайд и 1 кнопку канала
        ig_msg = FakeMessage(text="/start ig")
        await handlers_module.cmd_start(ig_msg)
        check("гайд отправлен документом по ?start=ig", len(ig_msg.documents) == 1)
        check("есть приветствие перед гайдом", len(ig_msg.answers) == 1)
        check("подпись гайда упоминает протокол",
              "Управление префронтальной корой" in (ig_msg.documents[0].get("caption") or ""))
        check("к гайду прикреплены кнопки",
              ig_msg.documents[0].get("reply_markup") is not None)
        ig_rows = ig_msg.documents[0]["reply_markup"].inline_keyboard
        check("по ?start=ig под гайдом только кнопка канала", len(ig_rows) == 1)

        # ?start=buy и /buy открывают меню покупки с кнопками оплаты
        buy_msg = FakeMessage(text="/start buy")
        await handlers_module.cmd_start(buy_msg)
        buy_kb = buy_msg.answers[0]["reply_markup"].inline_keyboard
        buy_labels = [row[0].text for row in buy_kb]
        check("по ?start=buy не шлёт сразу PDF, а открывает оффер", not buy_msg.documents and len(buy_msg.answers) == 1)
        check("в меню ?start=buy есть кнопка оплаты полного курса",
              any("1990" in lbl or "1 990" in lbl for lbl in buy_labels))
        check("в меню ?start=buy есть кнопка подписки в клуб",
              any("SPECTR CLUB" in lbl for lbl in buy_labels))
        check("в меню ?start=buy есть кнопка бесплатного мини-гайда",
              any(row[0].callback_data == "get_free_guide" for row in buy_kb))

        cmd_buy_msg = FakeMessage(text="/buy")
        await handlers_module.cmd_buy(cmd_buy_msg)
        check("команда /buy открывает меню покупки",
              len(cmd_buy_msg.answers) == 1 and cmd_buy_msg.answers[0]["reply_markup"] is not None)

        # Отсутствующий PDF не должен ронять бота при выдаче лид-магнита
        handlers_module.PDF_PATH = os.path.join(STATE_DIR, "нет-такого.pdf")
        broken = FakeMessage(text="/start ig")
        await handlers_module.cmd_start(broken)
        check("без PDF бот отвечает и не падает",
              len(broken.answers) == 1 and not broken.documents)
    finally:
        handlers_module.DB_PATH = real_db_path
        handlers_module.PDF_PATH = config.PDF_PATH

    print("\n17. Один бот на один токен")
    check("описание токена не падает", bool(config.describe_token(config.BOT_TOKEN)))
    check("чужой токен описывается отдельно",
          "id 123" in config.describe_token("123:abc"))

    print("\n18. Robokassa: подпись по документации и уникальность InvId")
    # Проверяем формулу на известных значениях, независимо от .env на машине.
    real = (config.ROBOKASSA_MERCHANT_LOGIN, config.ROBOKASSA_PASSWORD_1)
    config.ROBOKASSA_MERCHANT_LOGIN = "Spectrmind"
    config.ROBOKASSA_PASSWORD_1 = "testpassword12345678"
    try:
        from urllib.parse import parse_qs, urlparse

        link = config.build_robokassa_link(
            "1990.00", "Полный нейрогайд", invoice_id=1001, user_id=555
        )
        query = parse_qs(urlparse(link).query)
        expected = hashlib.md5(
            b"Spectrmind:1990.00:1001:testpassword12345678:Shp_user=555"
        ).hexdigest()
        check("подпись разового платежа совпадает с документацией",
              query.get("SignatureValue", [""])[0] == expected)
        check("сумма приведена к формату Robokassa", query.get("OutSum", [""])[0] == "1990.00")
        check("номер заказа в ссылке", query.get("InvId", [""])[0] == "1001")
        check("Shp_user передаётся для выдачи доступа",
              query.get("Shp_user", [""])[0] == "555")
        check("ссылка ведёт на форму оплаты",
              link.startswith("https://auth.robokassa.ru/Merchant/Index.aspx?"))

        sub = config.build_robokassa_link(
            "990.00", "SPECTR CLUB", invoice_id=2002, user_id=555, recurring=True
        )
        sub_query = parse_qs(urlparse(sub).query)
        expected_sub = hashlib.md5(
            b"Spectrmind:990.00:2002:Recurring=true:testpassword12345678:Shp_user=555"
        ).hexdigest()
        check("подпись подписки учитывает Recurring",
              sub_query.get("SignatureValue", [""])[0] == expected_sub)
        check("подписка помечена как recurring",
              sub_query.get("Recurring", [""])[0] == "true")

        plain = config.build_robokassa_link("1990.00", "Гайд", invoice_id=3003)
        plain_query = parse_qs(urlparse(plain).query)
        check("без user_id Shp_user не передаётся", "Shp_user" not in plain_query)

        ids = [config._next_invoice_id() for _ in range(5000)]
        check("InvId уникален без повторов", len(set(ids)) == len(ids),
              f"{len(set(ids))}/{len(ids)} уникальных")
        check("InvId монотонно растёт", all(b > a for a, b in zip(ids, ids[1:])))
        check("InvId в лимите Robokassa", max(ids) < 2 ** 63)

        keyboard = config.build_lead_magnet_keyboard(user_id=555)
        urls = [row[0].url for row in keyboard.inline_keyboard]
        check("кнопка оплаты содержит Shp_user",
              any("Shp_user=555" in url for url in urls))
    finally:
        config.ROBOKASSA_MERCHANT_LOGIN, config.ROBOKASSA_PASSWORD_1 = real

    print("\n19. Источник подписчика из ссылки ?start=ig")
    db_file2 = os.path.join(STATE_DIR, "sources_test.db")
    if os.path.exists(db_file2):
        os.remove(db_file2)
    handlers_module.DB_PATH = db_file2
    try:
        await database.init_db(db_file2)

        class SourcedMessage(FakeMessage):
            def __init__(self, text, user_id=555):
                super().__init__(user_id=user_id, text=text)

        check("метка разбирается", handlers_module._start_source(
            SourcedMessage("/start ig")) == "ig")
        check("метка с подчёркиванием", handlers_module._start_source(
            SourcedMessage("/start ig_bio")) == "ig_bio")
        check("без метки — пусто", handlers_module._start_source(
            SourcedMessage("/start")) == "")
        check("лишние пробелы обрезаются", handlers_module._start_source(
            SourcedMessage("/start   yt  ")) == "yt")
        check("длинная метка обрезается", len(handlers_module._start_source(
            SourcedMessage("/start " + "x" * 200))) == 64)

        await handlers_module.cmd_start(SourcedMessage("/start ig", user_id=1001))
        await handlers_module.cmd_start(SourcedMessage("/start yt", user_id=1002))
        stats = await database.get_source_stats(db_file2)
        by_source = {row["source"]: row["count"] for row in stats}
        check("инста учтена", by_source.get("ig") == 1, str(by_source))
        check("ютуб учтён", by_source.get("yt") == 1, str(by_source))

        # Повторный /start без метки не должен затирать известный источник
        await handlers_module.cmd_start(SourcedMessage("/start", user_id=1003))
        stats = await database.get_source_stats(db_file2)
        by_source = {row["source"]: row["count"] for row in stats}
        check("источник не затирается пустой меткой",
              by_source.get("ig") == 1 and by_source.get("без метки") == 1,
              str(by_source))
        check("подписчиков всего трое",
              await database.get_subscriber_count(db_file2) == 3)

        # Тот же человек с меткой: запись обновляется, а не дублируется
        await handlers_module.cmd_start(SourcedMessage("/start reels", user_id=1003))
        check("повторный вход не создаёт дубль",
              await database.get_subscriber_count(db_file2) == 3)
        stats = await database.get_source_stats(db_file2)
        by_source = {row["source"]: row["count"] for row in stats}
        check("известный источник обновляется на новый",
              by_source.get("reels") == 1 and "без метки" not in by_source,
              str(by_source))
    finally:
        handlers_module.DB_PATH = real_db_path

    print("\n20. Автоворонка дожима (funnel.py)")
    from datetime import datetime, timezone, timedelta
    import aiosqlite
    import funnel

    # 1. build_welcome_keyboard
    welcome_kb = config.build_welcome_keyboard()
    w_rows = welcome_kb.inline_keyboard if welcome_kb else []
    check("welcome-кнопка содержит только 1 ссылку", len(w_rows) == 1)
    check("welcome-кнопка ведёт на канал", "Бесплатный канал" in w_rows[0][0].text)

    # 2. Расчёт таймингов
    fixed_time = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    ts1, ts2, ts3 = funnel.calculate_step_timestamps(fixed_time)
    dt1 = datetime.fromtimestamp(ts1, tz=timezone.utc)
    dt2 = datetime.fromtimestamp(ts2, tz=timezone.utc)
    dt3 = datetime.fromtimestamp(ts3, tz=timezone.utc)
    check("шаг 1 ровно через 15 минут", dt1 == fixed_time + timedelta(minutes=15))
    msk_dt2 = dt2.astimezone(funnel.MSK_TZ)
    expected_next_day = (fixed_time.astimezone(funnel.MSK_TZ) + timedelta(days=1)).day
    check("шаг 2 на следующий день в 14:00 МСК", msk_dt2.day == expected_next_day and msk_dt2.hour == 14 and msk_dt2.minute == 0)
    check("шаг 3 ровно через 48 часов", dt3 == fixed_time + timedelta(hours=48))
    check("шаги упорядочены по времени", ts1 < ts2 < ts3)

    # 3. База данных воронки и idempotency
    funnel_db = os.path.join(STATE_DIR, "funnel_test.db")
    if os.path.exists(funnel_db):
        os.remove(funnel_db)

    await funnel.init_funnel_db(funnel_db)
    sched_res = await funnel.schedule_user_funnel(user_id=777, base_time=fixed_time, db_path=funnel_db)
    check("планирование первого пользователя успешно", sched_res is True)

    sched_res2 = await funnel.schedule_user_funnel(user_id=777, base_time=fixed_time, db_path=funnel_db)
    check("повторное планирование пропускает дубль", sched_res2 is False)

    fstats = await funnel.get_funnel_stats(funnel_db)
    check("в воронке ровно 1 пользователь", fstats["total_users"] == 1)
    check("в ожидании 3 шага", fstats["statuses"].get("pending") == 3)

    # 4. Клавиатуры шагов
    kb1 = funnel.get_step_1_keyboard(user_id=777)
    check("шаг 1: 1 кнопка со ссылкой на оплату", len(kb1.inline_keyboard) == 1 and "1 990" in kb1.inline_keyboard[0][0].text)

    kb2 = funnel.get_step_2_keyboard(user_id=777)
    check("шаг 2: 1 кнопка со скидкой 50%", len(kb2.inline_keyboard) == 1 and "50%" in kb2.inline_keyboard[0][0].text)

    kb3 = funnel.get_step_3_keyboard(user_id=777)
    check("шаг 3: 2 кнопки выбора (гайд и клуб)", len(kb3.inline_keyboard) == 2)
    check("шаг 3: первая кнопка 1 990", "1 990" in kb3.inline_keyboard[0][0].text)
    check("шаг 3: вторая кнопка 990", "990" in kb3.inline_keyboard[1][0].text)

    # 5. Обработка наступивших шагов
    fake_bot = FakeBot()
    async with aiosqlite.connect(funnel_db) as db:
        await db.execute("UPDATE funnel_steps SET send_at = 0 WHERE user_id = 777 AND step = 1")
        await db.commit()

    processed = await funnel.process_due_funnel_steps(fake_bot, db_path=funnel_db)
    check("обработан 1 наступивший шаг", processed == 1)
    check("сообщение отправлено ботом", len(fake_bot.messages) == 1)
    check("в сообщении текст про дофамин", "D2" in fake_bot.messages[0]["text"])

    stats_after = await funnel.get_funnel_stats(funnel_db)
    check("статус шага 1 стал sent", stats_after["statuses"].get("sent") == 1)
    check("в ожидании осталось 2 шага", stats_after["statuses"].get("pending") == 2)

    print("\n21. Бонусный доступ в SPECTR CLUB на 7 дней (trial_club.py)")
    import trial_club

    class TrialFakeBot(FakeBot):
        def __init__(self):
            super().__init__()
            self.banned = []
            self.unbanned = []

        async def create_chat_invite_link(self, chat_id, member_limit=1, name=""):
            class _Invite:
                invite_link = "https://t.me/+test_trial_7d"
            return _Invite()

        async def ban_chat_member(self, chat_id, user_id):
            self.banned.append((chat_id, user_id))

        async def unban_chat_member(self, chat_id, user_id, only_if_banned=True):
            self.unbanned.append((chat_id, user_id))

    trial_bot = TrialFakeBot()
    real_prem = config.PREMIUM_CHANNEL_ID
    config.PREMIUM_CHANNEL_ID = "-1001234567890"
    try:
        t0 = 1_700_000_000
        ok1, link1 = await trial_club.activate_7day_trial(
            trial_bot, user_id=888, username="buyer1", db_path=funnel_db, now_ts=t0
        )
        check("триал на 7 дней выдан", ok1 is True and "t.me/+" in link1)

        ok2, msg2 = await trial_club.activate_7day_trial(
            trial_bot, user_id=888, username="buyer1", db_path=funnel_db, now_ts=t0 + 3600
        )
        check("повторная активация блокируется", ok2 is False and "уже активирован" in msg2)

        # На 6-й день (за 12 часов до истечения) — должно уйти напоминание
        rem, exp = await trial_club.process_club_trials(
            trial_bot, db_path=funnel_db, now_ts=t0 + 7 * 86400 - 12 * 3600
        )
        check("на 6-й день отправлено 1 напоминание", rem == 1 and exp == 0)
        check("напоминание содержит кнопку продления", "SPECTR CLUB" in trial_bot.messages[-1]["text"])

        # На 7-й день — должно исключить и пометить expired
        rem2, exp2 = await trial_club.process_club_trials(
            trial_bot, db_path=funnel_db, now_ts=t0 + 7 * 86400 + 60
        )
        check("через 7 дней триал завершён", rem2 == 0 and exp2 == 1)
        check("пользователь исключён из канала (ban+unban)", len(trial_bot.banned) == 1 and len(trial_bot.unbanned) == 1)

        # Повторная попытка после истечения запрещена
        ok3, msg3 = await trial_club.activate_7day_trial(
            trial_bot, user_id=888, username="buyer1", db_path=funnel_db, now_ts=t0 + 8 * 86400
        )
        check("после истечения повторный триал не выдаётся", ok3 is False and "использован ранее" in msg3)

        # Оплативший пользователь (converted) не исключается
        await trial_club.activate_7day_trial(
            trial_bot, user_id=999, username="buyer2", db_path=funnel_db, now_ts=t0
        )
        converted = await trial_club.mark_trial_converted(999, db_path=funnel_db)
        check("статус converted установлен", converted is True)
        rem3, exp3 = await trial_club.process_club_trials(
            trial_bot, db_path=funnel_db, now_ts=t0 + 7 * 86400 + 60
        )
        check("оплативший пользователь не исключается", exp3 == 0 and len(trial_bot.banned) == 1)
    finally:
        config.PREMIUM_CHANNEL_ID = real_prem

    print(f"\n{len(PASSED)} passed, {len(FAILED)} failed")
    if FAILED:
        for line in FAILED:
            print(f"  - {line}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
