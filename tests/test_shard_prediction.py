import unittest
from datetime import date, datetime

import shard_prediction as prediction


class ShardPredictionTests(unittest.TestCase):
    def test_schedule_uses_los_angeles_calendar_date(self):
        result = prediction.calculate_shard(date(2026, 12, 30))
        self.assertEqual(result["map_id"], "vault.starlight")
        self.assertEqual(result["kind_jp"], "黒")
        self.assertFalse(result["none"])
        self.assertEqual(len(result["times_jp"]), 3)

    def test_daily_override_changes_color_realm_group_and_map(self):
        result = prediction.calculate_shard(
            date(2026, 12, 30),
            {"isRed": True, "realm": 0, "group": 2, "map": "prairie.cave"},
        )
        self.assertEqual(result["map_id"], "prairie.cave")
        self.assertEqual(result["kind_jp"], "赤")
        self.assertEqual(result["realm_ar"], "مرج ضوء النهار")
        self.assertEqual(result["reward_ac"], 2.0)
        self.assertEqual(len(result["times_jp"]), 4)

    def test_override_can_disable_shard_for_the_day(self):
        result = prediction.calculate_shard(
            date(2026, 12, 30), {"hasShard": False}
        )
        self.assertTrue(result["none"])
        self.assertEqual(result["times_jp"], [])

    def test_remote_config_reads_override_for_la_date(self):
        now = datetime(2026, 12, 30, 12, 0, tzinfo=prediction.LA)
        config = {
            "id": "fixture-1",
            "dailiesMap": {
                "2026-12-30": {
                    "override": {"isRed": True, "realm": 0, "group": 2, "map": "prairie.cave"}
                }
            },
        }
        result = prediction.get_daily_shard(now=now, config=config)
        self.assertEqual(result["map_id"], "prairie.cave")
        self.assertEqual(result["remote_config_id"], "fixture-1")

    def test_upstream_warning_fails_closed(self):
        now = datetime(2026, 12, 30, 12, 0, tzinfo=prediction.LA)
        for warning in ("bugged", "changed", "disabled"):
            with self.subTest(warning=warning):
                with self.assertRaisesRegex(RuntimeError, "upstream warning"):
                    prediction.get_daily_shard(
                        now=now,
                        config={"dailiesMap": {}, "warning": warning},
                    )

    def test_variation_selects_existing_map_variant(self):
        now = datetime(2026, 12, 30, 12, 0, tzinfo=prediction.LA)
        config = {"dailiesMap": {"2026-12-30": {"variation": 2}}}
        result = prediction.get_daily_shard(now=now, config=config)
        self.assertEqual(result["map_id"], "vault.starlight")
        self.assertEqual(
            result["variation_image_url"],
            "https://raw.githubusercontent.com/PlutoyDev/sky-shards/production/public/infographics/map_varient_clement/vault.starlight.2.webp",
        )

    def test_variation_outside_map_variant_count_uses_no_variant_image(self):
        self.assertIsNone(prediction.variation_map_url("vault.starlight", 3))
        self.assertIsNone(prediction.variation_map_url("prairie.cave", 0))
        self.assertIsNone(prediction.variation_map_url("vault.starlight", None))
    def test_invalid_remote_override_fails_closed(self):
        with self.assertRaises(ValueError):
            prediction.get_daily_shard(
                now=datetime(2026, 12, 30, 12, 0, tzinfo=prediction.LA),
                config={"dailiesMap": {"2026-12-30": {"override": {"realm": 8}}}},
            )

    def test_fall_dst_transition_uses_absolute_hour_offsets(self):
        result = prediction.calculate_shard(date(2026, 11, 1))
        # On the LA fall-back Sunday, the first eruption window lands at 01:48 PST.
        self.assertEqual(result["times_jp"][0], "18:48～21:40")

    def test_unknown_map_override_is_rejected(self):
        with self.assertRaises(ValueError):
            prediction.calculate_shard(
                date(2026, 12, 30), {"map": "made.up.map"}
            )


if __name__ == "__main__":
    unittest.main()
