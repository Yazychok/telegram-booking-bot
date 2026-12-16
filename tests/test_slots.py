import unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.slots import generate_slots, human_date

TZ = ZoneInfo("Europe/Moscow")
DAY = date(2026, 12, 16)


def dt(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=TZ)


class GenerateSlotsTests(unittest.TestCase):
    def test_full_day_grid(self):
        slots = generate_slots(DAY, dt(2026, 12, 16, 9), work_start=10, work_end=13, step_min=60, duration_min=60)
        self.assertEqual(slots, ["10:00", "11:00", "12:00"])

    def test_step_and_duration(self):
        slots = generate_slots(DAY, dt(2026, 12, 16, 9), work_start=10, work_end=14, step_min=30, duration_min=90)
        # последний возможный старт: 14:00 - 90 мин = 12:30
        self.assertEqual(slots, ["10:00", "10:30", "11:00", "11:30", "12:00", "12:30"])

    def test_past_slots_skipped_today(self):
        slots = generate_slots(DAY, dt(2026, 12, 16, 11, 15), work_start=10, work_end=14, step_min=60, duration_min=60)
        self.assertEqual(slots, ["12:00", "13:00"])

    def test_time_equal_to_now_is_not_available(self):
        slots = generate_slots(DAY, dt(2026, 12, 16, 12), work_start=10, work_end=14, step_min=60, duration_min=60)
        self.assertEqual(slots, ["13:00"])

    def test_future_day_not_affected_by_now(self):
        slots = generate_slots(
            date(2026, 12, 17), dt(2026, 12, 16, 23), work_start=10, work_end=12, step_min=60, duration_min=60
        )
        self.assertEqual(slots, ["10:00", "11:00"])

    def test_busy_interval_blocks_overlapping_slots(self):
        slots = generate_slots(
            DAY,
            dt(2026, 12, 16, 9),
            work_start=10,
            work_end=15,
            step_min=60,
            duration_min=60,
            busy=[("11:00", 60)],
        )
        self.assertEqual(slots, ["10:00", "12:00", "13:00", "14:00"])

    def test_long_service_overlaps_busy(self):
        slots = generate_slots(
            DAY,
            dt(2026, 12, 16, 9),
            work_start=10,
            work_end=15,
            step_min=60,
            duration_min=120,
            busy=[("12:00", 60)],
        )
        # 10:00–12:00 свободно; 11:00–13:00 и 12:00–14:00 пересекают занятое; 13:00–15:00 свободно
        self.assertEqual(slots, ["10:00", "13:00"])

    def test_adjacent_intervals_do_not_overlap(self):
        slots = generate_slots(
            DAY,
            dt(2026, 12, 16, 9),
            work_start=10,
            work_end=13,
            step_min=60,
            duration_min=60,
            busy=[("11:00", 60)],
        )
        # Слот 10:00–11:00 заканчивается ровно там, где начинается занятое время
        self.assertEqual(slots, ["10:00", "12:00"])

    def test_no_slots_when_day_full(self):
        slots = generate_slots(
            DAY,
            dt(2026, 12, 16, 9),
            work_start=10,
            work_end=12,
            step_min=60,
            duration_min=60,
            busy=[("10:00", 60), ("11:00", 60)],
        )
        self.assertEqual(slots, [])

    def test_previous_day_returns_empty(self):
        slots = generate_slots(DAY, dt(2026, 12, 17, 9), work_start=10, work_end=19, step_min=60, duration_min=60)
        self.assertEqual(slots, [])

    def test_day_too_short_for_service(self):
        slots = generate_slots(DAY, dt(2026, 12, 16, 9), work_start=10, work_end=11, step_min=60, duration_min=120)
        self.assertEqual(slots, [])

    def test_min_lead_minutes(self):
        slots = generate_slots(
            DAY,
            dt(2026, 12, 16, 10, 45),
            work_start=10,
            work_end=13,
            step_min=60,
            duration_min=60,
            min_lead_min=30,
        )
        # 10:45 + 30 мин = 11:15, поэтому слот 11:00 уже недоступен
        self.assertEqual(slots, ["12:00"])

    def test_human_date(self):
        self.assertEqual(human_date(date(2026, 12, 16), date(2026, 12, 16)), "Сегодня, 16.12 (ср)")
        self.assertEqual(human_date(date(2026, 12, 17), date(2026, 12, 16)), "Завтра, 17.12 (чт)")
        self.assertEqual(human_date(date(2026, 12, 18), date(2026, 12, 16)), "18.12 (пт)")


if __name__ == "__main__":
    unittest.main()
