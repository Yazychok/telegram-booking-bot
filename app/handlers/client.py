from __future__ import annotations

import html
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from app import db
from app.callbacks import CancelCB, DateCB, NavCB, ServiceCB, TimeCB
from app.config import Settings
from app.formatting import appointment_text
from app.keyboards import (
    appointment_admin_keyboard,
    cancel_keyboard,
    client_cancel_keyboard,
    main_menu_keyboard,
    phone_keyboard,
)
from app.notify import notify_admins
from app.slots import generate_slots, human_date
from app.validators import clean_name, normalize_phone

router = Router(name="client")


class BookingForm(StatesGroup):
    name = State()
    phone = State()


def _now(settings: Settings) -> datetime:
    return datetime.now(ZoneInfo(settings.timezone))


async def _free_slots(settings: Settings, db_path: str, service: dict, day: date) -> list[str]:
    day_schedule = await db.get_day_schedule(db_path, day.weekday())
    if day_schedule is None or not day_schedule["enabled"]:
        return []
    busy_rows = await db.get_busy(db_path, day.isoformat())
    busy = [(row["time"], row["duration_min"]) for row in busy_rows]
    return generate_slots(
        day,
        _now(settings),
        work_start=day_schedule["start_hour"],
        work_end=day_schedule["end_hour"],
        step_min=settings.slot_step_min,
        duration_min=service["duration_min"],
        busy=busy,
    )


async def _available_days(settings: Settings, db_path: str, service: dict) -> list[date]:
    today = _now(settings).date()
    days: list[date] = []
    for offset in range(settings.days_ahead):
        day = today + timedelta(days=offset)
        if await _free_slots(settings, db_path, service, day):
            days.append(day)
    return days


def _services_keyboard(services: list[dict]) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=f"{s['name']} · {s['price']} ₽ · {s['duration_min']} мин",
                callback_data=ServiceCB(id=s["id"]).pack(),
            )
        ]
        for s in services
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _dates_keyboard(days: list[date], today: date, service_id: int) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for day in days:
        row.append(
            InlineKeyboardButton(
                text=human_date(day, today),
                callback_data=DateCB(service_id=service_id, day=day.isoformat()).pack(),
            )
        )
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append(
        [InlineKeyboardButton(text="⬅️ К услугам", callback_data=NavCB(target="services").pack())]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _times_keyboard(slots: list[str], service_id: int, day_iso: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for slot in slots:
        row.append(
            InlineKeyboardButton(
                text=slot,
                callback_data=TimeCB(service_id=service_id, day=day_iso, time=slot).pack(),
            )
        )
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ К выбору дня",
                callback_data=NavCB(target="dates", arg=service_id).pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _edit_or_ignore(message: Message, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    try:
        await message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise


async def _show_services(target: Message, db_path: str, *, edit: bool) -> None:
    services = await db.list_services(db_path)
    if not services:
        text = "Пока нет доступных услуг. Загляните позже."
        if edit:
            await _edit_or_ignore(target, text)
        else:
            await target.answer(text)
        return
    text = "💼 <b>Выберите услугу:</b>"
    markup = _services_keyboard(services)
    if edit:
        await _edit_or_ignore(target, text, markup)
    else:
        await target.answer(text, reply_markup=markup)


async def _show_dates(target: Message, settings: Settings, db_path: str, service_id: int) -> None:
    service = await db.get_service(db_path, service_id)
    if not service:
        await _edit_or_ignore(target, "Услуга больше недоступна.")
        return
    days = await _available_days(settings, db_path, service)
    if not days:
        await _edit_or_ignore(
            target,
            f"<b>{html.escape(service['name'])}</b>\n\nСвободных дней пока нет. Попробуйте позже.",
        )
        return
    today = _now(settings).date()
    text = (
        f"<b>{html.escape(service['name'])}</b> — {service['price']} ₽, {service['duration_min']} мин.\n\n"
        "📅 Выберите день:"
    )
    await _edit_or_ignore(target, text, _dates_keyboard(days, today, service["id"]))


# --------------------------------------------------------------------------- #
# Команды и главное меню
# --------------------------------------------------------------------------- #


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, settings: Settings):
    await state.clear()
    name = html.escape(message.from_user.first_name or "друг")
    await message.answer(
        f"👋 Здравствуйте, <b>{name}</b>!\n"
        "Я помогу записаться на услугу за пару кликов.\n\n"
        "Выберите действие в меню ниже.",
        reply_markup=main_menu_keyboard(),
    )


@router.message(Command("help"))
async def cmd_help(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Как пользоваться ботом:\n"
        "• «📅 Записаться» — выбрать услугу, день и время;\n"
        "• «🗂 Мои записи» — посмотреть и отменить свои записи;\n"
        "• «ℹ️ О нас» — контакты и информация;\n"
        "• /cancel — отменить текущее действие;\n"
        "• /id — узнать свой Telegram ID.\n\n"
        "Администратору доступна команда /admin.",
        reply_markup=main_menu_keyboard(),
    )


@router.message(Command("id"))
async def cmd_id(message: Message):
    await message.answer(
        f"Ваш Telegram ID: <code>{message.from_user.id}</code>\n\n"
        "Администратору: добавьте этот ID в ADMIN_IDS в файле .env и перезапустите бота."
    )


@router.message(StateFilter(None), F.text == "📅 Записаться")
async def menu_book(message: Message, state: FSMContext, db_path: str):
    await state.clear()
    await _show_services(message, db_path, edit=False)


@router.message(StateFilter(None), F.text == "🗂 Мои записи")
async def menu_my_appointments(message: Message, settings: Settings, db_path: str):
    today_iso = _now(settings).date().isoformat()
    appts = await db.get_user_appointments(db_path, message.from_user.id, today_iso)
    if not appts:
        await message.answer("У вас пока нет активных записей.")
        return
    await message.answer("🗂 <b>Ваши записи:</b>")
    for appt in appts:
        await message.answer(appointment_text(appt), reply_markup=client_cancel_keyboard(appt["id"]))


@router.message(StateFilter(None), F.text == "ℹ️ О нас")
async def menu_about(message: Message, settings: Settings):
    await message.answer(settings.about_text)


@router.message(StateFilter(None), F.text == "🆔 Мой ID")
async def menu_my_id(message: Message):
    await cmd_id(message)


@router.message(Command("cancel"))
@router.message(F.text == "❌ Отмена")
async def cancel_action(message: Message, state: FSMContext):
    if await state.get_state() is None:
        await message.answer("Сейчас нечего отменять. Выберите пункт меню.", reply_markup=main_menu_keyboard())
        return
    await state.clear()
    await message.answer("Действие отменено. Выберите пункт меню.", reply_markup=main_menu_keyboard())


# --------------------------------------------------------------------------- #
# Запись: услуга -> день -> время
# --------------------------------------------------------------------------- #


@router.callback_query(ServiceCB.filter())
async def on_service(callback: CallbackQuery, callback_data: ServiceCB, settings: Settings, db_path: str):
    service = await db.get_service(db_path, callback_data.id)
    if not service:
        await callback.answer("Услуга больше недоступна", show_alert=True)
        return
    days = await _available_days(settings, db_path, service)
    if not days:
        await callback.answer("Свободных дней пока нет. Попробуйте позже.", show_alert=True)
        return
    today = _now(settings).date()
    text = (
        f"<b>{html.escape(service['name'])}</b> — {service['price']} ₽, {service['duration_min']} мин.\n\n"
        "📅 Выберите день:"
    )
    await _edit_or_ignore(callback.message, text, _dates_keyboard(days, today, service["id"]))
    await callback.answer()


@router.callback_query(DateCB.filter())
async def on_date(callback: CallbackQuery, callback_data: DateCB, settings: Settings, db_path: str):
    service = await db.get_service(db_path, callback_data.service_id)
    if not service:
        await callback.answer("Услуга недоступна", show_alert=True)
        return
    day = date.fromisoformat(callback_data.day)
    slots = await _free_slots(settings, db_path, service, day)
    if not slots:
        await callback.answer("На этот день свободного времени не осталось. Выберите другой.", show_alert=True)
        return
    today = _now(settings).date()
    text = f"<b>{html.escape(service['name'])}</b>\n📅 {human_date(day, today)}\n\n🕐 Выберите время:"
    await _edit_or_ignore(callback.message, text, _times_keyboard(slots, service["id"], callback_data.day))
    await callback.answer()


@router.callback_query(NavCB.filter())
async def on_nav(callback: CallbackQuery, callback_data: NavCB, settings: Settings, db_path: str):
    if callback_data.target == "services":
        await _show_services(callback.message, db_path, edit=True)
    elif callback_data.target == "dates":
        await _show_dates(callback.message, settings, db_path, callback_data.arg)
    await callback.answer()


@router.callback_query(TimeCB.filter())
async def on_time(
    callback: CallbackQuery,
    callback_data: TimeCB,
    state: FSMContext,
    settings: Settings,
    db_path: str,
):
    service = await db.get_service(db_path, callback_data.service_id)
    if not service:
        await callback.answer("Услуга недоступна", show_alert=True)
        return
    day = date.fromisoformat(callback_data.day)
    slots = await _free_slots(settings, db_path, service, day)
    if callback_data.time not in slots:
        await callback.answer("Это время уже занято. Выберите другое.", show_alert=True)
        return
    await state.set_state(BookingForm.name)
    await state.update_data(service_id=service["id"], day=callback_data.day, time=callback_data.time)
    today = _now(settings).date()
    summary = (
        f"<b>{html.escape(service['name'])}</b>\n"
        f"📅 {human_date(day, today)} в {callback_data.time}\n"
        f"💰 {service['price']} ₽ · ⏱ {service['duration_min']} мин"
    )
    await _edit_or_ignore(callback.message, summary + "\n\n✍️ Напишите ваше имя в ответном сообщении.")
    await callback.message.answer("Как вас зовут? Напишите имя (например, Анна).", reply_markup=cancel_keyboard())
    await callback.answer()


# --------------------------------------------------------------------------- #
# Запись: имя и телефон (FSM)
# --------------------------------------------------------------------------- #


@router.message(BookingForm.name, F.text)
async def on_name(message: Message, state: FSMContext):
    name = clean_name(message.text)
    if not name:
        await message.answer("Пожалуйста, напишите имя от 2 до 50 символов или нажмите «❌ Отмена».")
        return
    await state.update_data(client_name=name)
    await state.set_state(BookingForm.phone)
    await message.answer(
        "Отправьте номер телефона кнопкой ниже или напишите его вручную, например: +7 900 123-45-67.",
        reply_markup=phone_keyboard(),
    )


@router.message(BookingForm.phone, F.contact | F.text)
async def on_phone(message: Message, state: FSMContext, settings: Settings, db_path: str, bot: Bot):
    raw_phone: str | None = None
    if message.contact is not None:
        if message.contact.user_id not in (None, message.from_user.id):
            await message.answer("Пожалуйста, отправьте свой собственный контакт.")
            return
        raw_phone = message.contact.phone_number
    elif message.text:
        raw_phone = message.text

    phone = normalize_phone(raw_phone)
    if not phone:
        await message.answer(
            "Не похоже на номер телефона. Напишите в формате +7 900 123-45-67 "
            "или нажмите кнопку «📱 Отправить телефон»."
        )
        return

    data = await state.get_data()
    service = await db.get_service(db_path, data.get("service_id", 0))
    chosen_time = data.get("time")
    client_name = data.get("client_name")
    day_value = data.get("day")
    if not service or not chosen_time or not client_name or not day_value:
        await state.clear()
        await message.answer("Что-то пошло не так, начните заново.", reply_markup=main_menu_keyboard())
        return

    day = date.fromisoformat(day_value)
    slots = await _free_slots(settings, db_path, service, day)
    if chosen_time not in slots:
        await state.clear()
        await message.answer(
            "Увы, выбранное время только что заняли 😔 Выберите другое в меню «📅 Записаться».",
            reply_markup=main_menu_keyboard(),
        )
        return

    appt_id = await db.create_appointment(
        db_path,
        user_id=message.from_user.id,
        username=message.from_user.username,
        client_name=client_name,
        phone=phone,
        service_id=service["id"],
        day_iso=day_value,
        time_str=chosen_time,
    )
    await state.clear()
    appt = await db.get_appointment(db_path, appt_id)
    await message.answer(
        f"✅ <b>Вы записаны!</b>\n\n{appointment_text(appt)}",
        reply_markup=client_cancel_keyboard(appt_id),
    )
    await message.answer("Что-нибудь ещё? Выберите пункт меню.", reply_markup=main_menu_keyboard())
    await notify_admins(
        bot,
        settings,
        f"🆕 <b>Новая запись №{appt_id}</b>\n\n{appointment_text(appt)}",
        reply_markup=appointment_admin_keyboard(appt),
    )


@router.message(BookingForm.name)
async def on_name_invalid(message: Message):
    await message.answer("Напишите имя текстом (от 2 до 50 символов) или нажмите «❌ Отмена».")


@router.message(BookingForm.phone)
async def on_phone_invalid(message: Message):
    await message.answer(
        "Отправьте номер телефона кнопкой «📱 Отправить телефон» или напишите его текстом, "
        "либо нажмите «❌ Отмена»."
    )


# --------------------------------------------------------------------------- #
# Отмена записи клиентом
# --------------------------------------------------------------------------- #


@router.callback_query(CancelCB.filter())
async def on_client_cancel(callback: CallbackQuery, callback_data: CancelCB, settings: Settings, db_path: str, bot: Bot):
    appt = await db.get_appointment(db_path, callback_data.appt_id)
    if not appt:
        await callback.answer("Запись не найдена", show_alert=True)
        return
    if appt["user_id"] != callback.from_user.id and callback.from_user.id not in settings.admin_ids:
        await callback.answer("Это не ваша запись", show_alert=True)
        return
    changed = await db.set_status(db_path, appt["id"], "cancelled")
    if not changed:
        await callback.answer("Запись уже неактивна", show_alert=True)
        return
    await _edit_or_ignore(
        callback.message,
        appointment_text(appt, show_status=False) + "\n\n❌ <b>Запись отменена</b>",
    )
    await callback.answer("Запись отменена")
    await notify_admins(
        bot,
        settings,
        f"❌ <b>Клиент отменил запись №{appt['id']}</b>\n\n{appointment_text(appt)}",
    )


@router.message(StateFilter(None))
async def fallback(message: Message):
    await message.answer(
        "Не понял сообщение 🤔 Выберите пункт меню ниже или напишите /help.",
        reply_markup=main_menu_keyboard(),
    )
