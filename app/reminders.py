from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot

from app import db
from app.config import Settings
from app.formatting import appointment_text

logger = logging.getLogger(__name__)

TIME_FORMAT = "%Y-%m-%d %H:%M"


async def send_due_reminders(
    bot: Bot,
    settings: Settings,
    db_path: str,
    now: datetime | None = None,
) -> int:
    """Отправляет напоминания клиентам, у которых визит в ближайшие N часов.

    Возвращает количество обработанных записей.
    """
    if settings.reminder_hours_before <= 0:
        return 0
    tz = ZoneInfo(settings.timezone)
    now = now.astimezone(tz) if now is not None else datetime.now(tz)
    until = now + timedelta(hours=settings.reminder_hours_before)

    appts = await db.get_due_reminders(
        db_path,
        now.strftime(TIME_FORMAT),
        until.strftime(TIME_FORMAT),
    )
    for appt in appts:
        text = (
            "⏰ <b>Напоминание о записи</b>\n\n"
            f"{appointment_text(appt, show_status=False)}\n\n"
            "Если планы изменились, запись можно отменить в разделе «🗂 Мои записи»."
        )
        try:
            await bot.send_message(appt["user_id"], text)
        except Exception as exc:  # клиент мог заблокировать бота
            logger.warning("Не удалось отправить напоминание по записи %s: %s", appt["id"], exc)
        # отмечаем в любом случае, чтобы не пытаться бесконечно
        await db.mark_reminded(db_path, appt["id"])
    if appts:
        logger.info("Отправлено напоминаний: %s", len(appts))
    return len(appts)


async def reminder_loop(bot: Bot, settings: Settings, db_path: str) -> None:
    """Фоновая задача: периодически проверяет, кому пора напомнить о записи."""
    if settings.reminder_hours_before <= 0:
        logger.info("Напоминания отключены (REMINDER_HOURS_BEFORE=0)")
        return
    while True:
        try:
            await send_due_reminders(bot, settings, db_path)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Ошибка в цикле напоминаний")
        await asyncio.sleep(settings.reminder_poll_seconds)
