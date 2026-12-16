from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DEFAULT_ABOUT_TEXT = (
    "Онлайн-запись на услуги.\n"
    "Адрес: укажите адрес\n"
    "Телефон: укажите телефон"
)


def _parse_admin_ids(value: str) -> tuple[int, ...]:
    ids: list[int] = []
    for chunk in value.replace(";", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            ids.append(int(chunk))
        except ValueError as exc:
            raise RuntimeError(f"Некорректный ID администратора в ADMIN_IDS: {chunk!r}") from exc
    return tuple(ids)


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_ids: tuple[int, ...]
    timezone: str
    work_start: int
    work_end: int
    slot_step_min: int
    days_ahead: int
    db_path: str
    about_text: str
    proxy_url: str | None = None
    reminder_hours_before: int = 24
    reminder_poll_seconds: int = 60


def load_settings() -> Settings:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "BOT_TOKEN не задан. Скопируйте .env.example в .env и укажите токен от @BotFather."
        )

    timezone = os.getenv("TIMEZONE", "Europe/Moscow").strip() or "Europe/Moscow"
    try:
        ZoneInfo(timezone)
    except Exception as exc:
        raise RuntimeError(f"Неизвестный часовой пояс TIMEZONE={timezone!r}") from exc

    work_start = int(os.getenv("WORK_START", "10"))
    work_end = int(os.getenv("WORK_END", "19"))
    if not (0 <= work_start < work_end <= 24):
        raise RuntimeError("Проверьте WORK_START и WORK_END: нужно 0 <= WORK_START < WORK_END <= 24")

    reminder_poll = int(os.getenv("REMINDER_POLL_SECONDS", "60"))
    if reminder_poll < 10:
        raise RuntimeError("REMINDER_POLL_SECONDS должен быть не меньше 10")

    return Settings(
        bot_token=token,
        admin_ids=_parse_admin_ids(os.getenv("ADMIN_IDS", "")),
        timezone=timezone,
        work_start=work_start,
        work_end=work_end,
        slot_step_min=int(os.getenv("SLOT_STEP_MIN", "60")),
        days_ahead=int(os.getenv("DAYS_AHEAD", "10")),
        db_path=os.getenv("DB_PATH", "data/bot.db").strip() or "data/bot.db",
        about_text=os.getenv("ABOUT_TEXT", "").strip().strip('"') or DEFAULT_ABOUT_TEXT,
        proxy_url=os.getenv("PROXY_URL", "").strip() or None,
        reminder_hours_before=int(os.getenv("REMINDER_HOURS_BEFORE", "24")),
        reminder_poll_seconds=reminder_poll,
    )


def resolve_db_path(settings: Settings) -> str:
    path = Path(settings.db_path)
    if not path.is_absolute():
        path = BASE_DIR / path
    return str(path)
