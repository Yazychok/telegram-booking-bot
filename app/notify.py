from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup

from app.config import Settings

logger = logging.getLogger(__name__)


async def notify_admins(
    bot: Bot,
    settings: Settings,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    for admin_id in settings.admin_ids:
        try:
            await bot.send_message(admin_id, text, reply_markup=reply_markup)
        except Exception as exc:  # админ мог не запускать бота или заблокировать его
            logger.warning("Не удалось отправить уведомление админу %s: %s", admin_id, exc)
