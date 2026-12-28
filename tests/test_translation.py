import unittest
from unittest.mock import patch

import translation


class TranslationGlossaryTests(unittest.TestCase):
    def test_longest_game_term_is_protected_first(self):
        protected, replacements = translation._protect_terms("星のキャンドル")
        self.assertEqual(len(replacements), 1)
        self.assertEqual(list(replacements.values()), ["شموع الصعود"])
        self.assertNotIn("星", protected)

    def test_multiple_terms_are_restored(self):
        protected, replacements = translation._protect_terms("孤島の精霊")
        restored = translation._restore_terms(
            protected.replace("の", " من "), replacements
        )
        self.assertIn("جزيرة الفجر", restored)
        self.assertIn("روح", restored)

    def test_missing_placeholder_is_rejected(self):
        with self.assertRaises(ValueError):
            translation._restore_terms("نص مترجم", {"ZXQSKYTERM0000QXZ": "روح"})

    def test_japanese_text_detector(self):
        self.assertFalse(translation.contains_japanese("أجنحة النور"))
        self.assertTrue(translation.contains_japanese("未翻訳の文章"))

    def test_empty_input_does_not_call_provider(self):
        with patch.object(translation, "_request_translation") as provider:
            self.assertIsNone(translation.translate_jp_to_ar("   "))
            provider.assert_not_called()

    def test_protected_term_can_be_translated_without_corruption(self):
        translation._translate_cached.cache_clear()
        with patch.object(
            translation, "_request_translation",
            side_effect=lambda value: value
        ):
            result = translation.translate_jp_to_ar("精霊")
        self.assertEqual(result, "روح")
        self.assertFalse(translation.contains_japanese(result or ""))

    def test_expanded_spirit_glossary_covers_multiple_eras(self):
        cases = {
            "指差すキャンドル職人": "صانع الشموع المشير",
            "敬礼する守護者": "الحارس المؤدي للتحية",
            "海月の語り部": "راوي قناديل البحر",
            "水の預言者": "نبي الماء",
            "繊細な漁師": "الصياد الحسّاس",
            "忘れっぽい劇作家": "كاتب المسرحيات كثير النسيان",
        }
        for japanese, arabic in cases.items():
            with self.subTest(japanese=japanese):
                protected, replacements = translation._protect_terms(japanese)
                self.assertEqual(list(replacements.values()), [arabic])
                self.assertNotIn(japanese, protected)

    def test_long_spirit_name_wins_over_generic_spirit_term(self):
        protected, replacements = translation._protect_terms("のんびり屋の音楽家")
        self.assertEqual(list(replacements.values()), ["الموسيقي الهادئ"])
        self.assertNotIn("精霊", protected)


if __name__ == "__main__":
    unittest.main()
