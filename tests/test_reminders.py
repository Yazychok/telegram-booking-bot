import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app import db
from app.config import Settings
from app.reminders import send_due_reminders

TZ = ZoneInfo("Europe/Moscow")


class FakeBot:
    def __init__(self):
        self.messages: list[tuple[int, str]] = []

    async def send_message(self, chat_id: int, text: str, **kwargs):
        self.messages.append((chat_id, text))


def make_settings(db_path: str, hours: int = 24) -> Settings:
    return Settings(
        bot_token="test-token",
        admin_ids=(),
        timezone="Europe/Moscow",
        work_start=10,
        work_end=19,
        slot_step_min=60,
        days_ahead=10,
        db_path=db_path,
        about_text="",
        reminder_hours_before=hours,
        reminder_poll_seconds=60,
    )


class ReminderTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "test.db")
        await db.init_db(self.db_path)
        self.services = await db.list_services(self.db_path)

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def _book(self, user_id: int, day: str, time: str) -> int:
        return await db.create_appointment(
            self.db_path,
            user_id=user_id,
            username=None,
            client_name="Клиент",
            phone="+79001234567",
            service_id=self.services[0]["id"],
            day_iso=day,
            time_str=time,
        )

    async def test_sends_only_for_upcoming_within_window_and_marks(self):
        soon = await self._book(1, "2026-12-20", "10:00")
        far = await self._book(2, "2026-12-22", "10:00")
        cancelled = await self._book(3, "2026-12-20", "12:00")
        await db.set_status(self.db_path, cancelled, "cancelled")

        bot = FakeBot()
        now = datetime(2026, 12, 19, 12, 0, tzinfo=TZ)
        settings = make_settings(self.db_path, hours=24)

        sent = await send_due_reminders(bot, settings, self.db_path, now=now)
        self.assertEqual(sent, 1)
        self.assertEqual(len(bot.messages), 1)
        chat_id, text = bot.messages[0]
        self.assertEqual(chat_id, 1)
        self.assertIn("Напоминание о записи", text)
        self.assertIn("20.12", text)
        self.assertIn("10:00", text)

        # повторный запуск никого не дублирует
        sent_again = await send_due_reminders(bot, settings, self.db_path, now=now)
        self.assertEqual(sent_again, 0)
        self.assertEqual(len(bot.messages), 1)

        # запись far ещё не отмечена и попадёт в окно позже
        rows = await db.get_due_reminders(self.db_path, "2026-12-25 00:00", "2026-12-26 00:00")
        self.assertEqual(rows, [])
        rows = await db.get_due_reminders(self.db_path, "2026-12-20 12:00", "2026-12-22 12:00")
        self.assertEqual([r["id"] for r in rows], [far])

    async def test_disabled_when_hours_zero(self):
        await self._book(1, "2026-12-20", "10:00")
        bot = FakeBot()
        now = datetime(2026, 12, 19, 12, 0, tzinfo=TZ)
        sent = await send_due_reminders(bot, make_settings(self.db_path, hours=0), self.db_path, now=now)
        self.assertEqual(sent, 0)
        self.assertEqual(bot.messages, [])

    async def test_failed_send_is_marked_and_does_not_block_others(self):
        class FlakyBot(FakeBot):
            async def send_message(self, chat_id, text, **kwargs):
                if chat_id == 1:
                    raise RuntimeError("Forbidden: bot was blocked by the user")
                await super().send_message(chat_id, text, **kwargs)

        await self._book(1, "2026-12-20", "10:00")
        await self._book(2, "2026-12-20", "11:00")
        bot = FlakyBot()
        now = datetime(2026, 12, 19, 12, 0, tzinfo=TZ)
        sent = await send_due_reminders(bot, make_settings(self.db_path), self.db_path, now=now)
        self.assertEqual(sent, 2)
        self.assertEqual([chat_id for chat_id, _ in bot.messages], [2])
        self.assertEqual(await db.get_due_reminders(self.db_path, "2026-12-19 00:00", "2026-12-23 00:00"), [])


if __name__ == "__main__":
    unittest.main()
