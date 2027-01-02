import unittest
from unittest.mock import patch

import sky


class DailyQuestLocationTests(unittest.TestCase):
    def test_parse_explicit_area_from_guide_table(self):
        page = """
        <table><tr><th>発生エリア</th><td>草原 > 鳥の巣</td></tr></table>
        """
        self.assertEqual(sky.parse_quest_location(page), "草原 > 鳥の巣")

    def test_parse_explicit_area_from_definition_list(self):
        page = "<dl><dt>場所</dt><dd>雨林 > 地下洞窟</dd></dl>"
        self.assertEqual(sky.parse_quest_location(page), "雨林 > 地下洞窟")

    def test_unknown_or_generic_area_is_not_reported(self):
        for value in ("不明", "全域", "各地", "なし"):
            page = f"<table><tr><th>場所</th><td>{value}</td></tr></table>"
            self.assertIsNone(sky.parse_quest_location(page))

    def test_ignores_compound_location_labels_from_shared_guide_tables(self):
        # A quest guide can include a directory of spirits and their locations.
        # Its "guide spirit location" column is not the location of the quest.
        page = """
        <table>
          <tr><th>案内人のいる場所</th><td>雨林 > 小川</td></tr>
        </table>
        """
        self.assertIsNone(sky.parse_quest_location(page))

    def test_known_quest_titles_supply_only_their_explicit_area(self):
        with patch("sky.tr", return_value="مهمة"):
            self.assertEqual(
                sky.translate_quest("雨林で虹のキャンドルを見つける")["location"],
                "الغابة المخفية",
            )
            self.assertEqual(
                sky.translate_quest("雨林を訪れしばしの間若木を愛でる")["location"],
                "الغابة المخفية",
            )
            self.assertEqual(
                sky.translate_quest("フレンドとハグをする")["location"],
                "أي مكان",
            )
            self.assertEqual(
                sky.translate_quest("蝕む闇を10個溶かす")["location"],
                "أي منطقة",
            )

    def test_enrich_quest_locations_keeps_only_confirmed_source_data(self):
        quests = {"quests": [
            {"id": "123", "jp": "quest one"},
            {"id": "456", "jp": "quest two"},
        ]}
        with patch("sky.fetch", side_effect=[
            "<table><tr><th>エリア</th><td>峡谷 > 円形劇場</td></tr></table>",
            "<html><p>No location details</p></html>",
        ]) as mocked:
            result = sky.enrich_quest_locations(quests)

        self.assertEqual(result["quests"][0]["location_jp"], "峡谷 > 円形劇場")
        self.assertEqual(result["quests"][0]["location_url"], "https://9-bit.jp/skygold/123/")
        self.assertNotIn("location_jp", result["quests"][1])
        self.assertEqual(mocked.call_count, 2)

    def test_get_quests_does_not_use_saved_data_when_sources_fail(self):
        with patch("sky.hub_links", return_value=[]), patch(
            "sky.fetch", side_effect=RuntimeError("source unavailable")
        ), patch("sky.time.time", return_value=100):
            quests, source = sky.get_quests(wait=0)

        self.assertIsNone(quests)
        self.assertEqual(source, "")

    def test_post_does_not_replace_missing_location_with_general_realm(self):
        q = {
            "realm_jp": "草原",
            "quests": [
                {"id": "1", "jp": "task", "location_jp": "草原 > 鳥の巣"},
                {"id": "2", "jp": "task"},
                {"id": "3", "jp": "task"},
                {"id": "4", "jp": "task"},
            ],
        }
        shard = {"none": True}
        translated = {"emoji": "🌟", "text": "مهمة تجريبية", "location": None}
        with patch("sky.translate_quest", return_value=translated), patch(
            "sky.area_ar", side_effect=lambda value: "المرج > عش الطيور"
        ):
            post, _ = sky.build_post(q, shard)

        self.assertIn("الموقع: المرج > عش الطيور", post)
        self.assertIn("الموقع: غير محدد في المصدر", post)

    def test_today_vault_quests_have_precise_locations_and_steps(self):
        with patch("sky.tr", side_effect=[
            "أشعل 20 شمعة",
            "جمع الأضواء الأرجوانية",
            "استحضار ذكريات الجد الحكيم مع قبو المعرفة",
            "انحنِ لتحية لاعب",
        ]):
            quests = [
                sky.translate_quest("20本のキャンドルに火を灯す"),
                sky.translate_quest("紫色の光を集める"),
                sky.translate_quest("祖たる賢者の記憶を呼び起こす"),
                sky.translate_quest("プレイヤーにお辞儀をする"),
            ]

        self.assertEqual(quests[0]["location"], "أي مكان في المملكة")
        self.assertEqual(quests[1]["location"], "قبو المعرفة > الأرشيف خلف الباب ذي اللاعبين")
        self.assertIn("المنصة اليمنى", quests[1]["details"])
        self.assertEqual(quests[2]["location"], "قبو المعرفة > الأرشيف خلف الباب ذي اللاعبين")
        self.assertIn("الجد الحكيم", quests[2]["details"])
        self.assertEqual(quests[3]["location"], "أي مكان في المملكة")

    def test_post_template_shows_per_quest_locations_and_hides_unavailable_image_placeholder(self):
        q = {
            "realm_jp": "書庫",
            "quests": [{"id": str(i), "jp": f"task {i}"} for i in range(4)],
        }
        shard = {"none": True}
        translated = {
            "emoji": "🌟", "text": "مهمة تجريبية",
            "location": "قبو المعرفة > الأرشيف",
            "details": "اتجه إلى الباب على يمين المدخل.",
        }
        with patch("sky.translate_quest", return_value=translated):
            post, _ = sky.build_post(q, shard)

        self.assertIn("العالم الأساسي في دليل اليوم: قبو المعرفة", post)
        self.assertIn("الموقع: قبو المعرفة > الأرشيف", post)
        self.assertIn("طريقة الوصول: اتجه إلى الباب على يمين المدخل.", post)
        self.assertNotIn("صور المهام الموثوقة", post)
        self.assertNotIn(sky.DAILY_QUEST_GUIDE_URL, post)
        self.assertNotRegex(post, r"https?://")

    def test_post_keeps_publishing_when_quest_translation_is_unavailable(self):
        q = {
            "realm_jp": "草原",
            "quests": [
                {"id": "123", "jp": "未翻訳の任務"},
                {"id": "2", "jp": "task two"},
                {"id": "3", "jp": "task three"},
                {"id": "4", "jp": "task four"},
            ],
        }
        shard = {"none": True}
        translated = {
            "emoji": "🌟",
            "text": "تعذّرت الترجمة",
            "matched": False,
            "unknown": "未翻訳の任務",
        }
        with patch("sky.translate_quest", side_effect=[
            translated,
            {"emoji": "🌟", "text": "مهمة ثانية"},
            {"emoji": "🌟", "text": "مهمة ثالثة"},
            {"emoji": "🌟", "text": "مهمة رابعة"},
        ]), patch("sky.realm_ar", return_value="مرج ضوء النهار"):
            post, missing = sky.build_post(q, shard)

        self.assertEqual(missing, ["未翻訳の任務"])
        self.assertIn("تعذّرت الترجمة", post)
        self.assertNotIn("https://9-bit.jp/skygold/123/", post)
        self.assertNotIn("未翻訳の任務", post)


if __name__ == "__main__":
    unittest.main()
