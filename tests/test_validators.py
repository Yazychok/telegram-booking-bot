import unittest

from app.validators import clean_name, normalize_phone


class ValidatorsTests(unittest.TestCase):
    def test_clean_name(self):
        self.assertEqual(clean_name("  Анна   Мария "), "Анна Мария")
        self.assertIsNone(clean_name("А"))
        self.assertIsNone(clean_name(""))
        self.assertIsNone(clean_name("   "))
        self.assertIsNone(clean_name("а" * 51))

    def test_normalize_phone(self):
        self.assertEqual(normalize_phone("+7 900 123-45-67"), "+79001234567")
        self.assertEqual(normalize_phone("8 (900) 123-45-67"), "+79001234567")
        self.assertEqual(normalize_phone("9001234567"), "+9001234567")
        self.assertEqual(normalize_phone("+380 50 123 45 67"), "+380501234567")
        self.assertIsNone(normalize_phone("12345"))
        self.assertIsNone(normalize_phone(""))
        self.assertIsNone(normalize_phone(None))
        self.assertIsNone(normalize_phone("1" * 16))


if __name__ == "__main__":
    unittest.main()
