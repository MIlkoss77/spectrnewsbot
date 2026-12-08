# -*- coding: utf-8 -*-
"""
SPECTR MIND // CAROUSEL AI ENGINE
Автоматическая генерация 5-слайдовых каруселей Instagram (Cyan Edition):
прикладная нейробиология, когнитивная продуктивность, сон, дофамин и загадки мозга.
"""

import os
import json
import re
import logging
from typing import Dict, List, Tuple, Optional
import httpx

from config import OPENROUTER_API_KEY, OPENROUTER_MODEL, PROXY_URL
from content.generator import _has_foreign_script
from carousel_tool.spectr_carousel_generator import SpectrCarouselGenerator

logger = logging.getLogger(__name__)

# ==============================================================================
# ПУЛ ТЕМ SPECTR MIND (НЕЙРОБИОЛОГИЯ, ФОКУС, СОН, ДОФАМИН, ЗАГАДКИ МОЗГА)
# ==============================================================================
CAROUSEL_TOPICS = [
    {
        "title": "Янтарная кислота и митохондрии мозга: перезапуск АТФ без кофеина",
        "category": "НЕЙРОМЕТАБОЛИЗМ // АТФ",
        "focus": "Цикл Кребса, гипоксия нейронов после обеда и почему клеточное дыхание бьёт стимуляторы",
    },
    {
        "title": "Почему кофе в первые 45 минут после сна выключает мозг в 14:00",
        "category": "НЕЙРОХИМИЯ УТРА // АДЕНОЗИН",
        "focus": "Блокада аденозиновых рецепторов, утренний пик кортизола и правило 90-минутной паузы",
    },
    {
        "title": "3 продукта для миелиновой оболочки и скорости синапсов после 35 лет",
        "category": "ПИЩА ДЛЯ МОЗГА // МИЕЛИН",
        "focus": "Фосфатидилхолин (желтки), DHA/омега-3, ферментированные продукты для оси кишечник-мозг",
    },
    {
        "title": "Эффект Зейгарник: почему в 23:00 голова бесконечно гоняет незакрытые задачи",
        "category": "ПФК // НОЧНАЯ ТРЕВОГА",
        "focus": "Фоновое удержание в рабочей памяти, сигнал угрозы миндалевидного тела и 3-минутная выгрузка",
    },
    {
        "title": "Холодовой термогенез: +250% базового дофамина без отката и стимуляторов",
        "category": "НЕЙРОХИМИЯ // ДОФАМИН",
        "focus": "Выброс норадреналина и медленный дофаминовый хвост на 3 часа вместо дофаминовой ямы (Søberg, 2021)",
    },
    {
        "title": "Глимфатическая система: как поза сна и поздний ужин тормозят очищение коры",
        "category": "НЕЙРОБИОЛОГИЯ СНА // NREM 3",
        "focus": "Вымывание бета-амилоида ликвором (Nedergaard), фаза глубокого сна и окно 3 часа до отбоя",
    },
    {
        "title": "Сахарный пик с утра: почему сладкий завтрак сжигает фокус на 4 часа",
        "category": "МЕТАБОЛИЗМ // ДОФАМИН",
        "focus": "Инсулиновый скачок, реактивная гипогликемия и сонливость префронтальной коры через 45 минут",
    },
    {
        "title": "Двойной физиологический вздох (Stanford): сброс кортизола за 45 секунд",
        "category": "АВТОНОМНАЯ НС // ВАГУС",
        "focus": "Раскрытие альвеол вторым до-вдохом, стимуляция блуждающего нерва длинным выдохом и падение пульса",
    },
    {
        "title": "Ацетилхолиновая яма: почему выпадают имена и слова при когнитивном перегрузе",
        "category": "НЕЙРОМЕДИАТОРЫ // ПАМЯТЬ",
        "focus": "Снижение синтеза холина, утомление синапсов от контекстного переключения и 90-минутные блоки",
    },
    {
        "title": "Магний, ГАМК и 18°C: как отключить «второе дыхание» перед сном",
        "category": "АРХИТЕКТУРА СНА // ГАМК",
        "focus": "Снижение температуры ядра тела, подавление гиперактивности амигдалы и тормозные рецепторы ГАМК",
    },
    {
        "title": "Скрытый детектор ошибок: как мозг заранее просчитывает сбой за доли секунды",
        "category": "КОГНИТИВНАЯ НАУКА // ПФК",
        "focus": "Предиктивное кодирование (Friston) и исследования детектора ошибок — почему туман глушит точные решения",
    },
    {
        "title": "Синхронизация 40 Гц и гипнагогия: что нейронаука реально подтвердила о ритмах мозга",
        "category": "РИТМЫ МОЗГА // ЭЭГ",
        "focus": "Гамма- и тета-ритмы на границе сна и яви, метод Дали и Эдисона без мистики",
    },
    {
        "title": "Эксперимент Либета: почему мозг принимает решение за 350 миллисекунд до мысли",
        "category": "НЕЙРОБИОЛОГИЯ ВЫБОРА // ЭЭГ",
        "focus": "Потенциал готовности, автоматизмы подкорки и как префронтальная кора перехватывает импульс",
    },
    {
        "title": "Парадокс 4 часов: почему мозг физически не тянет больше 4 часов глубокой работы",
        "category": "КОГНИТИВНЫЙ РЕСУРС // ПФК",
        "focus": "Накопление глутамата в префронтальной коре, иллюзия 12-часового рабочего дня и восстановление NSDR",
    },
    {
        "title": "Плацебо-хирургия (Moseley, 2002): как ожидание буквально меняет нейрохимию боли",
        "category": "НЕЙРОХИМИЯ // ЭКСПЕРИМЕНТ",
        "focus": "Выброс эндогенных опиоидов и дофамина, почему уверенность в протоколе усиливает физиологический отклик",
    },
]

SOVIET_NEURO_TOPICS = CAROUSEL_TOPICS
STATE_FILE = "recent_carousel_topics.json"


def get_next_carousel_topic() -> Dict[str, str]:
    """Возвращает следующую неиспользованную тему из пула."""
    used = []
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                used = json.load(f)
        except Exception:
            used = []

    for item in CAROUSEL_TOPICS:
        if item["title"] not in used:
            used.append(item["title"])
            if len(used) >= len(CAROUSEL_TOPICS):
                used = [item["title"]]
            try:
                with open(STATE_FILE, "w", encoding="utf-8") as f:
                    json.dump(used, f, ensure_ascii=False, indent=2)
            except Exception:
                pass
            return item

    used = [CAROUSEL_TOPICS[0]["title"]]
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(used, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return CAROUSEL_TOPICS[0]


SYSTEM_PROMPT = """Ты — ведущий научный редактор проекта Spectr Mind.
Специализация: современная прикладная нейробиология, здоровье сосудов мозга, сон, дофамин и управление префронтальной корой (Stanford, MIT, Nature, доказательная физиология).
Стиль: острый, интригующий, кинематографичный (A24 / научный триллер) — как инсайдерский разбор, который хочется сохранить и переслать другу. БЕЗ советской ностальгии и БЕЗ банальных советов из поликлиники.

Твоя задача: написать сценарий Instagram-карусели СТРОГО ИЗ 5 СЛАЙДОВ по нативной воронке.
ОБЯЗАТЕЛЬНО возвращай валидный JSON строго с этими ключами:
{
  "topic": "Название темы",
  "meta": {
    "issue_code": "ВЫПУСК №09 // НЕЙРО-РАЗБОР",
    "classification": "ЛАБОРАТОРИЯ МОЗГА"
  },
  "slides": [
    {
      "type": "cover",
      "badge": "НЕЙРОБИОЛОГИЯ // РАЗБОР",
      "title": "ПОЧЕМУ УТРЕННИЙ КОФЕ *ВЫКЛЮЧАЕТ* МОЗГ В 14:00",
      "subtitle": "Механизм аденозиновой лавины и простой сдвиг на 90 минут, меняющий уровень энергии."
    },
    {
      "type": "content",
      "badge": "ФАКТ №01 // БИОХИМИЯ СПАДА",
      "title": "АДЕНОЗИНОВАЯ ЛОВУШКА: КУДА *ИСЧЕЗАЕТ* ФОКУС ПОСЛЕ ОБЕДА",
      "body": "Префронтальная кора тратит до *25% всей глюкозы* тела. Кофеин не даёт новую энергию — он лишь временно заклеивает рецепторы усталости.\\n\\nПока стимулятор действует, молекулы аденозина продолжают копиться, и после спада *обрушиваются* на кору лавиной.",
      "metrics": [
        {"value": "90 МИН", "label": "Окно очистки аденозина"},
        {"value": "-32%", "label": "Падение рабочей памяти"},
        {"value": "+180%", "label": "Скачок кортизола"}
      ],
      "callout": "ФАКТ: Выпитый натощак кофе тормозит естественную утилизацию ночного аденозина и сбивает дневной ритм."
    },
    {
      "type": "content",
      "badge": "ФАКТ №02 // СКРЫТЫЙ РЫЧАГ",
      "title": "СИНХРОНИЗАЦИЯ СЕТЧАТКИ И *СОСУДИСТОГО ТОНУСА*",
      "body": "В исследованиях хронобиологии (Stanford) первые 10 минут дневного света запускают естественный пик бодрости без стимуляторов.\\n\\nПри этом кофе через 90 минут даёт ровный фокус на *4–5 часов* без вечернего провала и бессонницы.",
      "metrics": [
        {"value": "10 МИН", "label": "Дневной свет с утра"},
        {"value": "+4 ЧАСА", "label": "Ровный фокус без краша"}
      ],
      "callout": "МЕХАНИЗМ: Свет активирует супрахиазматическое ядро и запускает точный таймер мелатонина на вечер."
    },
    {
      "type": "protocol",
      "badge": "ПРАКТИКА // 3 РЫЧАГА",
      "title": "3 ШАГА ЗАЩИТЫ *ФОКУСА* БЕЗ ОТКАТА",
      "steps": [
        {
          "code": "01 // ВОДА",
          "heading": "400 мл воды с щепоткой соли",
          "text": "За 10 минут убирает ночное сгущение крови и восстанавливает *кровоток* в капиллярах коры."
        },
        {
          "code": "02 // СВЕТ",
          "heading": "10 минут дневного света",
          "text": "Естественные фотоны на сетчатке сбрасывают остаток *мелатонина* и гасят утренний туман."
        },
        {
          "code": "03 // ПАУЗА",
          "heading": "Первая чашка кофе через 90 минут",
          "text": "Даёт мозгу самому вычистить аденозин — и *энергия* держится ровно до самого вечера."
        }
      ]
    },
    {
      "type": "cta",
      "badge": "БЕСПЛАТНЫЙ ПРОТОКОЛ В TELEGRAM",
      "title": "ЗАБЕРИ ПОЛНЫЙ НЕЙРО-ПРОТОКОЛ В НАШЕМ *TELEGRAM-БОТЕ*",
      "body": "Мы упаковали пошаговую схему управления префронтальной корой, дофаминовый сброс и вечерний чек-лист сна в закрытый 6-страничный PDF-файл.",
      "lead_magnet_title": "Гайд «Нейро-Стек: Управление ПФК»",
      "cta_button": "ПИШИ «НЕЙРО» В КОММЕНТАРИИ ->",
      "footer_note": "Напиши кодовое слово *НЕЙРО* в комментарии или в Директ — бот @spectrnewsbot мгновенно пришлет прямую ссылку на PDF."
    }
  ],
  "caption": "🧠 ПОЧЕМУ УТРЕННИЙ КОФЕ ВЫКЛЮЧАЕТ МОЗГ К 14:00?\n\nТы пьёшь эспрессо сразу после подъёма, чтобы быстрее проснуться — НО кофеин не даёт энергии, а лишь временно заклеивает рецепторы усталости. ПОЭТОМУ после обеда весь накопленный за утро аденозин накрывает кору лавиной.\n\n📌 Листай карусель — там реальная биохимия спада и 3 простых сдвига, которые держат ясную голову до вечера.\n\n🎁 Полный 6-страничный PDF «Нейро-Стек: Управление префронтальной корой» уже ждёт в Telegram.\n\n👉 Пиши слово НЕЙРО в комментарии или в Директ — вышлем прямую ссылку на гайд за 5 секунд!\n\n#нейробиология #мозг #фокус #дофамин #сон #биохакинг #продуктивность"
}

ВАЖНЕЙШИЕ ПРАВИЛА:
1. Ключи на каждом слайде ОБЯЗАТЕЛЬНЫ: 'type', 'badge', 'title', 'body', 'subtitle', 'metrics', 'callout', 'steps', 'code', 'heading', 'text', 'lead_magnet_title', 'cta_button', 'footer_note'.
2. Запрещены шаблонные советы уровня поликлиники («сбалансированное питание», «регулярная физическая активность», «качественный сон», «здоровый образ жизни», «пейте больше воды»). Даже бытовую тему подавай через конкретный биохимический механизм, противоречие или неожиданный факт.
3. Не своди тексты к «советским учёным» и «архивам СССР», если тема явно не об этом. Опирайся на современную нейронауку и физиологию.
4. На слайде 1 ('cover') заголовок пиши ёмко (5–8 слов), выделяя 1–2 ключевых слова звездочками `*ВОТ ТАК*` для цианового акцента, а 'subtitle' — 1 короткой фразой до 95 символов.
5. На слайде 4 в 'steps' ДОЛЖНО быть ровно 3 шага с 'code' вида '01 // ТЕГ' (ТЕГ — одно слово капсом: ВОДА, СВЕТ, ПАУЗА, ХОЛОД, ДЫХАНИЕ, СОН, АТФ), а 'heading' пиши кратко (до 34 символов). В 'heading' звездочки `*...*` используй не более 1 раза или пиши без них.
6. Подписи в 'metrics' ('label') пиши предельно кратко — 2–4 слова (до 28 символов), чтобы 3 колонки не налезали друг на друга.
7. На слайде 5 ВСЕГДА веди на реальный гайд «Нейро-Стек: Управление ПФК» и кодовое слово НЕЙРО.
8. СТРОЖАЙШЕ 100% РУССКИЙ ЯЗЫК (никаких китайских иероглифов и лишних английских слов вроде 'dossier', 'archive', 'vol.', 'clinic').
9. ЗАПРЕЩЕНО писать «ссылка в шапке профиля» на слайдах и в описании. Воронка работает ТОЛЬКО через кодовое слово НЕЙРО в комментариях или Директ.
10. Пример JSON выше показывает ТОЛЬКО формат полей — НЕ копируй тему про кофе, а пиши сценарий строго по теме пользователя. Внутри строк JSON используй только кавычки «ёлочки» (не ставь двойные прямые кавычки внутри текста). ОТВЕТЬ ТОЛЬКО ВАЛИДНЫМ JSON БЕЗ ЛИШНЕГО ТЕКСТА.
11. Для поля "caption" (описание поста в Instagram) ВСЕГДА пиши 500–900 символов на «ты» в 4–6 абзацах с пустыми строками: 1) интригующий хук с эмодзи (🧠), 2) конфликт «привычка → НО → ПОЭТОМУ» с физиологией, 3) призыв листать карусель (📌), 4) оффер на 6-страничный PDF «Нейро-Стек: Управление ПФК» через кодовое слово НЕЙРО в комментарии/Директ (🎁 и 👉), 5) в самом конце 6–8 релевантных хэштегов. Внутри "caption" ЗАПРЕЩЕНЫ звёздочки `*` и «ваша/узнай»."""


def clean_russian_text(obj):
    """Рекурсивно заменяет случайные английские слова на правильный русский язык."""
    if isinstance(obj, str):
        replacements = [
            (r"(?i)\bsoviet archives\b", "научные архивы"),
            (r"(?i)\bsoviet archive\b", "научный архив"),
            (r"(?i)\bsoviet\b", "научный"),
            (r"(?i)\barchives\b", "архивы"),
            (r"(?i)\barchive\b", "архив"),
            (r"(?i)\bneuro-dossier\b", "нейро-разбор"),
            (r"(?i)\bdossier\b", "разбор"),
            (r"(?i)\bclinical archive\b", "лаборатория мозга"),
            (r"(?i)\bclinical\b", "клинический"),
            (r"(?i)\bspectr lab\b", "лаборатория"),
            (r"(?i)\bvol\.\s*", "выпуск №"),
            (r"(?i)\bissue\b", "выпуск"),
            (r"(?i)\bpfc depletion\b", "истощение пфк"),
            (r"(?i)\bdecision fatigue\b", "усталость от решений"),
            (r"(?i)\bprotocol\b", "протокол"),
            (r"(?i)\bbrain\b", "мозг"),
            (r"(?i)\bfocus\b", "фокус"),
            (r"(?i)\benergy\b", "энергия"),
            (r"4-страничн", "6-страничн"),
        ]
        res = obj
        for pat, repl in replacements:
            res = re.sub(pat, repl, res)
        return res
    elif isinstance(obj, list):
        return [clean_russian_text(item) for item in obj]
    elif isinstance(obj, dict):
        return {k: clean_russian_text(v) for k, v in obj.items()}
    return obj


def normalize_deck(deck: Dict, topic_title: str) -> Dict:
    """
    Гарантирует 100% заполненность и корректность всех полей для SpectrCarouselGenerator.
    Если LLM использовал альтернативные ключи или что-то пропустил — нормализатор всё исправит.
    """
    # Сначала очищаем весь полученный JSON от случайных английских слов
    deck = clean_russian_text(deck)

    meta = deck.get("meta")
    if not isinstance(meta, dict):
        meta = {}
    if not meta.get("issue_code") or re.search(r"[A-Za-z]", str(meta.get("issue_code"))):
        meta["issue_code"] = "ВЫПУСК №04 // НЕЙРО-РАЗБОР"
    else:
        meta["issue_code"] = str(meta["issue_code"]).replace("*", "").upper()
    if not meta.get("classification") or re.search(r"[A-Za-z]", str(meta.get("classification"))):
        meta["classification"] = "ЛАБОРАТОРИЯ МОЗГА"
    else:
        meta["classification"] = str(meta["classification"]).replace("*", "").upper()
    deck["meta"] = meta

    slides = deck.get("slides", [])
    if not isinstance(slides, list) or len(slides) < 4:
        return _get_fallback_deck({"title": topic_title})

    # Слайд 1: Cover
    s1 = slides[0]
    s1["type"] = "cover"
    s1["title"] = s1.get("title") or s1.get("heading") or s1.get("header") or f"{topic_title.upper()}: *РАЗБОР*"
    s1["subtitle"] = s1.get("subtitle") or s1.get("sub_title") or s1.get("description") or "Нейробиологический механизм и точные рычаги для фокуса и энергии."
    s1["badge"] = str(s1.get("badge") or "НЕЙРОБИОЛОГИЯ // РАЗБОР").replace("*", "")
    s1["bg_image"] = "carousel_tool/assets/cyan_brain_bg.jpg"

    # Слайд 2: Content (Факт 1)
    if len(slides) > 1:
        s2 = slides[1]
        s2["type"] = "content"
        s2["badge"] = str(s2.get("badge") or "ФАКТ №01 // СОСУДИСТЫЙ СПАЗМ").replace("*", "")
        s2["title"] = s2.get("title") or s2.get("heading") or s2.get("header") or "КАК СПАЗМ КАПИЛЛЯРОВ *БЛОКИРУЕТ* МОЗГ"
        s2["body"] = s2.get("body") or s2.get("text") or s2.get("description") or s2.get("content") or (
            "Префронтальная кора потребляет до *25% всей глюкозы* организма. "
            "При малейшем спазме сосудов синапсы испытывают резкий дефицит кислорода, а уровень кортизола взлетает до пика тревоги."
        )
        if not s2.get("metrics") or not isinstance(s2.get("metrics"), list):
            s2["metrics"] = [
                {"value": "-25%", "label": "Снижение кровотока"},
                {"value": "90 МИН", "label": "Время спазма"},
                {"value": "+180%", "label": "Скачок кортизола"},
            ]
        if not s2.get("callout"):
            s2["callout"] = "ФАКТ: Мозг не отличает эмоциональный стресс от спазма капилляров — реакция одинакова."

    # Слайд 3: Content (Факт 2)
    if len(slides) > 2:
        s3 = slides[2]
        s3["type"] = "content"
        s3["badge"] = str(s3.get("badge") or "ФАКТ №02 // ФИЗИОЛОГИЯ").replace("*", "")
        s3["title"] = s3.get("title") or s3.get("heading") or s3.get("header") or "ПЕРЕЗАПУСК СОСУДОВ *ЧЕРЕЗ ВАГУС*"
        s3["body"] = s3.get("body") or s3.get("text") or s3.get("description") or s3.get("content") or (
            "Стимуляция *блуждающего нерва* и мягкая гиперкапния естественно расширяют артерии коры за 120 секунд — без стимуляторов."
        )
        if not s3.get("metrics") or not isinstance(s3.get("metrics"), list):
            s3["metrics"] = [
                {"value": "120 СЕК", "label": "Снятие спазма"},
                {"value": "+250%", "label": "Ровный дофамин"},
            ]
        if not s3.get("callout"):
            s3["callout"] = "МЕХАНИЗМ: Расширение микрососудов мгновенно возвращает приток глюкозы в префронтальную кору."

    # Слайд 4: Protocol
    if len(slides) > 3:
        s4 = slides[3]
        s4["type"] = "protocol"
        s4["badge"] = str(s4.get("badge") or "ПРАКТИКА // 3 РЫЧАГА").replace("*", "")
        s4["title"] = s4.get("title") or s4.get("heading") or s4.get("header") or "3 ШАГА ЗАЩИТЫ *СОСУДОВ МОЗГА* УТРОМ"
        raw_steps = s4.get("steps") or s4.get("items") or s4.get("protocol") or []
        if not raw_steps or not isinstance(raw_steps, list) or len(raw_steps) < 2:
            s4["steps"] = [
                {"code": "01 // ВОДА", "heading": "400 мл тёплой воды с солью", "text": "Убирает утреннее сгущение крови и восстанавливает *приток* к коре."},
                {"code": "02 // ХОЛОД", "heading": "Умывание холодной водой (15°C)", "text": "Включает рефлекс ныряльщика, гасит *амигдалу* и проясняет ум за 30 секунд."},
                {"code": "03 // ДЫХАНИЕ", "heading": "Двойной физиологический вздох", "text": "Два коротких вдоха носом и длинный выдох — запускает *вагус* и расширяет сосуды."},
            ]
        else:
            norm_steps = []
            for s_idx, st in enumerate(raw_steps[:3]):
                if isinstance(st, dict):
                    c = str(st.get("code") or f"0{s_idx+1} // ШАГ").replace("*", "")
                    h = st.get("heading") or st.get("title") or f"Шаг {s_idx+1}"
                    t = st.get("text") or st.get("description") or st.get("body") or "Снятие спазма сосудов и возвращение ясности ума."
                    norm_steps.append({"code": c, "heading": h, "text": t})
            if len(norm_steps) < 3:
                norm_steps.append({"code": "03 // ДЫХАНИЕ", "heading": "Двойной физиологический вздох", "text": "Снимает спазм сосудов коры за счет активации *блуждающего нерва*."})
            s4["steps"] = norm_steps

    # Слайд 5: CTA (строго стандартизирован под реальную воронку и кодовое слово НЕЙРО)
    if len(slides) > 4:
        s5 = slides[4]
        s5["type"] = "cta"
        s5["badge"] = "БЕСПЛАТНЫЙ ПРОТОКОЛ В TELEGRAM"
        s5["title"] = "ЗАБЕРИ ПОЛНЫЙ НЕЙРО-ПРОТОКОЛ В НАШЕМ *TELEGRAM-БОТЕ*"
        s5["body"] = (
            "Мы упаковали пошаговую схему управления префронтальной корой, дофаминовый сброс "
            "и вечерний чек-лист сна в закрытый 6-страничный PDF-файл."
        )
        s5["lead_magnet_title"] = "Гайд «Нейро-Стек: Управление ПФК»"
        s5["cta_button"] = "ПИШИ «НЕЙРО» В КОММЕНТАРИИ ->"
        s5["footer_note"] = (
            "Напиши кодовое слово *НЕЙРО* в комментарии или в Директ — "
            "бот @spectrnewsbot пришлет прямую ссылку на PDF за 5 секунд."
        )

    deck["slides"] = slides[:5]
    return deck


def _parse_carousel_json(raw_content: str) -> Optional[Dict]:
    """Извлекает и мягко парсит JSON из ответа LLM (в т.ч. с markdown или trailing commas)."""
    if not raw_content:
        return None
    cleaned = re.sub(r"^```(?:json)?", "", raw_content.strip(), flags=re.MULTILINE)
    cleaned = re.sub(r"```$", "", cleaned.strip(), flags=re.MULTILINE).strip()

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        cleaned = cleaned[start : end + 1]

    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    try:
        parsed = json.loads(cleaned, strict=False)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _get_fallback_deck(topic_info: Dict[str, str]) -> Dict:
    """Резервный шаблон карусели, если API недоступен (сохраняет заданную тему)."""
    t_title = (topic_info.get("title") or "").strip()
    if not t_title or "кофе" in t_title.lower():
        t_title = t_title or "Почему кофе с утра выключает мозг в 14:00"
        return {
            "topic": t_title,
            "meta": {
                "issue_code": "ВЫПУСК №09 // НЕЙРО-РАЗБОР",
                "classification": "ЛАБОРАТОРИЯ МОЗГА",
            },
            "slides": [
                {
                    "type": "cover",
                    "badge": str(topic_info.get("category", "НЕЙРОБИОЛОГИЯ // РАЗБОР")).replace("*", ""),
                    "title": "ПОЧЕМУ КОФЕ С УТРА *ВЫКЛЮЧАЕТ* МОЗГ В 14:00",
                    "subtitle": "Механизм аденозиновой лавины и простой сдвиг на 90 минут, меняющий уровень энергии.",
                    "bg_image": "carousel_tool/assets/cyan_brain_bg.jpg",
                },
                {
                    "type": "content",
                    "badge": "ФАКТ №01 // БИОХИМИЯ СПАДА",
                    "title": "АДЕНОЗИНОВАЯ ЛОВУШКА: КУДА *ИСЧЕЗАЕТ* ФОКУС ПОСЛЕ ОБЕДА",
                    "body": "Префронтальная кора потребляет до *25% всей глюкозы* тела. Кофеин не даёт новую энергию — он лишь временно заклеивает рецепторы усталости.\n\nКогда действие стимулятора падает, накопленный аденозин *обрушивается* на кору лавиной.",
                    "metrics": [
                        {"value": "90 МИН", "label": "Окно очистки аденозина"},
                        {"value": "-32%", "label": "Падение рабочей памяти"},
                        {"value": "+180%", "label": "Скачок кортизола"},
                    ],
                    "callout": "ФАКТ: Кофе сразу после сна тормозит очистку ночного аденозина и провоцирует дневной провал.",
                },
                {
                    "type": "content",
                    "badge": "ФАКТ №02 // ФИЗИОЛОГИЯ",
                    "title": "ФОТОННЫЙ ЯКОРЬ И *СИНХРОНИЗАЦИЯ* КОРЫ",
                    "body": "В исследованиях хронобиологии (Stanford) первые 10 минут дневного света запускают естественный пик бодрости без стимуляторов.\n\nКофе через 90 минут даёт ровный фокус на *4–5 часов* без тревоги и вечерней бессонницы.",
                    "metrics": [
                        {"value": "10 МИН", "label": "Дневной свет с утра"},
                        {"value": "+4 ЧАСА", "label": "Ровный фокус без краша"},
                    ],
                    "callout": "МЕХАНИЗМ: Свет на сетчатке запускает супрахиазматическое ядро и точный таймер сна на вечер.",
                },
                {
                    "type": "protocol",
                    "badge": "ПРАКТИКА // 3 РЫЧАГА",
                    "title": "3 ШАГА ЗАЩИТЫ *ФОКУСА* БЕЗ ОТКАТА",
                    "steps": [
                        {
                            "code": "01 // ВОДА",
                            "heading": "400 мл воды с щепоткой соли",
                            "text": "Быстро убирает утреннее сгущение крови и восстанавливает *приток* к префронтальной коре.",
                        },
                        {
                            "code": "02 // СВЕТ",
                            "heading": "10 минут дневного света без стекла",
                            "text": "Естественные фотоны гасят остаточный *мелатонин* и задают циркадный ритм.",
                        },
                        {
                            "code": "03 // ПАУЗА",
                            "heading": "Первая чашка кофе через 90 минут",
                            "text": "Мозг сам вычищает ночной аденозин — и *энергия* держится ровно до вечера.",
                        },
                    ],
                },
                {
                    "type": "cta",
                    "badge": "БЕСПЛАТНЫЙ ПРОТОКОЛ В TELEGRAM",
                    "title": "ЗАБЕРИ ПОЛНЫЙ НЕЙРО-ПРОТОКОЛ В НАШЕМ *TELEGRAM-БОТЕ*",
                    "body": "Мы упаковали схему управления префронтальной корой, дофаминовый сброс и вечерний чек-лист сна в закрытый 6-страничный PDF-файл.",
                    "lead_magnet_title": "Гайд «Нейро-Стек: Управление ПФК»",
                    "cta_button": "ПИШИ «НЕЙРО» В КОММЕНТАРИИ ->",
                    "footer_note": "Напиши кодовое слово *НЕЙРО* в комментарии или в Директ — бот @spectrnewsbot пришлет прямую ссылку на PDF за 5 секунд.",
                },
            ],
            "caption": (
                "🧠 ПОЧЕМУ КОФЕ С УТРА ВЫКЛЮЧАЕТ МОЗГ В 14:00?\n\n"
                "Ты пьёшь эспрессо сразу после подъёма, чтобы включиться — НО кофеин лишь временно заклеивает рецепторы усталости. "
                "ПОЭТОМУ к двум часам дня весь накопленный аденозин бьёт по префронтальной коре разом.\n\n"
                "📌 Листай карусель — там точная схема на 3 шага.\n\n"
                "🎁 Полный 6-страничный PDF «Нейро-Стек: Управление префронтальной корой» уже ждёт в Telegram.\n\n"
                "👉 Пиши слово НЕЙРО в комментарии или в Директ — вышлем прямую ссылку на выдачу за 5 секунд!\n\n"
                "#нейробиология #мозг #фокус #дофамин #сон #биохакинг #продуктивность"
            ),
        }

    # Нейтральный шаблон с сохранением кастомной темы пользователя, если OpenRouter недоступен
    short_title = t_title[:48].strip()
    return {
        "topic": t_title,
        "meta": {
            "issue_code": "ВЫПУСК №09 // НЕЙРО-РАЗБОР",
            "classification": "ЛАБОРАТОРИЯ МОЗГА",
        },
        "slides": [
            {
                "type": "cover",
                "badge": str(topic_info.get("category", "НЕЙРОБИОЛОГИЯ // РАЗБОР")).replace("*", ""),
                "title": f"{short_title.upper()}: *МЕХАНИЗМ* И ВЛИЯНИЕ НА МОЗГ",
                "subtitle": f"Как фактор «{short_title}» меняет состояние префронтальной коры, сосудов и ясность мышления.",
                "bg_image": "carousel_tool/assets/cyan_brain_bg.jpg",
            },
            {
                "type": "content",
                "badge": "ФАКТ №01 // БИОХИМИЯ",
                "title": f"КАК «{short_title.upper()}» *ПЕРЕКЛЮЧАЕТ* НЕЙРОНЫ",
                "body": f"Мозг потребляет до *25% всей энергии* тела, поэтому любые сдвиги по теме «{short_title}» сразу бьют по скорости синапсов и работе префронтальной коры.\n\nВместо очевидных симптомов человек сначала теряет устойчивость фокуса и *глубину* восстановления.",
                "metrics": [
                    {"value": "25%", "label": "Доля энергии коры"},
                    {"value": "-30%", "label": "Спад фокуса при сбое"},
                    {"value": "90 МИН", "label": "Ультрадианный цикл"},
                ],
                "callout": f"ФАКТ: Система «{short_title}» напрямую связана с регуляцией сосудистого тонуса и когнитивным резервом.",
            },
            {
                "type": "content",
                "badge": "ФАКТ №02 // ФИЗИОЛОГИЯ",
                "title": "ПОЧЕМУ *ТОЧЕЧНЫЕ РЫЧАГИ* ВАЖНЕЕ ДОГАДОК",
                "body": "В современной нейрофизиологии ключевую роль играет не разовый импульс, а синхронизация циркадных ритмов, сосудистого кровотока и метаболизма.\n\nКоррекция режима восстанавливает *пластичность* синапсов без перегруза нервной системы.",
                "metrics": [
                    {"value": "120 СЕК", "label": "Запуск тонуса вагуса"},
                    {"value": "7–8 Ч", "label": "Окно очищения коры"},
                ],
                "callout": "МЕХАНИЗМ: Стабилизация нервной системы снижает фоновый кортизол и защищает память от выгорания.",
            },
            {
                "type": "protocol",
                "badge": "ПРАКТИКА // 3 РЫЧАГА",
                "title": "3 БАЗОВЫХ *РЫЧАГА* ЗАЩИТЫ МОЗГА",
                "steps": [
                    {
                        "code": "01 // СВЕТ",
                        "heading": "10 минут утреннего неба до экрана",
                        "text": "Синхронизирует внутренние часы и убирает фоновый *кортизоловый* перекос.",
                    },
                    {
                        "code": "02 // ДЫХАНИЕ",
                        "heading": "Двойной физиологический вздох",
                        "text": "Быстро тормозит симпатическую перегрузку и улучшает *кровоток* капилляров коры.",
                    },
                    {
                        "code": "03 // РИТМ",
                        "heading": "Стабильное окно сна при 18–19°C",
                        "text": "Даёт глимфатической системе вывести метаболический *мусор* без ночных сбоев.",
                    },
                ],
            },
            {
                "type": "cta",
                "badge": "БЕСПЛАТНЫЙ ПРОТОКОЛ В TELEGRAM",
                "title": "ЗАБЕРИ ПОЛНЫЙ НЕЙРО-ПРОТОКОЛ В НАШЕМ *TELEGRAM-БОТЕ*",
                "body": "Мы упаковали схему управления префронтальной корой, дофаминовый сброс и вечерний чек-лист сна в закрытый 6-страничный PDF-файл.",
                "lead_magnet_title": "Гайд «Нейро-Стек: Управление ПФК»",
                "cta_button": "ПИШИ «НЕЙРО» В КОММЕНТАРИИ ->",
                "footer_note": "Напиши кодовое слово *НЕЙРО* в комментарии или в Директ — бот @spectrnewsbot пришлет прямую ссылку на PDF за 5 секунд.",
            },
        ],
        "caption": (
            f"🧠 {t_title.upper()}\n\n"
            f"Большинство даже не замечает, как тема «{short_title}» напрямую бьёт по сосудам, вниманию и ясности головы — "
            "пока фокус не начинает рассыпаться к середине дня.\n\n"
            "📌 Листай карусель — там физиология и 3 понятных рычага без воды.\n\n"
            "🎁 Полный 6-страничный PDF «Нейро-Стек: Управление префронтальной корой» уже ждёт в Telegram.\n\n"
            "👉 Пиши слово НЕЙРО в комментарии или в Директ — вышлем прямую ссылку на выдачу за 5 секунд!\n\n"
            "#нейробиология #мозг #фокус #дофамин #сон #биохакинг #продуктивность"
        ),
    }


def _finalize_carousel_caption(deck_data: Dict, topic_title: str, raw_caption: str) -> str:
    """Гарантирует развёрнутый Instagram-текст с эмодзи, без звёздочек, с CTA и хэштегами."""
    default_tags = "#нейробиология #мозг #фокус #дофамин #сон #биохакинг #продуктивность"
    cta_block = (
        "🎁 Полный 6-страничный PDF «Нейро-Стек: Управление префронтальной корой» уже ждёт в Telegram.\n\n"
        "👉 Пиши слово НЕЙРО в комментарии или в Директ — вышлем прямую ссылку на выдачу за 5 секунд!"
    )

    caption = (raw_caption or "").replace("*", "").replace("`", "").strip()
    caption = re.sub(r"(?i)ссылка в шапке профиля\s*(?:или\s*)?", "", caption)
    caption = clean_russian_text(caption)

    has_paragraphs = caption.count("\n") >= 2
    if not caption or len(caption) < 320 or not has_paragraphs or _has_foreign_script(caption):
        # Модель выдала короткий рекламный огрызок — собираем живое описание прямо из слайдов
        slides = deck_data.get("slides") or []
        s1 = slides[0] if len(slides) > 0 else {}
        s2 = slides[1] if len(slides) > 1 else {}
        s3 = slides[2] if len(slides) > 2 else {}
        s4 = slides[3] if len(slides) > 3 else {}

        headline = (s1.get("title") or topic_title).replace("*", "").strip()
        subtitle = (s1.get("subtitle") or "").replace("*", "").strip()
        fact1 = (s2.get("callout") or "").replace("*", "").strip()
        if not fact1 and s2.get("body"):
            fact1 = str(s2.get("body")).replace("*", "").split("\n")[0].strip()
        fact2 = (s3.get("callout") or "").replace("*", "").strip()

        parts = [f"🧠 {headline}"]
        if subtitle:
            parts.append(subtitle)
        mechanism_lines = [line for line in (fact1, fact2) if line]
        if mechanism_lines:
            parts.append("⚡ " + "\n".join(mechanism_lines))

        steps = s4.get("steps") or []
        step_heads = [
            f"— {str(st.get('heading', '')).replace('*', '').strip()}"
            for st in steps[:3]
            if isinstance(st, dict) and st.get("heading")
        ]
        if step_heads:
            parts.append("📌 В карусели разобрали по шагам:\n" + "\n".join(step_heads))
        else:
            parts.append("📌 Листай карусель — там механизм и 3 понятных рычага без воды.")

        parts.append(cta_block)
        parts.append(default_tags)
        return "\n\n".join(parts)

    # Длинный текст от модели: докручиваем эмодзи, CTA и хэштеги при нехватке
    if not re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", caption):
        caption = f"🧠 {caption}"

    if "нейро" not in caption.lower():
        caption = f"{caption.rstrip()}\n\n{cta_block}"

    if len(re.findall(r"#\w+", caption)) < 3:
        caption = f"{caption.rstrip()}\n\n{default_tags}"

    return caption


async def generate_carousel_deck(custom_topic: Optional[str] = None) -> Tuple[Dict, str, str]:
    """
    Генерирует данные карусели через LLM или fallback-генератор,
    нормализует структуру и гарантирует отсутствие пустых слайдов.
    Возвращает: (deck_data, topic_title, post_caption)
    """
    if custom_topic and custom_topic.strip():
        topic_info = {
            "title": custom_topic.strip(),
            "category": "НЕЙРОБИОЛОГИЯ // РАЗБОР",
            "focus": f"Биохимия, физиология мозга и доказательная наука по теме «{custom_topic.strip()}»",
        }
    else:
        topic_info = get_next_carousel_topic()

    topic_title = topic_info["title"]
    user_prompt = (
        f"ТЕМА КАРУСЕЛИ (ПИШИ СТРОГО ПРО ЭТУ ТЕМУ): «{topic_title}»\n"
        f"Категория: {topic_info.get('category', 'НЕЙРОБИОЛОГИЯ // РАЗБОР')}\n"
        f"Ключевой фокус: {topic_info.get('focus', '')}\n\n"
        f"ВАЖНО: Не копируй пример про кофе из системного промпта — раскрой именно тему «{topic_title}».\n"
        f"Сгенерируй полный валидный JSON из 5 слайдов без капитанских советов и без советской тематики: "
        f"cover, content (факт 1 с 3 короткими метриками), content (факт 2 с 2 короткими метриками), "
        f"protocol (3 конкретных биохимических/поведенческих шага по теме с кодами '01 // ТЕГ'), cta (оффер на гайд в боте). "
        f"И для 'caption' напиши полноценный текст Instagram-поста (500–850 символов, на «ты», 4–5 эмодзи, БЕЗ звёздочек `*`, с НЕЙРО в конце и 6–8 хэштегами)."
    )

    deck_data = None
    post_caption = ""

    if OPENROUTER_API_KEY:
        models = list(dict.fromkeys(
            m for m in (OPENROUTER_MODEL, "meta-llama/llama-3.3-70b-instruct") if m
        ))
        headers = {
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "HTTP-Referer": "https://spectrmind.ru",
            "X-Title": "SpectrMind Carousel Generator",
        }
        client_kwargs = {"timeout": 45.0}
        if PROXY_URL:
            client_kwargs["proxy"] = PROXY_URL

        async with httpx.AsyncClient(**client_kwargs) as client:
            for model in models:
                use_json_format = True
                for attempt in range(2):
                    payload = {
                        "model": model,
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": user_prompt},
                        ],
                        "temperature": 0.5,
                        "max_tokens": 2200,
                    }
                    if use_json_format:
                        payload["response_format"] = {"type": "json_object"}
                    try:
                        resp = await client.post(
                            "https://openrouter.ai/api/v1/chat/completions",
                            headers=headers,
                            json=payload,
                        )
                        if resp.status_code == 400 and use_json_format:
                            use_json_format = False
                            payload.pop("response_format", None)
                            resp = await client.post(
                                "https://openrouter.ai/api/v1/chat/completions",
                                headers=headers,
                                json=payload,
                            )
                        if resp.status_code != 200:
                            logger.warning("Carousel API %s HTTP %d: %s", model, resp.status_code, resp.text[:160])
                            break

                        choices = resp.json().get("choices") or []
                        raw_content = choices[0].get("message", {}).get("content", "") if choices else ""
                        if not raw_content or _has_foreign_script(raw_content):
                            logger.warning("Carousel %s empty or leaked CJK (attempt %d)", model, attempt + 1)
                            continue

                        parsed = _parse_carousel_json(raw_content)
                        if parsed and isinstance(parsed.get("slides"), list) and len(parsed["slides"]) >= 4:
                            deck_data = parsed
                            post_caption = parsed.get("caption", "") or ""
                            break
                        logger.warning("Carousel %s returned invalid JSON/slides (attempt %d)", model, attempt + 1)
                    except Exception as e:
                        logger.warning("LLM carousel generation failed (%s attempt %d): %s", model, attempt + 1, e)
                if deck_data:
                    break

    if not deck_data:
        deck_data = _get_fallback_deck(topic_info)
        post_caption = deck_data.get("caption", "")

    # Прогоняем через нормализатор — это гарантирует заполнение всех слайдов!
    deck_data = normalize_deck(deck_data, topic_title)
    post_caption = _finalize_carousel_caption(deck_data, topic_title, post_caption)
    return deck_data, topic_title, post_caption


def render_carousel_images(deck_data: Dict, output_dir: str) -> List[str]:
    """Рендерит слайды в формате Cyan Edition и сохраняет в output_dir."""
    gen = SpectrCarouselGenerator(theme="cyan")
    return gen.render_deck(deck_data, output_dir=output_dir)
