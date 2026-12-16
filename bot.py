from __future__ import annotations

import asyncio
import contextlib
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from app.config import load_settings, resolve_db_path
from app.db import init_db
from app.handlers import admin, client
from app.reminders import reminder_loop

logger = logging.getLogger(__name__)


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        stream=sys.stdout,
    )
    settings = load_settings()
    db_path = resolve_db_path(settings)
    await init_db(db_path, work_start=settings.work_start, work_end=settings.work_end)
    logger.info("База данных: %s", db_path)
    if not settings.admin_ids:
        logger.warning("ADMIN_IDS не задан — уведомления о новых записях и /admin работать не будут.")

    session = AiohttpSession(proxy=settings.proxy_url) if settings.proxy_url else None
    bot = Bot(
        token=settings.bot_token,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    if settings.proxy_url:
        logger.info("Используется прокси: %s", settings.proxy_url)
    dp = Dispatcher(storage=MemoryStorage())
    dp["settings"] = settings
    dp["db_path"] = db_path
    dp.include_router(admin.router)
    dp.include_router(client.router)

    reminders_task = asyncio.create_task(reminder_loop(bot, settings, db_path))
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        me = await bot.get_me()
        logger.info("Бот запущен: @%s", me.username)
        await dp.start_polling(bot)
    finally:
        reminders_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reminders_task
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        print("Бот остановлен.")
