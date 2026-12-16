import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import db


class DbTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "test.db")
        await db.init_db(self.db_path)

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def _book(self, *, user_id=1, username="tester", name="Анна", day="2026-12-20", time="10:00", service_index=0):
        services = await db.list_services(self.db_path)
        svc = services[service_index]
        return await db.create_appointment(
            self.db_path,
            user_id=user_id,
            username=username,
            client_name=name,
            phone="+79001234567",
            service_id=svc["id"],
            day_iso=day,
            time_str=time,
        )

    async def test_seed_services(self):
        services = await db.list_services(self.db_path)
        self.assertEqual(len(services), 3)
        self.assertEqual(services[0]["name"], "Стрижка")

    async def test_seed_schedule(self):
        days = await db.get_schedule(self.db_path)
        self.assertEqual([d["weekday"] for d in days], list(range(7)))
        self.assertTrue(all(d["enabled"] == 1 for d in days))
        self.assertTrue(all(d["start_hour"] == 10 and d["end_hour"] == 19 for d in days))

    async def test_booking_blocks_slot_and_cancel_frees_it(self):
        services = await db.list_services(self.db_path)
        svc = services[0]
        appt_id = await self._book(time="10:00")
        busy = await db.get_busy(self.db_path, "2026-12-20")
        self.assertEqual(busy, [{"time": "10:00", "duration_min": svc["duration_min"]}])

        appt = await db.get_appointment(self.db_path, appt_id)
        self.assertEqual(appt["status"], "active")
        self.assertEqual(appt["service_name"], svc["name"])

        # повторная отмена уже отменённой записи не проходит
        self.assertTrue(await db.set_status(self.db_path, appt_id, "cancelled"))
        self.assertFalse(await db.set_status(self.db_path, appt_id, "cancelled"))
        self.assertFalse(await db.set_status(self.db_path, appt_id, "confirmed"))

        # после отмены слот снова свободен
        self.assertEqual(await db.get_busy(self.db_path, "2026-12-20"), [])

    async def test_user_and_admin_queries(self):
        a1 = await self._book(user_id=1, username=None, day="2026-12-20", time="10:00")
        a2 = await self._book(user_id=2, username="bob", name="Борис", day="2026-12-21", time="12:00", service_index=1)
        await db.set_status(self.db_path, a2, "cancelled")

        mine = await db.get_user_appointments(self.db_path, 1, "2026-12-16")
        self.assertEqual([a["id"] for a in mine], [a1])

        active = await db.get_all_active(self.db_path, "2026-12-16")
        self.assertEqual([a["id"] for a in active], [a1])

        by_date = await db.get_appointments_by_date(self.db_path, "2026-12-21")
        self.assertEqual([a["status"] for a in by_date], ["cancelled"])

        exported = await db.list_appointments_for_export(self.db_path)
        self.assertEqual([a["id"] for a in exported], [a1, a2])

    async def test_services_admin_management(self):
        new_id = await db.add_service(self.db_path, "Борода", 30, 800)
        all_services = await db.list_all_services(self.db_path)
        self.assertEqual(len(all_services), 4)
        self.assertEqual(all_services[-1]["name"], "Борода")
        self.assertEqual(all_services[-1]["active"], 1)

        # скрываем услугу — клиенты её больше не видят
        self.assertTrue(await db.set_service_active(self.db_path, new_id, False))
        self.assertIsNone(await db.get_service(self.db_path, new_id))
        self.assertNotIn(new_id, [s["id"] for s in await db.list_services(self.db_path)])
        self.assertEqual(len(await db.list_all_services(self.db_path)), 4)

        # показываем обратно
        await db.set_service_active(self.db_path, new_id, True)
        self.assertIsNotNone(await db.get_service(self.db_path, new_id))

        # услугу без записей можно удалить
        self.assertTrue(await db.delete_service(self.db_path, new_id))
        self.assertEqual(len(await db.list_all_services(self.db_path)), 3)

        # услугу с записями удалить нельзя
        await self._book()
        self.assertFalse(await db.delete_service(self.db_path, 1))
        self.assertIsNotNone(await db.get_service(self.db_path, 1))

    async def test_schedule_update(self):
        day = await db.update_schedule(self.db_path, 6, enabled=False)
        self.assertEqual(day["enabled"], 0)
        self.assertEqual(day["start_hour"], 10)

        day = await db.update_schedule(self.db_path, 0, start_hour=9, end_hour=18)
        self.assertEqual((day["start_hour"], day["end_hour"]), (9, 18))
        self.assertEqual(day["enabled"], 1)

        with self.assertRaises(ValueError):
            await db.update_schedule(self.db_path, 0, start_hour=18, end_hour=18)
        with self.assertRaises(ValueError):
            await db.update_schedule(self.db_path, 0, start_hour=-1)
        with self.assertRaises(ValueError):
            await db.update_schedule(self.db_path, 0, end_hour=25)
        self.assertIsNone(await db.update_schedule(self.db_path, 9, enabled=True))

    async def test_due_reminders_and_mark(self):
        due = await self._book(day="2026-12-20", time="10:00")
        later = await self._book(day="2026-12-22", time="10:00", service_index=1)
        cancelled = await self._book(day="2026-12-20", time="15:00")
        await db.set_status(self.db_path, cancelled, "cancelled")

        # окно: 19.12 12:00 – 20.12 12:00
        rows = await db.get_due_reminders(self.db_path, "2026-12-19 12:00", "2026-12-20 12:00")
        self.assertEqual([r["id"] for r in rows], [due])

        await db.mark_reminded(self.db_path, due)
        rows = await db.get_due_reminders(self.db_path, "2026-12-19 12:00", "2026-12-22 12:00")
        self.assertEqual([r["id"] for r in rows], [later])


class MigrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_database_gets_reminded_at_and_schedule(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "legacy.db")
            con = sqlite3.connect(path)
            con.executescript(
                """
                CREATE TABLE services (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    duration_min INTEGER NOT NULL,
                    price INTEGER NOT NULL DEFAULT 0,
                    active INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE appointments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    username TEXT,
                    client_name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    service_id INTEGER NOT NULL,
                    date TEXT NOT NULL,
                    time TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL
                );
                INSERT INTO services (name, duration_min, price) VALUES ('Старая услуга', 45, 1000);
                INSERT INTO appointments (user_id, client_name, phone, service_id, date, time, status, created_at)
                VALUES (1, 'Гость', '+79000000000', 1, '2026-12-20', '10:00', 'active', '2026-12-01T10:00:00+00:00');
                """
            )
            con.commit()
            con.close()

            await db.init_db(path, work_start=9, work_end=20)

            con = sqlite3.connect(path)
            cols = {row[1] for row in con.execute("PRAGMA table_info(appointments)")}
            con.close()
            self.assertIn("reminded_at", cols)

            # существующие данные не потеряны, демо-услуги не добавились
            services = await db.list_services(path)
            self.assertEqual([s["name"] for s in services], ["Старая услуга"])
            appts = await db.list_appointments_for_export(path)
            self.assertEqual([a["client_name"] for a in appts], ["Гость"])

            # график создан из переданных рабочих часов
            days = await db.get_schedule(path)
            self.assertEqual(len(days), 7)
            self.assertTrue(all(d["start_hour"] == 9 and d["end_hour"] == 20 for d in days))


if __name__ == "__main__":
    unittest.main()
