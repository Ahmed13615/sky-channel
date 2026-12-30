import unittest
from unittest.mock import patch

import sky


class ShardGuidanceTests(unittest.TestCase):
    def test_parse_shards_keeps_area_guide_link(self):
        page = """
        <h3>今日の『闇の破片』の場所と報酬</h3>
        <table>
          <tr><td>場所</td><td>峡谷 > <a href="https://9-bit.jp/skygold/23877/">スケートリンク</a></td></tr>
          <tr><td>種類</td><td>黒</td></tr>
          <tr><td>報酬</td><td>通常キャンドル</td></tr>
        </table>
        <h3>今日の『闇の破片』の落ちる時間</h3>
        <table><tr><td>1回目</td><td>19:00～22:50</td></tr></table>
        """
        parsed = sky.parse_shards(page)
        self.assertEqual(parsed["place_url"], "https://9-bit.jp/skygold/23877/")
        self.assertIn("スケートリンク", parsed["place_jp"])

    def test_route_parser_extracts_only_specific_directions(self):
        page = """
        <p>普通の説明文。</p>
        <p>▲峡谷エリアに入ったら、スケートリンクが見えるまで斜面を滑り降りていきます</p>
        <p>▲スケートリンクに着いたら奥の方まで進み、陸レース入口の前へ向かいます</p>
        """
        self.assertEqual(len(sky.parse_shard_route(page)), 2)

    def test_black_shard_reward_is_a_range_not_a_false_exact_value(self):
        self.assertIn("1–2", sky.shard_reward_text({
            "kind_jp": "黒", "place_jp": "峡谷 > スケートリンク"
        }))
        self.assertIn("عادية", sky.shard_reward_text({
            "kind_jp": "黒", "place_jp": "峡谷 > スケートリンク"
        }))

    def test_red_shard_reward_uses_area_value(self):
        self.assertEqual(sky.shard_reward_text({
            "kind_jp": "赤", "place_jp": "峡谷 > 夢見の町"
        }), "2.5 شمعة نجمة")
        self.assertEqual(sky.shard_reward_text({
            "kind_jp": "赤", "place_jp": "草原 > 洞窟"
        }), "2 شمعة نجمة")


    def test_missing_shard_location_is_not_replaced_with_generic_realm_and_steps_are_numbered(self):
        q = {
            "realm_jp": "草原",
            "quests": [{"jp": "task", "id": str(i)} for i in range(4)],
        }
        shard = {
            "none": False,
            "place_jp": None,
            "kind_jp": "黒",
            "times_jp": [],
            "route_jp": [],
        }
        translated = {"emoji": "🌟", "text": "مهمة تجريبية"}
        with patch("sky.translate_quest", return_value=translated), patch(
            "sky.realm_ar", return_value="مرج ضوء النهار"
        ):
            post, _ = sky.build_post(q, shard)

        self.assertIn("الخريطة: غير محدد في المصدر", post)
        self.assertNotIn("الخريطة: عالم سكاي", post)
        self.assertIn("3. الموقع المحدد: غير محدد في المصدر", post)
        self.assertIn("4. احرق النباتات المظلمة", post)
        self.assertNotIn("3. احرق النباتات المظلمة", post)

    def test_unknown_red_area_does_not_claim_an_exact_reward(self):
        self.assertIn("غير مؤكد", sky.shard_reward_text({
            "kind_jp": "赤", "place_jp": "مكان غير معروف"
        }))



    def test_curated_library_matches_exact_area_and_shard_color(self):
        shard = sky.enrich_shard_library({
            "place_jp": "峡谷 > スケートリンク",
            "kind_jp": "黒",
        })
        self.assertEqual(shard["library_location"]["id"], "valley_rink")
        self.assertGreaterEqual(len(shard["route_ar"]), 2)
        self.assertEqual(shard["image_page"], "https://9-bit.jp/skygold/23856/")

    def test_curated_library_disambiguates_vault_variants_by_color(self):
        black = sky.enrich_shard_library({
            "place_jp": "書庫 > 星月夜の砂漠",
            "kind_jp": "黒",
        })
        red = sky.enrich_shard_library({
            "place_jp": "書庫 > 星月夜の砂漠",
            "kind_jp": "赤",
        })
        self.assertEqual(black["library_location"]["id"], "vault_desert_rose")
        self.assertEqual(red["library_location"]["id"], "vault_desert_ship")

    def test_extract_page_image_url_supports_both_meta_attribute_orders(self):
        self.assertEqual(
            sky.extract_page_image_url(
                '<meta property="og:image" content="https://img.example/shard.jpg">'
            ),
            "https://img.example/shard.jpg",
        )
        self.assertEqual(
            sky.extract_page_image_url(
                '<meta content="https://img.example/shard2.jpg" property="og:image">'
            ),
            "https://img.example/shard2.jpg",
        )

if __name__ == "__main__":
    unittest.main()
