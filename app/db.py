from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import aiosqlite

# Демо-услуги: добавляются только при первом запуске (когда таблица services пуста).
# Дальше услуги управляются из админ-панели бота (кнопка «💼 Услуги»).
DEFAULT_SERVICES: tuple[tuple[str, int, int], ...] = (
    ("Стрижка", 60, 1500),
    ("Окрашивание", 120, 4500),
    ("Маникюр", 90, 2000),
)

ACTIVE_STATUSES: tuple[str, ...] = ("active", "confirmed")

SCHEMA = """
CREATE TABLE IF NOT EXISTS services (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    duration_min INTEGER NOT NULL CHECK (duration_min > 0),
    price INTEGER NOT NULL DEFAULT 0 CHECK (price >= 0),
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    username TEXT,
    client_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    service_id INTEGER NOT NULL REFERENCES services(id),
    date TEXT NOT NULL,
    time TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    reminded_at TEXT
);

CREATE TABLE IF NOT EXISTS schedule (
    weekday INTEGER PRIMARY KEY CHECK (weekday BETWEEN 0 AND 6),
    enabled INTEGER NOT NULL DEFAULT 1,
    start_hour INTEGER NOT NULL,
    end_hour INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_appointments_date_status ON appointments(date, status);
CREATE INDEX IF NOT EXISTS idx_appointments_user ON appointments(user_id, date);
"""

_APPT_SELECT = """
SELECT a.id, a.user_id, a.username, a.client_name, a.phone, a.service_id,
       a.date, a.time, a.status, a.created_at,
       s.name AS service_name, s.duration_min AS duration_min, s.price AS price
FROM appointments a
JOIN services s ON s.id = a.service_id
"""


async def init_db(db_path: str, work_start: int = 10, work_end: int = 19) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(db_path) as db:
        await db.executescript(SCHEMA)

        # Миграция для баз, созданных до появления напоминаний
        cur = await db.execute("PRAGMA table_info(appointments)")
        columns = {row[1] for row in await cur.fetchall()}
        if "reminded_at" not in columns:
            await db.execute("ALTER TABLE appointments ADD COLUMN reminded_at TEXT")

        cur = await db.execute("SELECT COUNT(*) FROM services")
        (services_count,) = await cur.fetchone()
        if services_count == 0:
            await db.executemany(
                "INSERT INTO services (name, duration_min, price) VALUES (?, ?, ?)",
                DEFAULT_SERVICES,
            )

        # График по умолчанию: все дни рабочие, часы из WORK_START/WORK_END
        cur = await db.execute("SELECT COUNT(*) FROM schedule")
        (schedule_count,) = await cur.fetchone()
        if schedule_count == 0:
            await db.executemany(
                "INSERT INTO schedule (weekday, enabled, start_hour, end_hour) VALUES (?, 1, ?, ?)",
                [(weekday, work_start, work_end) for weekday in range(7)],
            )
        await db.commit()


async def _fetchall(db_path: str, sql: str, params: tuple = ()) -> list[dict]:
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(sql, params)
        rows = await cur.fetchall()
        return [dict(row) for row in rows]


async def _fetchone(db_path: str, sql: str, params: tuple = ()) -> dict | None:
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(sql, params)
        row = await cur.fetchone()
        return dict(row) if row is not None else None


# --------------------------------------------------------------------------- #
# Услуги
# --------------------------------------------------------------------------- #


async def list_services(db_path: str) -> list[dict]:
    """Активные услуги для клиентов."""
    return await _fetchall(
        db_path,
        "SELECT id, name, duration_min, price FROM services WHERE active = 1 ORDER BY id",
    )


async def list_all_services(db_path: str) -> list[dict]:
    """Все услуги, включая скрытые, для админ-панели."""
    return await _fetchall(
        db_path,
        "SELECT id, name, duration_min, price, active FROM services ORDER BY id",
    )


async def get_service(db_path: str, service_id: int) -> dict | None:
    return await _fetchone(
        db_path,
        "SELECT id, name, duration_min, price FROM services WHERE id = ? AND active = 1",
        (service_id,),
    )


async def add_service(db_path: str, name: str, duration_min: int, price: int) -> int:
    async with aiosqlite.connect(db_path) as db:
        cur = await db.execute(
            "INSERT INTO services (name, duration_min, price, active) VALUES (?, ?, ?, 1)",
            (name, duration_min, price),
        )
        await db.commit()
        return int(cur.lastrowid)


async def set_service_active(db_path: str, service_id: int, active: bool) -> bool:
    async with aiosqlite.connect(db_path) as db:
        cur = await db.execute(
            "UPDATE services SET active = ? WHERE id = ?",
            (1 if active else 0, service_id),
        )
        await db.commit()
        return cur.rowcount > 0


async def delete_service(db_path: str, service_id: int) -> bool:
    """Удаляет услугу, только если по ней ещё нет записей."""
    async with aiosqlite.connect(db_path) as db:
        cur = await db.execute("SELECT COUNT(*) FROM appointments WHERE service_id = ?", (service_id,))
        (count,) = await cur.fetchone()
        if count:
            return False
        cur = await db.execute("DELETE FROM services WHERE id = ?", (service_id,))
        await db.commit()
        return cur.rowcount > 0


# --------------------------------------------------------------------------- #
# График работы (0 = понедельник ... 6 = воскресенье)
# --------------------------------------------------------------------------- #


async def get_schedule(db_path: str) -> list[dict]:
    return await _fetchall(
        db_path,
        "SELECT weekday, enabled, start_hour, end_hour FROM schedule ORDER BY weekday",
    )


async def get_day_schedule(db_path: str, weekday: int) -> dict | None:
    return await _fetchone(
        db_path,
        "SELECT weekday, enabled, start_hour, end_hour FROM schedule WHERE weekday = ?",
        (weekday,),
    )


async def update_schedule(
    db_path: str,
    weekday: int,
    *,
    enabled: bool | None = None,
    start_hour: int | None = None,
    end_hour: int | None = None,
) -> dict | None:
    current = await get_day_schedule(db_path, weekday)
    if current is None:
        return None
    new_enabled = current["enabled"] if enabled is None else int(bool(enabled))
    new_start = current["start_hour"] if start_hour is None else int(start_hour)
    new_end = current["end_hour"] if end_hour is None else int(end_hour)
    if not (0 <= new_start < new_end <= 24):
        raise ValueError("Некорректные часы работы: нужно 0 <= start_hour < end_hour <= 24")
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            "UPDATE schedule SET enabled = ?, start_hour = ?, end_hour = ? WHERE weekday = ?",
            (new_enabled, new_start, new_end, weekday),
        )
        await db.commit()
    return await get_day_schedule(db_path, weekday)


# --------------------------------------------------------------------------- #
# Записи
# --------------------------------------------------------------------------- #


async def get_busy(db_path: str, day_iso: str) -> list[dict]:
    return await _fetchall(
        db_path,
        """
        SELECT a.time AS time, s.duration_min AS duration_min
        FROM appointments a
        JOIN services s ON s.id = a.service_id
        WHERE a.date = ? AND a.status IN (?, ?)
        """,
        (day_iso, *ACTIVE_STATUSES),
    )


async def create_appointment(
    db_path: str,
    *,
    user_id: int,
    username: str | None,
    client_name: str,
    phone: str,
    service_id: int,
    day_iso: str,
    time_str: str,
) -> int:
    created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    async with aiosqlite.connect(db_path) as db:
        cur = await db.execute(
            """
            INSERT INTO appointments
                (user_id, username, client_name, phone, service_id, date, time, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)
            """,
            (user_id, username, client_name, phone, service_id, day_iso, time_str, created_at),
        )
        await db.commit()
        return int(cur.lastrowid)


async def get_appointment(db_path: str, appt_id: int) -> dict | None:
    return await _fetchone(db_path, _APPT_SELECT + " WHERE a.id = ?", (appt_id,))


async def get_user_appointments(db_path: str, user_id: int, from_day_iso: str) -> list[dict]:
    return await _fetchall(
        db_path,
        _APPT_SELECT
        + """
        WHERE a.user_id = ? AND a.status IN (?, ?) AND a.date >= ?
        ORDER BY a.date, a.time, a.id
        """,
        (user_id, *ACTIVE_STATUSES, from_day_iso),
    )


async def get_appointments_by_date(db_path: str, day_iso: str) -> list[dict]:
    return await _fetchall(
        db_path,
        _APPT_SELECT + " WHERE a.date = ? ORDER BY a.time, a.id",
        (day_iso,),
    )


async def get_all_active(db_path: str, from_day_iso: str) -> list[dict]:
    return await _fetchall(
        db_path,
        _APPT_SELECT
        + """
        WHERE a.status IN (?, ?) AND a.date >= ?
        ORDER BY a.date, a.time, a.id
        """,
        (*ACTIVE_STATUSES, from_day_iso),
    )


async def list_appointments_for_export(db_path: str) -> list[dict]:
    return await _fetchall(db_path, _APPT_SELECT + " ORDER BY a.date, a.time, a.id")


async def set_status(
    db_path: str,
    appt_id: int,
    status: str,
    allowed_current: tuple[str, ...] = ACTIVE_STATUSES,
) -> bool:
    """Атомарно меняет статус, только если текущий статус в allowed_current."""
    placeholders = ", ".join("?" for _ in allowed_current)
    async with aiosqlite.connect(db_path) as db:
        cur = await db.execute(
            f"UPDATE appointments SET status = ? WHERE id = ? AND status IN ({placeholders})",
            (status, appt_id, *allowed_current),
        )
        await db.commit()
        return cur.rowcount > 0


# --------------------------------------------------------------------------- #
# Напоминания
# --------------------------------------------------------------------------- #


async def get_due_reminders(db_path: str, now_local: str, until_local: str) -> list[dict]:
    """Активные записи в окне [now_local, until_local] (формат 'YYYY-MM-DD HH:MM'),
    по которым ещё не отправляли напоминание."""
    return await _fetchall(
        db_path,
        _APPT_SELECT
        + """
        WHERE a.status IN (?, ?) AND a.reminded_at IS NULL
          AND (a.date || ' ' || a.time) >= ?
          AND (a.date || ' ' || a.time) <= ?
        ORDER BY a.date, a.time, a.id
        """,
        (*ACTIVE_STATUSES, now_local, until_local),
    )


async def mark_reminded(db_path: str, appt_id: int) -> None:
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            "UPDATE appointments SET reminded_at = ? WHERE id = ?",
            (datetime.now(timezone.utc).isoformat(timespec="seconds"), appt_id),
        )
        await db.commit()
