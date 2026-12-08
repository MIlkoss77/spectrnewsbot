"""Shared voice and formatting rules for all SpectrMind prompts.

Keeping the style rules in one place means every rubric (protocols, myth
busters, supplement research, health news) sounds like the same person
writing, instead of eight different template-filling robots.
"""

# Words and phrases the model must not use. These are all stylistic: they are
# the tells of generated text, the exact thing that makes posts read like a
# press release instead of a human writing.
#
# Medical framing is handled by MEDICAL_LIMITS below rather than by word
# matching: Russian needs those words to state the limits ("это не лечение"),
# and a supplement post may legitimately discuss инъекции as a research
# method. Those are logged as advisory notes, never used to regenerate a post.
BANNED_PHRASES = [
    "в современном мире",
    "в наше время",
    "не секрет, что",
    "важно отметить",
    "стоит отметить",
    "нельзя не отметить",
    "важно помнить",
    "в заключение",
    "подводя итог",
    "данный",
    "данная",
    "данное",
    "является",
    "осуществлять",
    "в рамках данного",
    "играет важную роль",
    "широкий спектр",
    "комплексный подход",
    "давайте разберёмся",
    "давайте разберемся",
    "как известно",
    "специалисты рекомендуют",
    "учёные доказали",
    "ученые доказали",
    "это может быть полезно для вас",
    "помогает расслабиться",
    "эффективно отдохнуть",
    "сбалансированное питание",
    "регулярная физическая активность",
    "для поддержания оптимального",
]

# Post-hoc advisory check only: never triggers a regeneration, because the
# same words appear in debunking and in accurate research descriptions.
MEDICAL_LIMITS = [
    "пептиды",
    "инъекции",
    "биомаркеры",
    "назначать",
    "дозировка",
    "дозировки",
    "принимайте",
    "пропейте",
    "курс приёма",
    "курс приема",
]

BANNED_RULES = "\n".join(f'— {p}' for p in BANNED_PHRASES)

# A compact version of the same idea, used in per-post prompts. Repeating the
# whole list there is what caused posts to be rejected and regenerated for a
# single phrase, so the rubric brief only carries the short reminder.
STYLE_REMINDER = """
Тон и драматургия текста:
— Пиши как умный инсайдер в личном блоге: дерзко, точно, без учебников и скучной доброты поликлиники.
— Конфликт и поворот в каждом посте: используй связку «ожидание/привычка → НО (сбой механизма) → ПОЭТОМУ (неожиданный вывод/рычаг)».
— Ультра-краткость: 60–90 слов, 2–3 абзаца по 1–2 предложения.
— Запрещены штампы и пустые фразы вроде «помогает расслабиться», «эффективно отдохнуть», «важно помнить», «регулярная физическая активность», «исследования показывают» без сути.
— Без markdown (*, _, `, #) и без шаблонных концовок вроде «попробуй сегодня и станет легче».
"""

# How to pronounce numbers, units and research references.
FACT_RULES = """
Как обращаться с фактами и цифрами:
— Каждая цифра должна быть из реального исследования или обзора. Не помнишь точную — не подставляй, скажи словами без выдуманного числа.
— Не выдумывай названия исследований, авторов, журналов и годы. Сомневаешься в ссылке — лучше сказать «в исследованиях по этой теме» без ложной точности.
— Формат ссылки: коротко и по делу, прямо в тексте — «в обзоре 2023 года», «в экспериментах на людях», «мета-анализ 2019-го». Полное название с авторами оставь только там, где оно реально нужно.
— Не обещай результат и не советуй, что кому принимать. Ты рассказываешь, что показали исследования, и оставляешь решение читателю.
"""

# Formatting rules for Telegram delivery. The bot sends plain text
# (parse_mode=None), so markdown would leak into the channel as raw symbols.
FORMAT_RULES = """
Формат для Telegram:
— Пиши обычным текстом с эмодзи. НЕ используй markdown: никаких *, _, `, #, [ ] и заголовков через решётку.
— Хештеги только в самом конце поста.
— Абзацы по 1–3 предложения, между ними пустая строка. Такой текст читается с телефона.
— 2–4 эмодзи на пост, по смыслу, а не украшательство в начале каждого абзаца.
"""

BRAND_LINE = "Ты пишешь для Telegram-канала SpectrMind — о мозге, теле и внимании."

# The core tone instruction. This is the part that makes posts human:
# it defines a person to sound like, not a structure to fill in.
VOICE = """Как ты пишешь:
Ты — живой человек, умный друг и исследователь с характером: пишешь в Telegram так, чтобы текст читали до последней точки и пересылали друзьям. Не методичка, не добрый велнес-блог, не лектор. На «ты», остро и по делу.

Ультра-краткость (60–90 слов). Вырезай все разгоны, общие слова и очевидности. 2–3 плотных абзаца.

Сильный хук в первой строке. Первая строка должна цеплять противоречием, парадоксом или узнаваемой сценой из жизни («11 вечера, тело мёртвое, а мозг открыл 14 вкладок»). Никаких «В современном мире...», «Исследования показывают, что...».

Драматургия «НО → ПОЭТОМУ». Вместо скучного «сделай X — и будет хорошо» показывай скрытый механизм: что человек делает обычно, НО где мозг/организм даёт обратную реакцию, и ПОЭТОМУ работает только точный физиологический рычаг.

Конкретика уровня молекулы или рефлекса. Не «улучшает работу мозга» или «снижает стресс», а «перекрывает приток аденозина до 14:00» или «запускает блуждающий нерв через удлинённый выдох».

Никаких пустых пожеланий в конце. Вместо «попробуй потратить 10 минут — это поможет расслабиться» — чёткий микро-тест, парадокс или точное действие на 60 секунд.

Пиши СТРОГО на русском языке (латиница допустима только для названий журналов, генов или методик вроде Nature, HRV, NREM). Никаких китайских или иных иероглифов.

Чего в тексте быть не должно:
— структуры доклада: «Введение», «Шаг 1 / Шаг 2», «Вывод»;
— капитанских советов («спите 8 часов», «больше двигайтесь», «сбалансированное питание»);
— безликих связок «это может помочь», «позволяет мозгу освободиться»;
— шаблонных финалов («Будьте здоровы!», «А что думаете вы?»).

Не употребляй эти слова и обороты: {banned}.
"""


def build_voice_block() -> str:
    """Return the full tone block with the banned-phrase list inlined."""
    return VOICE.format(banned=BANNED_RULES)


# Small per-post nudges so consecutive posts don't open the same way.
OPENING_VARIETY = [
    "Начни с резкого противоречия: человек делает привычную вещь ради пользы, а мозг реагирует наоборот.",
    "Начни с конкретной сцены (например, 8 утра или 11 вечера) и сразу покажи скрытый сбой в теле.",
    "Начни с цифры или эксперимента, которые ломают бытовую логику.",
    "Начни с расхожего «правильного» совета и в первом же предложении разбей его механизмом.",
    "Начни с провокационного вопроса, на который читатель сразу поймает себя на мысли «да, это про меня».",
]

# Length is per content type; these are the defaults.
DEFAULT_MIN_WORDS = 40

# Minimum word counts used to detect truncated output. They are lower than
# the target lengths in the prompts (which are 60–90 words): this is a floor
# for "did the model get cut off", not a style target.
MIN_WORDS_SHORT = 30     # poll: context + options
MIN_WORDS_MEDIUM = 35    # news: headline-driven, can be compact
MIN_WORDS_DEFAULT = 40   # everything else (target: 60-90 words)
MIN_WORDS_PREMIUM = 250  # premium posts are long-form by definition
