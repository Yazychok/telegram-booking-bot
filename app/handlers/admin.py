from __future__ import annotations

import html
import logging
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from app import db
from app.callbacks import AdminCB, AdminSvcCB, SchedCB
from app.config import Settings
from app.export import build_appointments_xlsx
from app.formatting import STATUS_LABELS, appointment_text
from app.keyboards import appointment_admin_keyboard
from app.slots import human_date
from app.validators import clean_name

logger = logging.getLogger(__name__)
router = Router(name="admin")

WEEKDAYS_FULL = (
    "Понедельник",
    "Вторник",
    "Среда",
    "Четверг",
    "Пятница",
    "Суббота",
    "Воскресенье",
)
WEEKDAYS_SHORT = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
ACTION_TO_STATUS = {"confirm": "confirmed", "done": "done", "cancel": "cancelled"}
DURATION_RANGE = (15, 480)
PRICE_RANGE = (0, 1_000_000)

ADMIN_MENU_TEXT = "🛠 <b>Админ-панель</b>\nВыберите раздел:"


class AdminForm(StatesGroup):
    service_name = State()
    service_duration = State()
    service_price = State()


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
            [
                InlineKeyboardButton(text="💼 Услуги", callback_data=AdminCB(action="services").pack()),
                InlineKeyboardButton(text="🗓 График работы", callback_data=AdminCB(action="schedule").pack()),
            ],
            [InlineKeyboardButton(text="📊 Экспорт в Excel", callback_data=AdminCB(action="export").pack())],
        ]
    )


def _inline_cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data=AdminCB(action="cancel_form").pack())]
        ]
    )


async def _edit(callback: CallbackQuery, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    try:
        await callback.message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise


# --------------------------------------------------------------------------- #
# Услуги: представление
# --------------------------------------------------------------------------- #


def _services_admin_text(services: list[dict]) -> str:
    if not services:
        return "💼 <b>Услуги</b>\n\nПока нет ни одной услуги. Добавьте первую!"
    lines = [
        "💼 <b>Услуги</b>",
        "",
        "Нажмите на услугу, чтобы скрыть её от клиентов или снова показать. 🗑 — удалить.",
    ]
    for service in services:
        mark = "🟢" if service["active"] else "⚪"
        lines.append(
            f"{mark} {html.escape(service['name'])} — {service['duration_min']} мин, {service['price']} ₽"
        )
    return "\n".join(lines)


def _services_admin_keyboard(services: list[dict]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for service in services:
        mark = "🟢" if service["active"] else "⚪"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{mark} {service['name']}",
                    callback_data=AdminSvcCB(action="toggle", service_id=service["id"]).pack(),
                ),
                InlineKeyboardButton(
                    text="🗑",
                    callback_data=AdminSvcCB(action="delete", service_id=service["id"]).pack(),
                ),
            ]
        )
    rows.append(
        [InlineKeyboardButton(text="➕ Добавить услугу", callback_data=AdminSvcCB(action="add").pack())]
    )
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data=AdminCB(action="menu").pack())])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --------------------------------------------------------------------------- #
# График работы: представление
# --------------------------------------------------------------------------- #


def _schedule_text(days: list[dict]) -> str:
    lines = [
        "🗓 <b>График работы</b>",
        "",
        "Нажмите на день, чтобы изменить часы или сделать выходной. "
        "Изменения сразу применяются к свободным слотам клиентов.",
        "",
    ]
    for day in days:
        short = WEEKDAYS_SHORT[day["weekday"]]
        if day["enabled"]:
            lines.append(f"• {short}: {day['start_hour']:02d}:00–{day['end_hour']:02d}:00")
        else:
            lines.append(f"• {short}: выходной")
    return "\n".join(lines)


def _schedule_keyboard(days: list[dict]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for day in days:
        short = WEEKDAYS_SHORT[day["weekday"]]
        label = (
            f"{short} {day['start_hour']}–{day['end_hour']}" if day["enabled"] else f"{short} вых."
        )
        row.append(
            InlineKeyboardButton(
                text=label,
                callback_data=SchedCB(action="day", weekday=day["weekday"]).pack(),
            )
        )
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data=AdminCB(action="menu").pack())])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _schedule_day_text(day: dict) -> str:
    name = WEEKDAYS_FULL[day["weekday"]]
    if day["enabled"]:
        return f"🗓 <b>{name}</b>\n\nРабочий день: {day['start_hour']:02d}:00–{day['end_hour']:02d}:00"
    return f"🗓 <b>{name}</b>\n\nВыходной"


def _schedule_day_keyboard(day: dict) -> InlineKeyboardMarkup:
    weekday = day["weekday"]
    toggle_text = "Сделать выходным" if day["enabled"] else "Сделать рабочим"
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text=toggle_text, callback_data=SchedCB(action="toggle", weekday=weekday).pack())]
    ]
    if day["enabled"]:
        rows.append(
            [
                InlineKeyboardButton(
                    text="Начало −",
                    callback_data=SchedCB(action="start", weekday=weekday, value=-1).pack(),
                ),
                InlineKeyboardButton(
                    text=f"{day['start_hour']:02d}:00",
                    callback_data=SchedCB(action="noop", weekday=weekday).pack(),
                ),
                InlineKeyboardButton(
                    text="Начало +",
                    callback_data=SchedCB(action="start", weekday=weekday, value=1).pack(),
                ),
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text="Конец −",
                    callback_data=SchedCB(action="end", weekday=weekday, value=-1).pack(),
                ),
                InlineKeyboardButton(
                    text=f"{day['end_hour']:02d}:00",
                    callback_data=SchedCB(action="noop", weekday=weekday).pack(),
                ),
                InlineKeyboardButton(
                    text="Конец +",
                    callback_data=SchedCB(action="end", weekday=weekday, value=1).pack(),
                ),
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ К графику",
                callback_data=SchedCB(action="list", weekday=weekday).pack(),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _send_appointments(message: Message, title: str, appts: list[dict]) -> None:
    if not appts:
        await message.answer(f"{title}\n\nЗаписей нет.")
        return
    await message.answer(title)
    for appt in appts:
        await message.answer(appointment_text(appt), reply_markup=appointment_admin_keyboard(appt))


# --------------------------------------------------------------------------- #
# Команда /admin и отмена ввода
# --------------------------------------------------------------------------- #


@router.message(Command("admin"))
async def cmd_admin(message: Message, settings: Settings, state: FSMContext):
    if not _is_admin(message.from_user.id, settings):
        await message.answer(
            "⛔ Команда только для администратора.\n"
            f"Ваш Telegram ID: <code>{message.from_user.id}</code>\n"
            "Добавьте его в ADMIN_IDS в файле .env и перезапустите бота."
        )
        return
    await state.clear()
    await message.answer(ADMIN_MENU_TEXT, reply_markup=_admin_menu_keyboard())


@router.message(StateFilter(AdminForm), Command("cancel"))
@router.message(StateFilter(AdminForm), F.text == "❌ Отмена")
async def admin_form_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Действие отменено.")
    await message.answer(ADMIN_MENU_TEXT, reply_markup=_admin_menu_keyboard())


# --------------------------------------------------------------------------- #
# Главное меню админки и действия с записями
# --------------------------------------------------------------------------- #


@router.callback_query(AdminCB.filter())
async def on_admin_callback(
    callback: CallbackQuery,
    callback_data: AdminCB,
    settings: Settings,
    db_path: str,
    bot: Bot,
    state: FSMContext,
):
    if not _is_admin(callback.from_user.id, settings):
        await callback.answer("Нет доступа", show_alert=True)
        return

    action = callback_data.action
    today = _today(settings)

    if action in ("menu", "cancel_form"):
        await state.clear()
        await _edit(callback, ADMIN_MENU_TEXT, _admin_menu_keyboard())
        await callback.answer("Отменено" if action == "cancel_form" else None)
        return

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

    if action == "services":
        await state.clear()
        services = await db.list_all_services(db_path)
        await _edit(callback, _services_admin_text(services), _services_admin_keyboard(services))
        await callback.answer()
        return

    if action == "schedule":
        await state.clear()
        days = await db.get_schedule(db_path)
        await _edit(callback, _schedule_text(days), _schedule_keyboard(days))
        await callback.answer()
        return

    if action == "export":
        await state.clear()
        appts = await db.list_appointments_for_export(db_path)
        if not appts:
            await callback.answer("Записей пока нет — экспортировать нечего.", show_alert=True)
            return
        try:
            data = build_appointments_xlsx(appts)
        except Exception:
            logger.exception("Не удалось сформировать Excel-файл")
            await callback.answer("Не удалось сформировать файл", show_alert=True)
            return
        now = datetime.now(ZoneInfo(settings.timezone))
        filename = f"zapisi_{now:%Y%m%d_%H%M}.xlsx"
        await callback.message.answer_document(
            BufferedInputFile(data, filename=filename),
            caption=f"📊 Экспорт записей: {len(appts)} шт. ({now:%d.%m.%Y %H:%M})",
        )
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


# --------------------------------------------------------------------------- #
# Управление услугами
# --------------------------------------------------------------------------- #


@router.callback_query(AdminSvcCB.filter())
async def on_admin_service_callback(
    callback: CallbackQuery,
    callback_data: AdminSvcCB,
    settings: Settings,
    db_path: str,
    state: FSMContext,
):
    if not _is_admin(callback.from_user.id, settings):
        await callback.answer("Нет доступа", show_alert=True)
        return

    action = callback_data.action

    if action == "add":
        await state.clear()
        await state.set_state(AdminForm.service_name)
        await callback.message.answer(
            "Введите название новой услуги (например, «Стрижка»):",
            reply_markup=_inline_cancel_keyboard(),
        )
        await callback.answer()
        return

    await state.clear()
    services = await db.list_all_services(db_path)
    service = next((s for s in services if s["id"] == callback_data.service_id), None)
    if service is None:
        await callback.answer("Услуга не найдена", show_alert=True)
        await _edit(callback, _services_admin_text(services), _services_admin_keyboard(services))
        return

    if action == "toggle":
        new_active = not bool(service["active"])
        await db.set_service_active(db_path, service["id"], new_active)
        services = await db.list_all_services(db_path)
        await _edit(callback, _services_admin_text(services), _services_admin_keyboard(services))
        await callback.answer("Услуга показана клиентам" if new_active else "Услуга скрыта от клиентов")
        return

    if action == "delete":
        deleted = await db.delete_service(db_path, service["id"])
        if not deleted:
            await callback.answer(
                "Нельзя удалить: по услуге уже есть записи. Её можно только скрыть.",
                show_alert=True,
            )
            return
        services = await db.list_all_services(db_path)
        await _edit(callback, _services_admin_text(services), _services_admin_keyboard(services))
        await callback.answer("Услуга удалена")
        return

    await callback.answer()


# --------------------------------------------------------------------------- #
# Управление графиком работы
# --------------------------------------------------------------------------- #


@router.callback_query(SchedCB.filter())
async def on_schedule_callback(
    callback: CallbackQuery,
    callback_data: SchedCB,
    settings: Settings,
    db_path: str,
):
    if not _is_admin(callback.from_user.id, settings):
        await callback.answer("Нет доступа", show_alert=True)
        return

    action = callback_data.action
    weekday = callback_data.weekday

    if action == "list":
        days = await db.get_schedule(db_path)
        await _edit(callback, _schedule_text(days), _schedule_keyboard(days))
        await callback.answer()
        return

    if action == "noop":
        await callback.answer()
        return

    day = await db.get_day_schedule(db_path, weekday)
    if day is None:
        await callback.answer("День не найден", show_alert=True)
        return

    if action == "day":
        await _edit(callback, _schedule_day_text(day), _schedule_day_keyboard(day))
        await callback.answer()
        return

    if action == "toggle":
        day = await db.update_schedule(db_path, weekday, enabled=not bool(day["enabled"]))
        await _edit(callback, _schedule_day_text(day), _schedule_day_keyboard(day))
        await callback.answer("Выходной" if not day["enabled"] else "Рабочий день")
        return

    if action in ("start", "end"):
        new_start = day["start_hour"]
        new_end = day["end_hour"]
        if action == "start":
            new_start += callback_data.value
        else:
            new_end += callback_data.value
        if not (0 <= new_start < new_end <= 24):
            await callback.answer(
                "Нельзя: начало должно быть раньше окончания, часы в пределах 0–24.",
                show_alert=True,
            )
            return
        day = await db.update_schedule(db_path, weekday, start_hour=new_start, end_hour=new_end)
        await _edit(callback, _schedule_day_text(day), _schedule_day_keyboard(day))
        await callback.answer()
        return

    await callback.answer()


# --------------------------------------------------------------------------- #
# Добавление услуги (FSM)
# --------------------------------------------------------------------------- #


@router.message(AdminForm.service_name, F.text)
async def service_name_entered(message: Message, state: FSMContext):
    name = clean_name(message.text)
    if not name:
        await message.answer(
            "Название должно быть от 2 до 50 символов. Попробуйте ещё раз:",
            reply_markup=_inline_cancel_keyboard(),
        )
        return
    await state.update_data(service_name=name)
    await state.set_state(AdminForm.service_duration)
    lo, hi = DURATION_RANGE
    await message.answer(
        f"Введите длительность услуги «{html.escape(name)}» в минутах (от {lo} до {hi}, например 60):",
        reply_markup=_inline_cancel_keyboard(),
    )


@router.message(AdminForm.service_duration, F.text)
async def service_duration_entered(message: Message, state: FSMContext):
    lo, hi = DURATION_RANGE
    match = re.search(r"\d+", message.text or "")
    value = int(match.group()) if match else None
    if value is None or not (lo <= value <= hi):
        await message.answer(
            f"Нужно целое число минут от {lo} до {hi}. Попробуйте ещё раз:",
            reply_markup=_inline_cancel_keyboard(),
        )
        return
    await state.update_data(service_duration=value)
    await state.set_state(AdminForm.service_price)
    await message.answer(
        "Введите цену услуги в рублях (например, 1500):",
        reply_markup=_inline_cancel_keyboard(),
    )


@router.message(AdminForm.service_price, F.text)
async def service_price_entered(message: Message, state: FSMContext, db_path: str):
    lo, hi = PRICE_RANGE
    match = re.search(r"\d[\d\s]*", message.text or "")
    value = int(re.sub(r"\s+", "", match.group())) if match else None
    if value is None or not (lo <= value <= hi):
        await message.answer(
            f"Нужно целое число рублей от {lo} до {hi}. Попробуйте ещё раз:",
            reply_markup=_inline_cancel_keyboard(),
        )
        return
    data = await state.get_data()
    name = data.get("service_name")
    duration = data.get("service_duration")
    if not name or not duration:
        await state.clear()
        await message.answer("Что-то пошло не так. Начните заново.")
        await message.answer(ADMIN_MENU_TEXT, reply_markup=_admin_menu_keyboard())
        return
    await db.add_service(db_path, name, int(duration), value)
    await state.clear()
    await message.answer(
        f"✅ Услуга «{html.escape(name)}» добавлена: {duration} мин, {value} ₽."
    )
    services = await db.list_all_services(db_path)
    await message.answer(_services_admin_text(services), reply_markup=_services_admin_keyboard(services))


@router.message(AdminForm.service_name)
@router.message(AdminForm.service_duration)
@router.message(AdminForm.service_price)
async def admin_form_invalid(message: Message):
    await message.answer(
        "Пожалуйста, отправьте ответ текстом или нажмите «❌ Отмена».",
        reply_markup=_inline_cancel_keyboard(),
    )
