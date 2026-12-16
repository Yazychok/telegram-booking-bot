import io
import unittest

from openpyxl import load_workbook

from app.export import HEADERS, build_appointments_xlsx

SAMPLE = {
    "id": 7,
    "user_id": 123456789,
    "username": "anna",
    "client_name": "Анна",
    "phone": "+79001234567",
    "service_id": 1,
    "date": "2026-12-16",
    "time": "14:00",
    "status": "confirmed",
    "created_at": "2026-12-15T10:20:30+00:00",
    "service_name": "Стрижка",
    "duration_min": 60,
    "price": 1500,
}


class ExportTests(unittest.TestCase):
    def test_xlsx_contains_headers_and_row(self):
        data = build_appointments_xlsx([SAMPLE])
        wb = load_workbook(io.BytesIO(data))
        ws = wb["Записи"]
        self.assertEqual(tuple(cell.value for cell in ws[1]), HEADERS)
        row = [cell.value for cell in ws[2]]
        self.assertEqual(row[0], 7)
        self.assertEqual(row[1], "16.12.2026")
        self.assertEqual(row[2], "ср")
        self.assertEqual(row[3], "14:00")
        self.assertEqual(row[4], "Стрижка")
        self.assertEqual(row[5], 60)
        self.assertEqual(row[6], 1500)
        self.assertEqual(row[7], "Анна")
        self.assertEqual(row[8], "+79001234567")
        self.assertEqual(row[9], "@anna")
        self.assertEqual(row[10], "Подтверждена")

    def test_xlsx_without_username_uses_user_id(self):
        appt = dict(SAMPLE, username=None, status="cancelled")
        wb = load_workbook(io.BytesIO(build_appointments_xlsx([appt])))
        ws = wb["Записи"]
        self.assertEqual(ws["J2"].value, "123456789")
        self.assertEqual(ws["K2"].value, "Отменена")

    def test_empty_export_has_only_headers(self):
        wb = load_workbook(io.BytesIO(build_appointments_xlsx([])))
        ws = wb["Записи"]
        self.assertEqual(ws.max_row, 1)


if __name__ == "__main__":
    unittest.main()
