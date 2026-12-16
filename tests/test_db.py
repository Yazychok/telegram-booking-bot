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

    async def test_seed_services(self):
        services = await db.list_services(self.db_path)
        self.assertEqual(len(services), 3)
        self.assertEqual(services[0]["name"], "Стрижка")

    async def test_booking_blocks_slot_and_cancel_frees_it(self):
        services = await db.list_services(self.db_path)
        svc = services[0]
        appt_id = await db.create_appointment(
            self.db_path,
            user_id=1,
            username="tester",
            client_name="Анна",
            phone="+79001234567",
            service_id=svc["id"],
            day_iso="2026-12-20",
            time_str="10:00",
        )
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
        services = await db.list_services(self.db_path)
        a1 = await db.create_appointment(
            self.db_path,
            user_id=1,
            username=None,
            client_name="Анна",
            phone="+79001234567",
            service_id=services[0]["id"],
            day_iso="2026-12-20",
            time_str="10:00",
        )
        a2 = await db.create_appointment(
            self.db_path,
            user_id=2,
            username="bob",
            client_name="Борис",
            phone="+79007654321",
            service_id=services[1]["id"],
            day_iso="2026-12-21",
            time_str="12:00",
        )
        await db.set_status(self.db_path, a2, "cancelled")

        mine = await db.get_user_appointments(self.db_path, 1, "2026-12-16")
        self.assertEqual([a["id"] for a in mine], [a1])

        active = await db.get_all_active(self.db_path, "2026-12-16")
        self.assertEqual([a["id"] for a in active], [a1])

        by_date = await db.get_appointments_by_date(self.db_path, "2026-12-21")
        self.assertEqual([a["status"] for a in by_date], ["cancelled"])


if __name__ == "__main__":
    unittest.main()
