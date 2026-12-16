from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app import db
from app.callbacks import AdminCB
from app.config import Settings
from app.formatting import STATUS_LABELS, appointment_text
from app.keyboards import appointment_admin_keyboard
from app.slots import human_date

router = Router(name="admin")

ACTION_TO_STATUS = {"confirm": "confirmed", "done": "done", "cancel": "cancelled"}


def _is_admin(user_id: int, settings: Settings) -> bool:
    return user_id in settings.admin_ids


def _today(settings: Settings) -> date:
    return datetime.now(ZoneInfo(settings.timezone)).date()


def _admin_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📅 Сегодня", callback_data=AdminCB(action="today").pack()),
                InlineKeyboardButton(text="📅 Завтра", callback_data=AdminCB(action="tomorrow").pack()),
            ],
            [InlineKeyboardButton(text="📋 Все активные", callback_data=AdminCB(action="all").pack())],
        ]
    )


async def _send_appointments(message: Message, title: str, appts: list[dict]) -> None:
    if not appts:
        await message.answer(f"{title}\n\nЗаписей нет.")
        return
    await message.answer(title)
    for appt in appts:
        await message.answer(appointment_text(appt), reply_markup=appointment_admin_keyboard(appt))


@router.message(Command("admin"))
async def cmd_admin(message: Message, settings: Settings):
    if not _is_admin(message.from_user.id, settings):
        await message.answer(
            "⛔ Команда только для администратора.\n"
            f"Ваш Telegram ID: <code>{message.from_user.id}</code>\n"
            "Добавьте его в ADMIN_IDS в файле .env и перезапустите бота."
        )
        return
    await message.answer("🛠 <b>Админ-панель</b>\nВыберите раздел:", reply_markup=_admin_menu_keyboard())


@router.callback_query(AdminCB.filter())
async def on_admin_callback(
    callback: CallbackQuery,
    callback_data: AdminCB,
    settings: Settings,
    db_path: str,
    bot: Bot,
):
    if not _is_admin(callback.from_user.id, settings):
        await callback.answer("Нет доступа", show_alert=True)
        return

    action = callback_data.action
    today = _today(settings)

    if action in ("today", "tomorrow"):
        day = today if action == "today" else today + timedelta(days=1)
        appts = await db.get_appointments_by_date(db_path, day.isoformat())
        title = f"📅 <b>Записи на {human_date(day, today)}</b>"
        await _send_appointments(callback.message, title, appts)
        await callback.answer()
        return

    if action == "all":
        appts = await db.get_all_active(db_path, today.isoformat())
        await _send_appointments(callback.message, "📋 <b>Все активные записи</b>", appts)
        await callback.answer()
        return

    new_status = ACTION_TO_STATUS.get(action)
    if new_status is None:
        await callback.answer("Неизвестное действие", show_alert=True)
        return

    appt = await db.get_appointment(db_path, callback_data.appt_id)
    if not appt:
        await callback.answer("Запись не найдена", show_alert=True)
        return
    changed = await db.set_status(db_path, appt["id"], new_status)
    if not changed:
        await callback.answer("Запись уже обработана", show_alert=True)
        return

    appt["status"] = new_status
    try:
        await callback.message.edit_text(appointment_text(appt))
    except TelegramBadRequest:
        pass
    await callback.answer(f"Статус: {STATUS_LABELS[new_status]}")

    if new_status == "confirmed":
        try:
            await bot.send_message(
                appt["user_id"],
                f"✅ <b>Ваша запись подтверждена!</b>\n\n{appointment_text(appt)}",
            )
        except Exception:
            pass
    elif new_status == "cancelled":
        try:
            await bot.send_message(
                appt["user_id"],
                f"❌ <b>Ваша запись отменена администратором</b>\n\n{appointment_text(appt)}",
            )
        except Exception:
            pass
