import json
import tempfile
import unittest
from pathlib import Path

import ops_health


class RepositoryAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "state").mkdir()
        (self.root / "data").mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def write_json(self, relative, value):
        path = self.root / relative
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def write_valid_fixture(self):
        self.write_json("state/daily_posts.json", {
            "day": "2026-12-31", "published": ["tasks"],
            "message_ids": {"tasks": "156"}, "message_count": 2,
            "extra_message_ids": ["157"],
        })
        self.write_json("state/news.json", {"seen": ["https://9-bit.jp/a"]})
        self.write_json("state/events.json", {"posted": ["https://9-bit.jp/a|2026-12-31"]})
        self.write_json("state/published.json", {
            "day": "2026-12-31", "slot": "tasks", "message_id": 156,
            "quest_photo_message_id": None, "shard_photo_message_id": 157,
        })
        self.write_json("data/shard_locations.json", {"locations": [{
            "id": "valley_rink", "kind": "black", "match": ["スケートリンク"],
            "route": ["اتجه إلى الحلبة"], "image_page": "https://9-bit.jp/skygold/23856/",
        }]})

    def test_valid_repository_state_passes_without_mutating_files(self):
        self.write_valid_fixture()
        before = {p: p.read_bytes() for p in self.root.rglob("*.json")}
        result = ops_health.audit(self.root)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*.json")})

    def test_duplicate_publication_ids_are_rejected(self):
        self.write_valid_fixture()
        self.write_json("state/daily_posts.json", {
            "day": "2026-12-31", "published": ["tasks", "tasks"],
            "message_ids": {"tasks": "156"}, "message_count": 2,
        })
        result = ops_health.audit(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("مكررة" in item for item in result["errors"]))

    def test_unlimited_daily_count_is_accepted_when_slots_are_valid(self):
        self.write_valid_fixture()
        self.write_json("state/daily_posts.json", {
            "day": "2026-12-31",
            "published": ["tasks", "events", "news"],
            "message_ids": {"tasks": "1", "events": "2", "news": "3"},
            "message_count": 9,
            "extra_message_ids": ["4", "5", "6", "7", "8", "9"],
        })
        result = ops_health.audit(self.root)
        self.assertTrue(result["ok"], result["errors"])

    def test_unknown_slot_and_invalid_daily_count_are_rejected(self):
        self.write_valid_fixture()
        self.write_json("state/daily_posts.json", {
            "day": "2026-12-31", "published": ["unknown"],
            "message_ids": {}, "message_count": -1,
        })
        result = ops_health.audit(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("غير معروفة" in item for item in result["errors"]))
        self.assertTrue(any("message_count" in item for item in result["errors"]))

    def test_shard_library_rejects_external_image_page(self):
        self.write_valid_fixture()
        self.write_json("data/shard_locations.json", {"locations": [{
            "id": "unsafe", "kind": "red", "match": ["洞窟"],
            "route": ["اذهب إلى الكهف"], "image_page": "https://example.com/fake",
        }]})
        result = ops_health.audit(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("خارج نطاق" in item for item in result["errors"]))

    def test_missing_state_file_is_reported(self):
        result = ops_health.audit(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("غير موجود" in item for item in result["errors"]))


if __name__ == "__main__":
    unittest.main()
