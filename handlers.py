import logging
import os

from aiogram import F, Router
from aiogram.types import CallbackQuery, FSInputFile, InputMediaPhoto, Message
from aiogram.filters import CommandStart, Command

import database
from config import (
    ADMIN_ID,
    CHANNEL_ID,
    DB_PATH,
    FUNNEL_DB_PATH,
    LEAD_MAGNET_CAPTION,
    PDF_PATH,
    PREMIUM_CHANNEL_ID,
    build_buy_keyboard,
    build_lead_magnet_keyboard,
    build_welcome_keyboard,
)
from content.generator import PollPost, generate_content, generate_premium_content
from content.html_formatter import format_post_html, split_post_for_photo
from content.image_generator import generate_post_image
from content.prompts import CONTENT_TYPES, PREMIUM_CONTENT_TYPES
from scheduler import send_post

logger = logging.getLogger(__name__)
router = Router()

# Русские псевдонимы, чтобы не набирать ключи вручную.
TYPE_ALIASES = {
    "бады": "supplement_recap",
    "бад": "supplement_recap",
    "добавки": "supplement_recap",
    "новости": "health_news",
    "новость": "health_news",
    "здоровье": "health_news",
    "загадка": "brain_curiosity",
    "загадки": "brain_curiosity",
    "миф": "myth_buster",
    "исследование": "research_digest",
    "протокол": "micro_protocol",
    "утро": "morning_routine",
    "вечер": "evening_reflection",
    "опрос": "poll",
}


def _resolve_type(requested: str, valid_types) -> str:
    """Map a user-supplied argument (or Russian alias) to a content type key."""
    key = requested.strip().lower()
    if key in valid_types:
        return key
    return TYPE_ALIASES.get(key, "")


def _is_admin(user_id: int) -> bool:
    return ADMIN_ID == 0 or user_id == ADMIN_ID


def _start_source(message: Message) -> str:
    """Метка источника из ссылки вида t.me/bot?start=ig.

    Telegram присылает её как текст команды: «/start ig». Без метки — пустая
    строка, и человек попадёт в группу «без метки».
    """
    text = (message.text or "").strip()
    parts = text.split(maxsplit=1)
    if len(parts) < 2:
        return ""
    return parts[1].strip()[:64]


BUY_OFFER_TEXT = (
    "🧠 <b>Полная система «SPECTRMIND // НЕЙРО ПРОТОКОЛЫ» (21 день)</b>\n\n"
    "Если ты готов забрать максимум концентрации, энергии и глубокого сна без выгорания:\n\n"
    "<b>1️⃣ Полный нейро-курс «НЕЙРО ПРОТОКОЛЫ» — 1 990 ₽</b> (вместо <s>3 990 ₽</s>)\n"
    "• <b>Дофаминовый детокс 2.0:</b> восстановление рецепторов D2 за 7 дней\n"
    "• <b>Архитектура сна:</b> синхронизация глубокого сна NREM 3 и REM\n"
    "• <b>Матрица решений и сосуды:</b> 4 часа сверхглубокой работы вместо 12 часов суеты\n"
    "• <b>Календари циклирования (90 дней)</b> + <b>БОНУС 7 дней в SPECTR CLUB</b>\n\n"
    "<b>2️⃣ Закрытый клуб SPECTR CLUB — 990 ₽/мес</b>\n"
    "• Ежедневные утренние микро-протоколы в 8:00, разборы исследований и поддержка комьюнити\n\n"
    "<i>Сразу после оплаты через Robokassa материалы придут на указанный email, "
    "а ссылка в закрытый клуб активируется автоматически.\n"
    "Нужен сначала бесплатный 6-страничный мини-гайд? Нажми кнопку ниже.</i>\n\n"
    "Выбирай формат 👇"
)


async def _send_buy_offer(message: Message, user_id: int) -> None:
    """Отправить экран выбора и оплаты полной системы / клуба."""
    await message.answer(
        BUY_OFFER_TEXT,
        parse_mode="HTML",
        reply_markup=build_buy_keyboard(user_id=user_id, include_free_pdf=True),
        disable_web_page_preview=True,
    )


async def _send_free_guide(message: Message, user, source: str = "") -> None:
    """Отправить бесплатный PDF-протокол и запланировать автоворонку."""
    if not os.path.exists(PDF_PATH):
        logger.error("PDF не найден: %s", PDF_PATH)
        await message.answer(
            "\u26a0\ufe0f Гайд временно недоступен. Напиши нам — отправим вручную."
        )
        return

    first_name = ((getattr(user, "first_name", None) or "") if user else "").strip() or "друг"
    user_id = user.id if user else message.chat.id
    username = getattr(user, "username", None) if user else None

    greeting = (
        f"Привет, {first_name}! 🧠\n\n"
        "Твой доступ к протоколу <b>SpectrMind</b> открыт.\n"
        "Скачивай PDF-руководство ниже 👇"
    )
    # Если пользователь зашёл без рекламной метки (например, из канала) — сразу даём ссылку на /buy и кнопки оплаты
    include_pay = not bool((source or "").strip())
    if include_pay:
        greeting += "\n\nНужна сразу полная 21-дневная система (1 990 ₽) или клуб (990 ₽/мес)? Жми 👉 /buy"

    await message.answer(greeting, parse_mode="HTML")
    kb = build_lead_magnet_keyboard(user_id=user_id, include_pay=True) if include_pay else build_welcome_keyboard()
    await message.answer_document(
        document=FSInputFile(PDF_PATH, filename="SPECTR_Prefrontal_Protocol.pdf"),
        caption=LEAD_MAGNET_CAPTION,
        reply_markup=kb,
        parse_mode="HTML",
    )
    logger.info("Гайд выдан пользователю %s (@%s), источник: %s",
                user_id, username or "-", source or "без метки")

    # Планируем автоворонку дожима (шаги 15 мин, завтра 14:00 МСК, 48 ч)
    try:
        from funnel import schedule_user_funnel
        await schedule_user_funnel(user_id, db_path=FUNNEL_DB_PATH)
    except Exception:
        logger.exception("Не удалось запланировать автоворонку для %s", user_id)


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    """Приветствие + выдача бесплатного гайда или меню оплаты."""
    user = message.from_user
    source = _start_source(message)
    try:
        await database.add_subscriber(
            DB_PATH,
            user_id=user.id,
            username=user.username,
            first_name=user.first_name,
            source=source,
        )
    except Exception:
        # Учёт подписчика не должен мешать выдаче гайда.
        logger.exception("Не удалось сохранить подписчика %s", user.id)

    src_low = source.lower()

    # Активация 7-дневного бонусного доступа в SPECTR CLUB для покупателей гайда
    if src_low.startswith("trial7"):
        from trial_club import activate_7day_trial, build_renew_keyboard
        ok, payload = await activate_7day_trial(
            message.bot,
            user_id=user.id,
            username=user.username,
            source=source,
            db_path=FUNNEL_DB_PATH,
        )
        if ok:
            from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
            kb = InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="🔒 Войти в SPECTR CLUB (7 дней)", url=payload)]]
            )
            await message.answer(
                "🎁 <b>Бонус активирован: 7 дней в SPECTR CLUB</b>\n\n"
                "Твоя персональная одноразовая ссылка-пропуск готова.\n\n"
                "<b>Условия доступа:</b>\n"
                "• Доступ открыт ровно на <b>7 дней</b> с момента активации.\n"
                "• За 24 часа до окончания бот напомнит и предложит продлить участие (990 ₽/мес).\n"
                "• Через 7 дней доступ закрывается автоматически.\n\n"
                "Жми кнопку ниже, чтобы вступить 👇",
                parse_mode="HTML",
                reply_markup=kb,
            )
        else:
            await message.answer(
                f"ℹ️ {payload}",
                parse_mode="HTML",
                reply_markup=build_renew_keyboard(user.id),
                disable_web_page_preview=True,
            )
        return

    # По умолчанию (голый /start без метки или ?start=buy) сразу ведём в сценарий /buy,
    # чтобы любой переход из канала или поиска сразу видел покупку 21-дневного протокола и клуба.
    if not src_low or src_low.startswith("buy") or src_low in ("protocol", "guide_full", "club", "tariffs", "pay"):
        await _send_buy_offer(message, user.id)
        try:
            from funnel import schedule_user_funnel
            await schedule_user_funnel(user.id, db_path=FUNNEL_DB_PATH)
        except Exception:
            logger.exception("Не удалось запланировать автоворонку для %s", user.id)
        return

    await _send_free_guide(message, user, source=source)


@router.message(Command("buy", "tariffs", "protocol"))
async def cmd_buy(message: Message) -> None:
    """Показать экран покупки полного 21-дневного курса и подписки на клуб."""
    await _send_buy_offer(message, message.from_user.id)


@router.message(Command("free", "guide"))
async def cmd_free_guide(message: Message) -> None:
    """Выдача бесплатного PDF-протокола по команде."""
    await _send_free_guide(message, message.from_user, source="free_cmd")


@router.callback_query(F.data == "get_free_guide")
async def cb_get_free_guide(callback: CallbackQuery) -> None:
    """Выдача бесплатного PDF по кнопке из меню покупки."""
    await callback.answer()
    if callback.message:
        await _send_free_guide(callback.message, callback.from_user, source="buy_free_sample")


@router.message(Command("funnel"))
async def cmd_funnel(message: Message) -> None:
    """Статистика автоворонки дожима (админ)."""
    if not _is_admin(message.from_user.id):
        await message.answer("⚠️ Эта команда только для админа.")
        return
    try:
        from funnel import get_funnel_stats
        stats = await get_funnel_stats(FUNNEL_DB_PATH)
    except Exception:
        logger.exception("Не удалось прочитать статистику воронки")
        await message.answer("❌ Не удалось получить статистику воронки.")
        return

    total = stats.get("total_users", 0)
    statuses = stats.get("statuses", {})
    steps = stats.get("steps", {})

    lines = [
        "📊 <b>Статистика автоворонки дожима:</b>",
        f"👥 Всего пользователей в воронке: <b>{total}</b>",
        f"⏳ В ожидании (pending): <b>{statuses.get('pending', 0)}</b>",
        f"✅ Отправлено (sent): <b>{statuses.get('sent', 0)}</b>",
        f"🚫 Заблокировали (blocked): <b>{statuses.get('blocked', 0)}</b>",
        f"⚠️ Ошибки (failed): <b>{statuses.get('failed', 0)}</b>",
        "",
        "<b>По шагам:</b>",
        f"• Шаг 1 (+15 мин): отправлено <b>{steps.get(1, {}).get('sent', 0)}</b>, ждёт <b>{steps.get(1, {}).get('pending', 0)}</b>",
        f"• Шаг 2 (завтра 14:00 МСК): отправлено <b>{steps.get(2, {}).get('sent', 0)}</b>, ждёт <b>{steps.get(2, {}).get('pending', 0)}</b>",
        f"• Шаг 3 (+48 ч): отправлено <b>{steps.get(3, {}).get('sent', 0)}</b>, ждёт <b>{steps.get(3, {}).get('pending', 0)}</b>",
    ]
    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("trials"))
async def cmd_trials(message: Message) -> None:
    """Статистика 7-дневных триалов в SPECTR CLUB (админ)."""
    if not _is_admin(message.from_user.id):
        await message.answer("⚠️ Эта команда только для админа.")
        return
    try:
        from trial_club import get_trial_stats
        stats = await get_trial_stats(FUNNEL_DB_PATH)
    except Exception:
        logger.exception("Не удалось прочитать статистику триалов")
        await message.answer("❌ Не удалось получить статистику триалов.")
        return

    await message.answer(
        "🎟 <b>7-дневные доступы в SPECTR CLUB:</b>\n\n"
        f"🟢 Активны сейчас: <b>{stats.get('active', 0)}</b>\n"
        f"⌛️ Завершились (исключены): <b>{stats.get('expired', 0)}</b>\n"
        f"💎 Продлили подписку: <b>{stats.get('converted', 0)}</b>\n\n"
        "<i>Чтобы не удалять оплатившего подписчика: /paid USER_ID</i>",
        parse_mode="HTML",
    )


@router.message(Command("paid"))
async def cmd_paid(message: Message) -> None:
    """Отметить пользователя как оплатившего клуб, чтобы отменить автокик (админ)."""
    if not _is_admin(message.from_user.id):
        await message.answer("⚠️ Эта команда только для админа.")
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().isdigit():
        await message.answer("Использование: <code>/paid 123456789</code>", parse_mode="HTML")
        return
    target_id = int(parts[1].strip())
    from trial_club import mark_trial_converted
    updated = await mark_trial_converted(target_id, db_path=FUNNEL_DB_PATH)
    if updated:
        await message.answer(f"✅ Пользователь <code>{target_id}</code> отмечен как оплативший (не будет удалён).", parse_mode="HTML")
    else:
        await message.answer(f"ℹ️ Пользователь <code>{target_id}</code> не найден среди триалов.", parse_mode="HTML")


@router.message(Command("subscribers"))
async def cmd_subscribers(message: Message) -> None:
    """Сколько человек получили бесплатный гайд и откуда они пришли (админ)."""
    if not _is_admin(message.from_user.id):
        await message.answer("\u26a0\ufe0f Эта команда только для админа.")
        return
    try:
        count = await database.get_subscriber_count(DB_PATH)
        stats = await database.get_source_stats(DB_PATH)
    except Exception:
        logger.exception("Не удалось получить число подписчиков")
        await message.answer("\u274c Не удалось прочитать базу подписчиков.")
        return

    lines = [f"\U0001f465 Получили бесплатный гайд: <b>{count}</b>"]
    if stats:
        lines.append("\n<b>Откуда пришли:</b>")
        for row in stats:
            lines.append(f"  {row['source']} — {row['count']}")
        lines.append(
            "\n<i>Метка берётся из ссылки: t.me/spectrnewsbot?start=ig</i>"
        )
    await message.answer("\n".join(lines), parse_mode="HTML")


def _rubric_lines(types_map) -> str:
    return "\n".join(f"{ct.emoji} {ct.label}" for ct in types_map.values())


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        "\U0001f4a1 <b>Как работает бот:</b>\n\n"
        "\u2699\ufe0f Публикует один пост в день в канал SpectrMind. "
        "Рубрика выбирается случайно, утром чаще выпадают протоколы.\n\n"
        f"<b>Бесплатный канал:</b>\n{_rubric_lines(CONTENT_TYPES)}\n\n"
        f"<b>Премиум (в личку):</b>\n{_rubric_lines(PREMIUM_CONTENT_TYPES)}\n\n"
        "<b>Генерация:</b>\n"
        "/generate — случайная рубрика\n"
        "/generate бады — конкретная рубрика (можно по-русски)\n"
        "/post бады — опубликовать в канал (админ)\n"
        "/generate_premium — премиум пост\n"
        "/post_premium — отправить в личку (админ)\n\n"
        "<b>Карусели Instagram (Cyan Edition):</b>\n"
        "/carousel — сгенерировать 5 слайдов и текст поста в личку\n"
        "/carousel [тема] — карусель на свою тему\n\n"
        "<b>Аналитика и воронка (админ):</b>\n"
        "/subscribers — статистика подписчиков и источников\n"
        "/funnel — статистика автоворонки дожима",
        parse_mode="HTML",
    )


@router.message(Command("diagnose"))
async def cmd_diagnose(message: Message) -> None:
    """Show which models and transport settings are actually working."""
    if not _is_admin(message.from_user.id):
        await message.answer("\u26a0\ufe0f Эта команда только для админа.")
        return

    from config import OPENROUTER_MODEL, PROXY_URL
    from content.generator import check_api_health

    await message.answer("\U0001f50d Проверяю модели, это займёт до минуты...")

    icons = {"ok": "\u2705", "fail": "\u26a0\ufe0f", "error": "\u274c"}
    bullet = "\u2022"
    lines = ["<b>\U0001f50d Диагностика</b>\n"]
    lines.append(f"Прокси: <code>{PROXY_URL or 'не настроен'}</code>")
    lines.append(f"Основная модель: <code>{OPENROUTER_MODEL}</code>\n")

    results = await check_api_health()
    for status, model, detail in results:
        icon = icons.get(status, bullet)
        lines.append(f"{icon} <code>{model}</code>\n    {detail}")

    working = [r for r in results if r[0] == "ok"]
    if working:
        lines.append(
            f"\n\u2705 Отвечают: {len(working)} из {len(results)}. "
            f"Публикация пойдёт через <code>{working[0][1]}</code>."
        )
    else:
        lines.append(
            "\n\u274c Ни одна модель не ответила. Проверь, запущен ли прокси "
            "на указанном порту, и верен ли <code>OPENROUTER_MODEL</code>."
        )

    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("types"))
async def cmd_types(message: Message) -> None:
    lines = ["<b>\U0001f4cb Типы контента:</b>\n"]
    lines.append("<b>Бесплатный канал:</b>")
    for ct in CONTENT_TYPES.values():
        lines.append(f"{ct.emoji} <code>{ct.key}</code> \u2014 {ct.label} (вес {ct.weight})")
    lines.append("\n<b>Премиум (в личку):</b>")
    for ct in PREMIUM_CONTENT_TYPES.values():
        lines.append(f"{ct.emoji} <code>{ct.key}</code> \u2014 {ct.label} (вес {ct.weight})")
    lines.append(
        "\n<b>Русские псевдонимы:</b>\n"
        + ", ".join(f"<code>{alias}</code>" for alias in sorted(TYPE_ALIASES))
        + "\n\nПример: <code>/generate бады</code>"
    )
    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("schedule"))
async def cmd_schedule(message: Message) -> None:
    from config import POST_TIMES, PREMIUM_POST_TIMES
    times = ", ".join(POST_TIMES)
    text = (
        f"\U0001f4c5 <b>Расписание постов:</b>\n\n"
        f"<b>Бесплатный канал:</b>\n"
        f"Время (МСК): {times}\n"
        f"Канал: {CHANNEL_ID or 'не задан'}\n"
    )
    premium_times = ", ".join(PREMIUM_POST_TIMES)
    text += (
        f"\n<b>Премиум (в личку админа):</b>\n"
        f"Время (МСК): {premium_times}\n"
    )
    text += "\n<i>Рубрика для каждого поста выбирается автоматически из ротации.</i>"
    await message.answer(text, parse_mode="HTML")


async def _parse_requested_type(message: Message, valid_types) -> tuple:
    """Parse the optional type argument. Returns (content_type, error_sent)."""
    args = message.text.split(maxsplit=1)
    if len(args) <= 1:
        return None, False

    requested = args[1].strip()
    resolved = _resolve_type(requested, valid_types)
    if resolved:
        return resolved, False

    valid = ", ".join(valid_types.keys())
    await message.answer(
        f"\u274c Неизвестный тип: <code>{requested}</code>\n\n"
        f"Доступные: {valid}\n"
        f"Можно по-русски: {', '.join(sorted(TYPE_ALIASES))}",
        parse_mode="HTML",
    )
    return None, True


def _preview(ctype: str, post) -> str:
    """Human-readable preview text for a generated post."""
    if isinstance(post, PollPost):
        options = "\n".join(f"  \u2022 {opt}" for opt in post.options)
        parts = []
        if post.intro:
            parts.append(post.intro)
        parts.append(f"\u2753 {post.question}")
        parts.append(options)
        if post.hashtags:
            parts.append(post.hashtags)
        return "\n\n".join(parts)
    return post


@router.message(Command("generate"))
async def cmd_generate(message: Message) -> None:
    content_type, error = await _parse_requested_type(message, CONTENT_TYPES)
    if error:
        return

    await message.answer("\u23f3 Генерирую пост...")

    try:
        ctype, post = await generate_content(content_type)
        label = CONTENT_TYPES[ctype].label
        await message.answer(
            f"<b>\U0001f4dd Превью ({label}):</b>\n\n{_preview(ctype, post)}",
            parse_mode=None,
        )
    except Exception as e:
        logger.exception("Generation failed")
        await message.answer(f"❌ Ошибка генерации: {e}")


@router.message(Command("post"))
async def cmd_post(message: Message) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("⚠️ Эта команда только для админа.")
        return

    content_type, error = await _parse_requested_type(message, CONTENT_TYPES)
    if error:
        return

    await message.answer(f"⏳ Генерирую пост и визуал для бесплатного канала ({CHANNEL_ID})...")

    try:
        ctype, post = await generate_content(content_type)
        image_path = None
        try:
            post_str = post.context_text if isinstance(post, PollPost) else str(post)
            image_path = await generate_post_image(post_str[:500] or "Нейронаука", ctype)
        except Exception as e_img:
            logger.warning("Post image generation skipped: %s", e_img)
            image_path = None

        await send_post(message.bot, ctype, post, with_cta=False, image_path=image_path)
        label = CONTENT_TYPES[ctype].label
        await message.answer(f"✅ Опубликовано ({label}) в {CHANNEL_ID}")
    except Exception as e:
        logger.exception("Post failed")
        await message.answer(
            f"❌ Ошибка публикации: {e}\n\n"
            f"Проверь: права бота в канале <code>{CHANNEL_ID}</code> и модель в /diagnose.",
            parse_mode="HTML",
        )


@router.message(Command("carousel", "daily"))
async def cmd_carousel(message: Message) -> None:
    """Генерирует и присылает 5 слайдов карусели Cyan Edition + текст поста в Telegram."""
    if not _is_admin(message.from_user.id):
        await message.answer("⚠️ Эта команда доступна только администратору.")
        return

    custom_topic = None
    if message.text and " " in message.text:
        custom_topic = message.text.partition(" ")[2].strip()

    wait_msg = await message.answer(
        "⚡ <b>Генерирую карусель Spectr Mind (Cyan Edition)...</b>\n\n"
        "<i>Подбираю тему из советского архива нейробиологии, генерирую структуру и рендерю 5 слайдов...</i>",
        parse_mode="HTML",
    )

    try:
        from carousel_tool.carousel_ai import generate_carousel_deck, render_carousel_images

        deck_data, topic_title, caption = await generate_carousel_deck(custom_topic)

        out_dir = os.path.join("carousel_tool", "output_tg")
        os.makedirs(out_dir, exist_ok=True)
        files = render_carousel_images(deck_data, output_dir=out_dir)

        if not files or len(files) < 4:
            await wait_msg.edit_text("❌ Ошибка: не удалось отрендерить слайды.")
            return

        # 1. Отправляем альбом из 5 слайдов
        media_group = []
        for idx, f_path in enumerate(files):
            cap = f"⚡ <b>SPECTR MIND // {topic_title}</b>\nСлайды 1–{len(files)}" if idx == 0 else None
            media_group.append(InputMediaPhoto(media=FSInputFile(f_path), caption=cap, parse_mode="HTML" if cap else None))

        await message.answer_media_group(media=media_group)

        # 2. Отправляем готовый текст поста для Instagram
        caption_text = caption or (
            f"🧠 {topic_title}\n\n"
            "Листай карусель — там подробная схема из 3 шагов.\n\n"
            "🎁 Забери бесплатный 6-страничный PDF-протокол по управлению префронтальной корой.\n"
            "Пиши слово НЕЙРО в комментарии или в Директ — вышлем прямую ссылку на выдачу в Telegram!\n\n"
            "#нейробиология #мозг #сосуды #память #бехтерева #биохакинг #здоровье"
        )
        await message.answer(
            f"📋 <b>Текст для описания поста в Instagram (скопируй и выкладывай):</b>\n\n{caption_text}",
            parse_mode=None,
        )
        await wait_msg.delete()
    except Exception as e:
        logger.exception("Carousel generation failed: %s", e)
        await wait_msg.edit_text(f"❌ Ошибка генерации карусели: {e}")


@router.message(Command("generate_premium"))
async def cmd_generate_premium(message: Message) -> None:
    content_type, error = await _parse_requested_type(message, PREMIUM_CONTENT_TYPES)
    if error:
        return

    await message.answer("⏳ Генерирую премиум пост...")

    try:
        ctype, text = await generate_premium_content(content_type)
        label = PREMIUM_CONTENT_TYPES[ctype].label
        await message.answer(
            f"<b>📝 Премиум превью ({label}):</b>\n\n{text}",
            parse_mode=None,
        )
    except Exception as e:
        logger.exception("Premium generation failed")
        await message.answer(f"❌ Ошибка генерации премиум поста: {e}")


@router.message(Command("post_premium"))
async def cmd_post_premium(message: Message) -> None:
    if not _is_admin(message.from_user.id):
        await message.answer("⚠️ Эта команда только для админа.")
        return

    content_type, error = await _parse_requested_type(message, PREMIUM_CONTENT_TYPES)
    if error:
        return

    target_chat = PREMIUM_CHANNEL_ID or ADMIN_ID
    dest_name = f"в Spectr Private ({target_chat})" if PREMIUM_CHANNEL_ID else "в личку"
    await message.answer(f"⏳ Генерирую премиум пост и визуал для публикации {dest_name}...")

    try:
        ctype, text = await generate_premium_content(content_type)
        formatted_text = format_post_html(text)

        # Генерация изображения
        image_path = None
        try:
            image_path = await generate_post_image(text[:500], ctype)
        except Exception as e:
            logger.warning("Premium image generation failed: %s", e)

        if hasattr(message.bot, "send_photo") and image_path and os.path.exists(image_path):
            try:
                photo = FSInputFile(image_path)
                if len(formatted_text) <= 1024:
                    await message.bot.send_photo(
                        chat_id=target_chat, photo=photo, caption=formatted_text, parse_mode="HTML"
                    )
                else:
                    caption_part, remainder_part = split_post_for_photo(formatted_text, max_caption_len=900)
                    if caption_part:
                        await message.bot.send_photo(
                            chat_id=target_chat, photo=photo, caption=caption_part, parse_mode="HTML"
                        )
                        await message.bot.send_message(
                            chat_id=target_chat, text=remainder_part, parse_mode="HTML"
                        )
                    else:
                        await message.bot.send_photo(chat_id=target_chat, photo=photo)
                        await message.bot.send_message(
                            chat_id=target_chat, text=formatted_text, parse_mode="HTML"
                        )
            except Exception as e_ph:
                logger.warning("Failed to send premium photo (%s), trying photo + message...", e_ph)
                try:
                    photo = FSInputFile(image_path)
                    await message.bot.send_photo(chat_id=target_chat, photo=photo)
                    await message.bot.send_message(
                        chat_id=target_chat, text=formatted_text, parse_mode="HTML"
                    )
                except Exception:
                    await message.bot.send_message(
                        chat_id=target_chat, text=formatted_text, parse_mode="HTML"
                    )
        else:
            try:
                await message.bot.send_message(
                    chat_id=target_chat, text=formatted_text, parse_mode="HTML"
                )
            except Exception:
                await message.bot.send_message(chat_id=target_chat, text=text, parse_mode=None)

        label = PREMIUM_CONTENT_TYPES[ctype].label
        await message.answer(f"✅ Опубликовано ({label}) {dest_name}")
    except Exception as e:
        logger.exception("Premium post failed")
        await message.answer(
            f"❌ Ошибка публикации: {e}\n\n"
            f"<b>Проверь:</b>\n"
            f"1. Добавлен ли бот в канал <code>{target_chat}</code> как <b>Администратор</b> с правом публикации сообщений.\n"
            f"2. Правильность <code>PREMIUM_CHANNEL_ID</code> в <code>.env</code> (формат: <code>-100...</code>).\n"
            f"3. Доступность модели ИИ (проверь командой /diagnose).",
            parse_mode="HTML",
        )


@router.message(Command("invite"))
async def cmd_invite(message: Message) -> None:
    """Генерация одноразовой инвайт-ссылки в закрытый канал (админ)."""
    if not _is_admin(message.from_user.id):
        await message.answer("⚠️ Эта команда только для админа.")
        return

    if not PREMIUM_CHANNEL_ID:
        await message.answer("⚠️ PREMIUM_CHANNEL_ID не настроен в .env")
        return

    try:
        invite = await message.bot.create_chat_invite_link(
            chat_id=PREMIUM_CHANNEL_ID,
            member_limit=1,
            name=f"Admin link {message.from_user.id}",
        )
        await message.answer(
            f"🔗 <b>Одноразовая ссылка в Spectr Private:</b>\n\n{invite.invite_link}\n\n"
            f"<i>Лимит: 1 вход. Можно отправить клиенту в Direct или подарить 7 дней доступа.</i>",
            parse_mode="HTML",
        )
    except Exception as e:
        logger.exception("Failed to create invite link")
        await message.answer(
            f"❌ Ошибка создания ссылки: {e}\n\n"
            "Убедись, что бот добавлен в канал как администратор с правом «Управление ссылками приглашений»."
        )
