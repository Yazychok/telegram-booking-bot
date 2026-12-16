from __future__ import annotations

import io
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.slots import WEEKDAYS_SHORT

HEADERS = (
    "№",
    "Дата",
    "День",
    "Время",
    "Услуга",
    "Длительность, мин",
    "Цена, ₽",
    "Клиент",
    "Телефон",
    "Telegram",
    "Статус",
    "Создана (UTC)",
)
WIDTHS = (6, 12, 6, 8, 26, 18, 12, 22, 18, 22, 16, 20)
STATUS_PLAIN = {
    "active": "Новая",
    "confirmed": "Подтверждена",
    "cancelled": "Отменена",
    "done": "Завершена",
}


def build_appointments_xlsx(appts: list[dict]) -> bytes:
    """Формирует .xlsx со списком записей и возвращает содержимое файла."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Записи"

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="4F81BD")
    for col, title in enumerate(HEADERS, start=1):
        cell = ws.cell(row=1, column=col, value=title)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for col, width in enumerate(WIDTHS, start=1):
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.freeze_panes = "A2"

    for row_idx, appt in enumerate(appts, start=2):
        day = date.fromisoformat(appt["date"])
        values = (
            appt["id"],
            day.strftime("%d.%m.%Y"),
            WEEKDAYS_SHORT[day.weekday()],
            appt["time"],
            appt["service_name"],
            appt["duration_min"],
            appt["price"],
            appt["client_name"],
            appt["phone"],
            "@" + appt["username"] if appt.get("username") else str(appt["user_id"]),
            STATUS_PLAIN.get(appt["status"], appt["status"]),
            (appt.get("created_at") or "")[:16].replace("T", " "),
        )
        for col, value in enumerate(values, start=1):
            ws.cell(row=row_idx, column=col, value=value)

    ws.auto_filter.ref = f"A1:{get_column_letter(len(HEADERS))}{max(len(appts) + 1, 1)}"

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
