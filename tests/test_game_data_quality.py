import unittest
from datetime import datetime, timezone, timedelta

from game_data_quality import validate_events, validate_quests, validate_shard


class QuestQualityTests(unittest.TestCase):
    def valid(self):
        return {
            "start": "00:00", "end": "23:59",
            "quests": [{"id": str(i), "jp": f"任務{i}"} for i in range(1, 5)],
        }

    def test_complete_four_unique_quests_pass(self):
        self.assertEqual(validate_quests(self.valid()), [])

    def test_incomplete_duplicate_and_empty_quests_are_rejected(self):
        data = self.valid()
        data["quests"] = data["quests"][:2] + [{"id": "2", "jp": ""}]
        errors = validate_quests(data)
        self.assertTrue(any("غير مكتمل" in item for item in errors))
        self.assertTrue(any("مكررة" in item for item in errors))
        self.assertTrue(any("فارغ" in item for item in errors))

    def test_missing_quest_times_are_rejected(self):
        data = self.valid()
        data["start"] = None
        self.assertTrue(any("بدء" in item for item in validate_quests(data)))


class EventQualityTests(unittest.TestCase):
    def event(self):
        start = datetime(2026, 12, 1, tzinfo=timezone(timedelta(hours=9)))
        return {
            "title_jp": "季節のイベント", "link": "https://9-bit.jp/skygold/123/",
            "start": start, "end": start + timedelta(days=7),
        }

    def test_valid_event_passes(self):
        self.assertEqual(validate_events([self.event()]), [])

    def test_rejects_untrusted_duplicate_and_reversed_event(self):
        first = self.event()
        second = self.event()
        second["link"] = "https://example.com/event"
        second["end"] = second["start"] - timedelta(days=1)
        errors = validate_events([first, second])
        self.assertTrue(any("غير موثوق" in item for item in errors))
        self.assertTrue(any("يسبق" in item for item in errors))

    def test_rejects_duplicate_event_occurrences(self):
        self.assertTrue(any("تكرار الحدث" in item for item in validate_events([self.event(), self.event()])))

    def test_allows_same_guide_link_for_different_occurrences(self):
        first = self.event()
        second = self.event()
        second["start"] += timedelta(days=30)
        second["end"] += timedelta(days=30)
        self.assertEqual(validate_events([first, second]), [])

    def test_rejects_conflicting_titles_for_same_occurrence(self):
        first = self.event()
        second = self.event()
        second["title_jp"] = "別のイベント名"
        self.assertTrue(any("تكرار الحدث" in item for item in validate_events([first, second])))


class ShardQualityTests(unittest.TestCase):
    def valid(self):
        return {
            "found": True, "none": False, "place_jp": "草原 > 洞窟",
            "kind_jp": "赤", "times_jp": ["10:00～13:00"],
        }

    def test_valid_shard_passes(self):
        self.assertEqual(validate_shard(self.valid()), [])

    def test_confirmed_no_shard_is_valid(self):
        self.assertEqual(validate_shard({"found": True, "none": True}), [])

    def test_rejects_unknown_or_incomplete_shard(self):
        data = self.valid()
        data.update({"place_jp": "", "kind_jp": "unknown", "times_jp": []})
        errors = validate_shard(data)
        self.assertTrue(any("موقع" in item for item in errors))
        self.assertTrue(any("نوع" in item for item in errors))
        self.assertTrue(any("فارغة" in item for item in errors))

    def test_rejects_unconfirmed_shard(self):
        self.assertTrue(validate_shard({"none": False}))


if __name__ == "__main__":
    unittest.main()
