from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import aiosqlite

# Демо-услуги: меняйте под себя (название, длительность в минутах, цена в рублях)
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
    created_at TEXT NOT NULL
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


async def init_db(db_path: str) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(db_path) as db:
        await db.executescript(SCHEMA)
        cur = await db.execute("SELECT COUNT(*) FROM services")
        (count,) = await cur.fetchone()
        if count == 0:
            await db.executemany(
                "INSERT INTO services (name, duration_min, price) VALUES (?, ?, ?)",
                DEFAULT_SERVICES,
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


async def list_services(db_path: str) -> list[dict]:
    return await _fetchall(
        db_path,
        "SELECT id, name, duration_min, price FROM services WHERE active = 1 ORDER BY id",
    )


async def get_service(db_path: str, service_id: int) -> dict | None:
    return await _fetchone(
        db_path,
        "SELECT id, name, duration_min, price FROM services WHERE id = ? AND active = 1",
        (service_id,),
    )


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
