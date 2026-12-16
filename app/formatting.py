from __future__ import annotations

import html
from datetime import date

from app.slots import human_date

STATUS_LABELS = {
    "active": "🟡 Новая",
    "confirmed": "🟢 Подтверждена",
    "cancelled": "❌ Отменена",
    "done": "🏁 Завершена",
}


def appointment_text(a: dict, show_status: bool = True) -> str:
    day = date.fromisoformat(a["date"])
    lines = [
        f"<b>№{a['id']} · {html.escape(a['service_name'])}</b>",
        f"📅 {human_date(day)} в {a['time']}",
        f"⏱ {a['duration_min']} мин · 💰 {a['price']} ₽",
        f"👤 {html.escape(a['client_name'])}",
        f"📞 {html.escape(a['phone'])}",
    ]
    if a.get("username"):
        lines.append(f"✈️ @{html.escape(a['username'])}")
    else:
        lines.append(f"🆔 <code>{a['user_id']}</code>")
    if show_status and a.get("status"):
        lines.append(f"Статус: {STATUS_LABELS.get(a['status'], a['status'])}")
    return "\n".join(lines)
