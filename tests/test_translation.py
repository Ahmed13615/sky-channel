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


if __name__ == "__main__":
    unittest.main()
