import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.types import BotCommand, MenuButtonCommands

from config import (
    BOT_TOKEN, CHANNEL_ID, DB_PATH, FUNNEL_DB_PATH, POST_TIMES, PROXY_URL, PREMIUM_CHANNEL_ID,
    PREMIUM_POST_TIMES, STARTUP_POST, describe_token,
)
from handlers import router
from scheduler import setup_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


async def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is not set in .env")
    if not CHANNEL_ID:
        raise RuntimeError("CHANNEL_ID is not set in .env")

    # Fail fast instead of silently stealing /start from the funnel bot.
    logger.info("Запускаюсь на %s", describe_token(BOT_TOKEN))

    session = None
    if PROXY_URL:
        session = AiohttpSession(proxy=PROXY_URL)
        logger.info("Using proxy: %s", PROXY_URL)

    bot = Bot(token=BOT_TOKEN, session=session)
    dp = Dispatcher()
    dp.include_router(router)

    # База подписчиков для выдачи бесплатного гайда по /start
    from database import init_db
    try:
        await init_db(DB_PATH)
    except Exception:
        logger.exception("Не удалось подготовить базу подписчиков")

    # База автоворонки дожима и запуск фонового воркера (каждые 30 секунд)
    from funnel import init_funnel_db, funnel_worker
    try:
        await init_funnel_db(FUNNEL_DB_PATH)
    except Exception:
        logger.exception("Не удалось подготовить базу воронки")

    funnel_task = asyncio.create_task(funnel_worker(bot, db_path=FUNNEL_DB_PATH, poll_interval=30))

    setup_scheduler(bot)
    logger.info("Bot started. Channel: %s, schedule: %s", CHANNEL_ID, POST_TIMES)
    if PREMIUM_CHANNEL_ID:
        logger.info("Premium channel: %s, schedule: %s", PREMIUM_CHANNEL_ID, PREMIUM_POST_TIMES)

    # Optional test post on startup, so a restart can be verified in the channel.
    # Отключено по умолчанию: перезапуск сервиса не должен дёргать подписчиков.
    # Включить для разовой проверки: STARTUP_POST=true
    if STARTUP_POST:
        try:
            from datetime import datetime, timezone, timedelta
            from content.generator import generate_for_slot
            from scheduler import send_post
            now = datetime.now(timezone(timedelta(hours=3)))
            ctype, post = await generate_for_slot(now.hour)
            # Только контент: ни CTA, ни кнопок — это не рекламный пост.
            await send_post(bot, ctype, post, with_cta=False, with_buttons=False)
            logger.info("Startup post sent [%s]", ctype)
        except Exception:
            logger.exception("Startup post failed")
    else:
        logger.info("Startup post disabled (STARTUP_POST=false)")

    try:
        await bot.set_my_commands([
            BotCommand(command="buy", description="Полный 21-дневный протокол (1 990 ₽) и Клуб"),
            BotCommand(command="free", description="Скачать бесплатный 6-стр. PDF-гайд"),
            BotCommand(command="start", description="Главное меню"),
            BotCommand(command="help", description="Помощь и список команд"),
        ])
        await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except Exception:
        logger.warning("Не удалось зарегистрировать меню команд бота")

    try:
        await dp.start_polling(bot)
    finally:
        funnel_task.cancel()
        try:
            await funnel_task
        except (asyncio.CancelledError, Exception):
            pass
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
