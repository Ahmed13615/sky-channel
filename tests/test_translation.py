import unittest
import urllib.error
from email.message import Message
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

    def test_verified_daily_quest_phrases_use_curated_arabic(self):
        cases = {
            "プレイヤーに手を振る": "لوّح للاعب",
            "書庫で光をつかまえる": "اجمع الضوء في قبو المعرفة",
            "光のクラゲにエナジーを回復してもらう": "استعد طاقتك بمساعدة قنديل البحر المضيء",
            "音色の案内人に星月夜の砂漠で会いましょう": "قابل مرشد الألحان في صحراء ليلة مرصعة بالنجوم",
            "通常キャンドル": "شموع عادية",
        }
        for japanese, arabic in cases.items():
            with self.subTest(japanese=japanese):
                protected, replacements = translation._protect_terms(japanese)
                self.assertEqual(list(replacements.values()), [arabic])
                self.assertNotIn(japanese, protected)
                self.assertFalse(translation.contains_japanese(arabic))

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

    def test_rate_limit_honors_retry_after_and_uses_fallback_host(self):
        translation._rate_limited_until = 0.0
        headers = Message()
        headers['Retry-After'] = '7'
        limited = urllib.error.HTTPError('https://translate.googleapis.com', 429, 'Too Many Requests', headers, None)
        with patch.object(translation, '_google_request', side_effect=[limited, 'تمت الترجمة']) as request, patch.object(translation.time, 'sleep') as sleep:
            result = translation._request_translation('テスト')
        self.assertEqual(result, 'تمت الترجمة')
        sleep.assert_called_once_with(7.0)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[1].args[1], 'translate.google.com')

    def test_rate_limit_does_not_trigger_many_rapid_retries(self):
        translation._rate_limited_until = 0.0
        headers = Message()
        limited = urllib.error.HTTPError('https://translate.googleapis.com', 429, 'Too Many Requests', headers, None)
        with patch.object(translation, '_google_request', side_effect=[limited, limited]) as request, patch.object(translation.time, 'sleep') as sleep:
            with self.assertRaises(RuntimeError):
                translation._request_translation('テスト')
        self.assertEqual(request.call_count, 2)
        self.assertEqual(sleep.call_count, 1)
        self.assertEqual(sleep.call_args.args[0], 12.0)

if __name__ == "__main__":
    unittest.main()
