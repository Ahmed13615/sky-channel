import ast
import re
import unittest
from pathlib import Path
import urllib.error
from email.message import Message
from unittest.mock import patch

import translation


class TranslationGlossaryTests(unittest.TestCase):
    def test_glossary_source_has_no_duplicate_keys(self):
        source = Path(translation.__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        glossary = next(
            node for node in tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "SKY_TERMS"
                    for target in node.targets)
        )
        keys = [ast.literal_eval(key) for key in glossary.value.keys]
        self.assertEqual(len(keys), len(set(keys)), "SKY_TERMS contains duplicate keys")

    def test_glossary_entries_are_nonempty(self):
        self.assertTrue(translation.SKY_TERMS)
        for source, arabic in translation.SKY_TERMS.items():
            with self.subTest(source=source):
                self.assertTrue(source.strip())
                self.assertTrue(arabic.strip())

    def test_term_matcher_checks_longer_terms_first(self):
        expected = "|".join(
            re.escape(term)
            for term in sorted(translation.SKY_TERMS, key=len, reverse=True)
        )
        self.assertEqual(translation._TERM_RE.pattern, expected)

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

    def test_duplicated_placeholder_is_rejected(self):
        with self.assertRaises(ValueError):
            translation._restore_terms(
                "ZXQSKYTERM0000QXZ و ZXQSKYTERM0000QXZ",
                {"ZXQSKYTERM0000QXZ": "روح"},
            )

    def test_source_placeholder_text_does_not_collide_with_protected_term(self):
        source = "ZXQSKYTERM0000QXZ 精霊"
        protected, replacements = translation._protect_terms(source)
        self.assertEqual(len(replacements), 1)
        token = next(iter(replacements))
        self.assertNotIn(token, source)
        self.assertIn("ZXQSKYTERM0000QXZ", protected)
        self.assertEqual(
            translation._restore_terms(protected, replacements),
            "ZXQSKYTERM0000QXZ روح",
        )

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

    def test_current_social_daily_quest_phrases_are_curated(self):
        cases = {
            "５人の異なるプレイヤーに呼びかける": "نادِ خمسة لاعبين مختلفين",
            "他のプレイヤーと感情表現を使う": "استخدم تعبيراً حركياً مع لاعب آخر",
        }
        for japanese, arabic in cases.items():
            with self.subTest(japanese=japanese):
                protected, replacements = translation._protect_terms(japanese)
                self.assertEqual(list(replacements.values()), [arabic])
                self.assertNotIn(japanese, protected)
                self.assertFalse(translation.contains_japanese(arabic))

    def test_recurring_daily_quest_glossary(self):
        cases = {
            "草原で光をつかまえる": "اجمع الضوء في مرج ضوء النهار",
            "雨林で光をつかまえる": "اجمع الضوء في الغابة المخفية",
            "峡谷で光をつかまえる": "اجمع الضوء في وادي النصر",
            "捨てられた地で光をつかまえる": "اجمع الضوء في الأرض المقفرة",
            "精霊の記憶を呼び起こす": "أيقظ ذكرى الروح",
            "草原で精霊の記憶を呼び起こす": "أيقظ ذكرى روح في مرج ضوء النهار",
            "雨林で精霊の記憶を呼び起こす": "أيقظ ذكرى روح في الغابة المخفية",
            "峡谷で精霊の記憶を呼び起こす": "أيقظ ذكرى روح في وادي النصر",
            "捨てられた地で精霊の記憶を呼び起こす": "أيقظ ذكرى روح في الأرض المقفرة",
            "書庫で精霊の記憶を呼び起こす": "أيقظ ذكرى روح في قبو المعرفة",
            "蟹の沼地で瞑想する": "تأمل في مستنقع السرطانات",
            "プレイヤーにお辞儀する": "انحنِ لتحية لاعب",
            "フレンドとハイタッチをする": "صافح صديقك بلمسة الكف",
            "フレンドとハグをする": "عانق صديقك داخل اللعبة",
            "フレンドと手をつなぐ": "أمسك بيد صديقك",
            "フレンドにギフトを送る": "أرسل هدية إلى صديقك",
            "見知らぬ人とベンチに座る": "اجلس على مقعد مع لاعب لا تعرفه",
            "新たな知り合いを作る": "تعرّف إلى لاعب جديد",
            "他のプレイヤーのエナジーを回復する": "استعد طاقة لاعب آخر",
            "他のプレイヤーにエナジーを回復してもらう": "دع لاعباً آخر يساعدك على استعادة طاقتك",
            "4人で手をつなぐ": "أمسك بأيدي ثلاثة لاعبين آخرين",
            "暗黒竜と対峙する": "واجه التنين المظلم",
            "闇の蟹を５匹気絶させる": "أفقد خمسة من سرطانات الظلام وعيها",
            "蝕む闇を10個溶かす": "أذب عشرة من النباتات المظلمة",
            "光のマンタを蝕む闇から解放する": "حرّر مانتا النور من النباتات المظلمة",
            "キャンドルを精錬する": "اصنع شمعة من الشمع المجموع",
            "マンタの背に乗る": "اركب ظهر مانتا",
            "光のキノコにエナジーを回復してもらう": "استعد طاقتك بمساعدة الفطر المضيء",
            "光のかけらを30個集める": "اجمع 30 قطعة من الشمع",
            "20本のキャンドルに火を灯す": "أشعل 20 شمعة",
            "夢見の町の温泉を訪れる": "زر الينبوع الساخن في قرية الأحلام",
            "草原の洞窟にあるくつろげる横穴を訪れる": "زر المغارة الهادئة داخل كهوف مرج ضوء النهار",
            "楽園の島々に現れた汚染された間欠泉に向かう": "توجه إلى النافورة الحارة الملوثة التي ظهرت في جزر الملاذ",
            "雨林の高台広場にある想いを編む先祖の食卓を訪れる": "زر مائدة الأسلاف في ساحة المرتفعات بالغابة المخفية",
            "捨てられた地の墓所にある焚火を訪れる": "زر موقد النار في مقبرة الأرض المقفرة",
            "懇願する幼子": "الطفل المتوسّل",
            "思いやり深いチェリスト": "عازف التشيلو المتعاطف",
            "星空の下のセッションに参加しましょう": "شارك في جلسة موسيقية تحت النجوم",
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

    def test_seasonal_and_visiting_spirit_names_use_consistent_arabic(self):
        cases = {
            "活発すぎる頑張り屋": "المجتهد مفرط النشاط",
            "物憂げなとぼとぼ歩き": "المتثاقل الكئيب",
            "ぐるぐる回るいたずらっ子": "المشاغب كثير الدوران",
            "風変わりなひとり好き": "المنعزل غريب الأطوار",
            "頼もしい自然保護官": "حارس الطبيعة الموثوق",
            "夜鳥の語り部": "راوي طيور الليل",
            "上機嫌な地質学者": "عالم الجيولوجيا المرح",
            "節制の修行者": "الراهب الزاهد",
            "希望の番人": "حارس الأمل",
            "寂れたオアシスの面影": "أثر الواحة المهجورة",
            "失われし村の記憶": "ذكرى القرية المفقودة",
            "見捨てられた隠れ家の残響": "صدى الملاذ المهجور",
            "忘れ去られた楽園のなごり": "بقايا الجنة المنسية",
            "壁画の精": "روح الجدارية",
            "国王": "الملك",
            "王女": "الأميرة",
            "狩人": "الصياد",
            "薬草採集人": "جامع الأعشاب الطبية",
            "寄り添うお友だち": "الرفيق المساند",
            "心優しき玩具職人": "صانع الألعاب طيب القلب",
            "機知に富む隠とん者": "الناسك واسع الحيلة",
            "厳格なマナティ飼い": "مربّي خراف البحر الصارم",
            "手負いの巡回兵": "الحارس المتجول المصاب",
            "渡りの鐘職人": "صانع الأجراس المهاجر",
            "渡りの蝶々使い": "مروّض الفراشات المهاجر",
            "渡りの鳥の語り部": "راوي الطيور المهاجر",
            "渡りのマンタの語り部": "راوي مانتا المهاجر",
            "渡りの海月の語り部": "راوي قناديل البحر المهاجر",
            "光に染まる挑戦的な表現者": "الفنان المتحدّي المتلوّن بالضوء",
            "光に染まる飛び跳ねる舞踏家": "الراقص القافز المتلوّن بالضوء",
            "光に染まる礼を尽くす祈祷師": "الشامان المهذّب المتلوّن بالضوء",
            "失意の音と舞う幼子": "الطفل الراقص مع الموسيقى الحزين",
            "衣装をまとう紙ふぶき好きのいとこ": "القريب محب قصاصات الورق المتأنق",
            "高貴なぽんぽんする若者": "الشاب المشجّع النبيل",
            "木こりの訴えかける親": "الوالد المناشد الحطّاب",
            "懐かしむ煌きを放つ親": "الوالد المتألّق الحنين",
            "神聖な祖たる賢者": "الجدّ الحكيم المقدّس",
            "孤児": "اليتيم",
            "寄り添うお友だち(マナティ)": "الرفيق المساند (خروف البحر)",
            "駆け出しのピアニスト": "عازف البيانو المبتدئ",
            "駆け出しのチェリスト": "عازف التشيلو المبتدئ",
            "栄光のピアニスト": "عازف البيانو المتألق",
            "栄光のチェリスト": "عازف التشيلو المتألق",
            "光修繕する優勝者": "الفائز مرمم الضوء",
            "光修繕する開拓者": "الرائد مرمم الضوء",
            "光修繕する光採取者": "جامع الضوء مرمم الضوء",
            "光修繕する光学者": "باحث الضوء مرمم الضوء",
            "カーニバルの旋舞家": "راقص الكرنفال الدوّار",
            "カーニバルの旅役者": "المؤدي المتنقل في الكرنفال",
            "カーニバルの曲芸師": "بهلوان الكرنفال",
            "カーニバルの謎解き座長": "مدير فرقة الكرنفال محب الألغاز",
            "老いた漁師": "الصياد المسن",
            "転げまわる幼子": "الطفل المتدحرج",
            "腕っぷし自慢の船乗り": "البحّار المفتخر بقوته",
            "見せびらかしの商人": "التاجر المتباهي",
        }
        for japanese, arabic in cases.items():
            with self.subTest(japanese=japanese):
                protected, replacements = translation._protect_terms(japanese)
                self.assertEqual(list(replacements.values()), [arabic])
                self.assertNotIn(japanese, protected)
                self.assertFalse(translation.contains_japanese(arabic))

    def test_area_event_and_live_service_terms_use_consistent_arabic(self):
        cases = {
            "AURORAの季節": "موسم أورورا",
            "季節のハート": "قلوب موسمية",
            "シーズンハート": "قلب موسمي",
            "ハートのかけら": "شظايا القلوب",
            "祝福": "بركات",
            "舞い戻りの像": "مزار العودة",
            "地図の祭壇": "مذبح الخريطة",
            "静けさの庭": "حديقة السكينة",
            "創造の殿堂": "قاعة الإبداع",
            "さすらいカーニバル": "كرنفال التجوال",
            "渡りの野営地": "مخيّم الهجرة",
            "ならいの大岩": "صخرة العبور",
            "草原連峰": "قمم المرج",
            "ツリーハウス": "بيت الشجرة",
            "風の街道": "مسارات الرياح",
            "天球儀": "الكرة السماوية",
            "夢見の劇場": "مسرح قرية الأحلام",
            "奏の音楽堂": "قاعة الانسجام الموسيقي",
            "隠者の峠": "ممر الناسك الجبلي",
            "真珠の村": "قرية اللؤلؤ",
            "物語の間": "قاعة الحكايات",
            "三日月オアシス": "واحة الهلال",
            "ムーミン谷": "وادي مومين",
            "いにしえの追想": "ذكريات العصور القديمة",
            "天空": "المدار السماوي",
            "夏灯りの日々": "أيام أضواء الصيف",
            "常夏の日々": "أيام الصيف الدائم",
            "陽光の日々": "أيام ضوء الشمس",
            "陽光のなごり": "أيام الاسترخاء الصيفي",
            "月灯りの日々": "أيام ضوء القمر",
            "いたずらな日々": "أيام الشقاوة",
            "分かち合いの日々": "أيام العطاء",
            "聖なる星の日々": "أيام الاحتفال",
            "愛しみの日々": "أيام المحبة",
            "来福の日々": "أيام الحظ السعيد",
            "花笑む日々": "أيام الإزهار",
            "自然の日々": "أيام الطبيعة",
            "虹かける日々": "أيام قوس قزح",
            "彩なす日々": "أيام الألوان",
            "音楽の日々": "أيام الموسيقى",
            "お洒落な日々": "أيام الأناقة",
            "宝探しの日々": "أيام البحث عن الكنز",
            "春めく日々": "أيام الربيع",
            "癒しの日々": "أيام التعافي",
            "再訪団": "مجموعة الأرواح الزائرة",
            "サーバー統合": "دمج الخوادم",
            "サーバー分割": "انقسام الخوادم",
            "パッチノート": "ملاحظات التحديث",
            "原罪": "عين عدن",
            "天空の祭壇": "مذبح المدار السماوي",
        }
        for japanese, arabic in cases.items():
            with self.subTest(japanese=japanese):
                protected, replacements = translation._protect_terms(japanese)
                self.assertEqual(list(replacements.values()), [arabic])
                self.assertNotIn(japanese, protected)
                self.assertFalse(translation.contains_japanese(arabic))

    def test_core_currency_and_light_terms_remain_distinct(self):
        # Community terminology identifies 光のかけら as wax and
        # 光の翼 as Winged Light; the official help article explains
        # the in-game light fragments used to forge candles.
        # https://wikiwiki.jp/sky-jp/用語集/英名
        # https://thatgamecompany.helpshift.com/hc/ja/17-sky-children-of-the-light/faq/780-what-is-daily-light-and-how-does-it-work/
        cases = {
            "光のかけら": "الشمع",
            "光の翼": "أجنحة النور",
            "星のキャンドル": "شموع الصعود",
            "シーズンキャンドル": "شموع موسمية",
            "季節のハート": "قلوب موسمية",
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


class OfficialAnnouncementTranslationTests(unittest.TestCase):
    def test_english_announcement_uses_auto_detected_arabic_translation(self):
        translation._translate_auto_cached.cache_clear()
        with patch.object(translation, "_request_translation_auto", return_value="تحديث جديد للعبة"):
            result = translation.translate_to_ar("A new game update is now available.")
        self.assertEqual(result, "تحديث جديد للعبة")

    def test_empty_official_text_does_not_call_provider(self):
        with patch.object(translation, "_request_translation_auto") as provider:
            self.assertIsNone(translation.translate_to_ar("  "))
            provider.assert_not_called()


class TranslationQualityGuardTests(unittest.TestCase):
    def test_accepts_arabic_translation(self):
        self.assertTrue(translation.validate_arabic_translation(
            "A new season begins", "يبدأ موسم جديد"
        ))

    def test_rejects_empty_or_unchanged_translation(self):
        self.assertFalse(translation.validate_arabic_translation("Hello", ""))
        self.assertFalse(translation.validate_arabic_translation("Hello", "Hello"))

    def test_rejects_translation_without_arabic_letters(self):
        self.assertFalse(translation.validate_arabic_translation("Hello", "123 !!!"))
        self.assertFalse(translation.validate_arabic_translation("Hello", "New season"))

    def test_rejects_residual_japanese_and_protected_tokens(self):
        self.assertFalse(translation.validate_arabic_translation("季節", "الموسم 季節"))
        self.assertFalse(translation.validate_arabic_translation(
            "精霊", "ZXQSKYTERM0000QXZ روح"
        ))

    def test_rejects_control_characters(self):
        self.assertFalse(translation.validate_arabic_translation("Hello", "نص\x00عربي"))

    def test_english_announcement_cache_uses_quality_guard(self):
        translation._translate_auto_cached.cache_clear()
        with patch.object(translation, "_request_translation_auto", return_value="Untranslated text"):
            self.assertIsNone(translation.translate_to_ar("An announcement"))

    def test_japanese_translation_cache_uses_quality_guard(self):
        translation._translate_cached.cache_clear()
        with patch.object(translation, "_request_translation", return_value="Untranslated text"):
            self.assertIsNone(translation.translate_jp_to_ar("未知の文章"))



if __name__ == "__main__":
    unittest.main()
