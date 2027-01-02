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

    def test_get_quests_rejects_any_task_without_a_confirmed_location(self):
        quests_data = {
            "start": "00:00",
            "end": "23:59",
            "quests": [
                {"id": "1", "jp": "task one", "location_jp": "草原 > 鳥の巣"},
                {"id": "2", "jp": "task two", "location_jp": "雨林 > 小川"},
                {"id": "3", "jp": "task three", "location_jp": "峡谷 > 円形劇場"},
                {"id": "4", "jp": "task four"},
            ],
        }
        with patch("sky.hub_links", return_value=[]), patch(
            "sky.fetch", return_value="<html>daily quests</html>"
        ), patch("sky.parse_quests", return_value=quests_data), patch(
            "sky.enrich_quest_locations", side_effect=lambda value: value
        ), patch("sky.translate_quest", return_value={"text": "مهمة", "location": None}):
            quests, source = sky.get_quests(wait=0, force=True)

        self.assertIsNone(quests)
        self.assertEqual(source, "")

    def test_get_quests_accepts_explicit_location_independent_task(self):
        quests_data = {
            "start": "00:00",
            "end": "23:59",
            "quests": [
                {"id": "1", "jp": "task one", "location_jp": "草原 > 鳥の巣"},
                {"id": "2", "jp": "task two", "location_jp": "雨林 > 小川"},
                {"id": "3", "jp": "task three", "location_jp": "峡谷 > 円形劇場"},
                {"id": "4", "jp": "フレンドとハグをする"},
            ],
        }
        def translate(jp):
            return {"text": "مهمة", "location": "أي مكان"} if jp == "フレンドとハグをする" else {
                "text": "مهمة", "location": None
            }
        with patch("sky.hub_links", return_value=[]), patch(
            "sky.fetch", return_value="<html>daily quests</html>"
        ), patch("sky.parse_quests", return_value=quests_data), patch(
            "sky.enrich_quest_locations", side_effect=lambda value: value
        ), patch("sky.translate_quest", side_effect=translate):
            quests, source = sky.get_quests(wait=0, force=True)

        self.assertIs(quests, quests_data)
        self.assertEqual(source, sky.QUEST_URL)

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

    def test_post_mentions_quest_images_without_publishing_source_link(self):
        q = {
            "realm_jp": "草原",
            "quests": [{"id": str(i), "jp": f"task {i}"} for i in range(4)],
        }
        shard = {"none": True}
        translated = {"emoji": "🌟", "text": "مهمة تجريبية", "location": None}
        with patch("sky.translate_quest", return_value=translated):
            post, _ = sky.build_post(q, shard)

        self.assertIn("صور المهام الموثوقة", post)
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
