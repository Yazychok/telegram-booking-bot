from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from app.callbacks import AdminCB, CancelCB


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📅 Записаться"), KeyboardButton(text="🗂 Мои записи")],
            [KeyboardButton(text="ℹ️ О нас"), KeyboardButton(text="🆔 Мой ID")],
        ],
        resize_keyboard=True,
    )


def cancel_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="❌ Отмена")]],
        resize_keyboard=True,
    )


def phone_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📱 Отправить телефон", request_contact=True)],
            [KeyboardButton(text="❌ Отмена")],
        ],
        resize_keyboard=True,
    )


def appointment_admin_keyboard(appt: dict) -> InlineKeyboardMarkup | None:
    appt_id = appt["id"]
    status = appt["status"]
    if status == "active":
        return InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(
                    text="✅ Подтвердить",
                    callback_data=AdminCB(action="confirm", appt_id=appt_id).pack(),
                ),
                InlineKeyboardButton(
                    text="❌ Отменить",
                    callback_data=AdminCB(action="cancel", appt_id=appt_id).pack(),
                ),
            ]]
        )
    if status == "confirmed":
        return InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(
                    text="🏁 Завершить",
                    callback_data=AdminCB(action="done", appt_id=appt_id).pack(),
                ),
                InlineKeyboardButton(
                    text="❌ Отменить",
                    callback_data=AdminCB(action="cancel", appt_id=appt_id).pack(),
                ),
            ]]
        )
    return None


def client_cancel_keyboard(appt_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(
                text="❌ Отменить запись",
                callback_data=CancelCB(appt_id=appt_id).pack(),
            )
        ]]
    )
