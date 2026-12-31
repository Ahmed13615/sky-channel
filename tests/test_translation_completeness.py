import unittest

import translation


class TranslationCompletenessTests(unittest.TestCase):
    def test_preserves_all_source_numbers(self):
        self.assertTrue(translation.validate_arabic_translation(
            "Update 2.4 arrives on 2026-12-31 at 12:30.",
            "يصل التحديث 2.4 في 2026-12-31 الساعة 12:30."
        ))

    def test_rejects_missing_number_from_announcement(self):
        self.assertFalse(translation.validate_arabic_translation(
            "Collect 20 candles before 18:00.",
            "اجمع الشموع قبل الموعد."
        ))

    def test_normalizes_arabic_indic_digits(self):
        self.assertTrue(translation.validate_arabic_translation(
            "Collect 20 candles.", "اجمع ٢٠ شمعة."
        ))

    def test_rejects_implausibly_short_long_announcement(self):
        self.assertFalse(translation.validate_arabic_translation(
            "A" * 130, "تم التحديث"
        ))

    def test_does_not_apply_length_heuristic_to_short_phrases(self):
        self.assertTrue(translation.validate_arabic_translation(
            "New season", "موسم جديد"
        ))


if __name__ == "__main__":
    unittest.main()
