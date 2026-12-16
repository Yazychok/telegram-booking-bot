from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, time, timedelta

WEEKDAYS_SHORT = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")


def human_date(day: date, today: date | None = None) -> str:
    """'16.12 (ср)', а для сегодня/завтра — с подписью."""
    label = f"{day:%d.%m}"
    weekday = WEEKDAYS_SHORT[day.weekday()]
    if today is not None:
        if day == today:
            return f"Сегодня, {label} ({weekday})"
        if day == today + timedelta(days=1):
            return f"Завтра, {label} ({weekday})"
    return f"{label} ({weekday})"


def parse_hhmm_slot(value: str) -> int:
    """'10:30' -> минуты от начала суток."""
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def generate_slots(
    day: date,
    now: datetime,
    *,
    work_start: int,
    work_end: int,
    step_min: int,
    duration_min: int,
    busy: Iterable[tuple[str | int, int]] = (),
    min_lead_min: int = 0,
) -> list[str]:
    """Свободные стартовые слоты 'HH:MM' на указанный день.

    busy — занятые интервалы: (время начала 'HH:MM' или минуты от начала суток,
    длительность в минутах). Слот [s, s + duration_min) не должен пересекаться
    с занятыми интервалами и не может начинаться в прошлом.
    """
    if step_min <= 0:
        raise ValueError("step_min must be positive")
    if duration_min <= 0:
        raise ValueError("duration_min must be positive")
    if day < now.date():
        return []

    busy_minutes: list[tuple[int, int]] = []
    for start, length in busy:
        start_min = parse_hhmm_slot(start) if isinstance(start, str) else int(start)
        busy_minutes.append((start_min, int(length)))

    first = work_start * 60
    last = work_end * 60 - duration_min
    cutoff = now + timedelta(minutes=min_lead_min)

    result: list[str] = []
    start = first
    while start <= last:
        if day == now.date():
            slot_dt = datetime.combine(day, time(start // 60, start % 60), tzinfo=now.tzinfo)
            if slot_dt <= cutoff:
                start += step_min
                continue
        if not any(
            start < b_start + b_len and b_start < start + duration_min
            for b_start, b_len in busy_minutes
        ):
            result.append(f"{start // 60:02d}:{start % 60:02d}")
        start += step_min
    return result
