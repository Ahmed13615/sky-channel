import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sky


class DailyPublicationLimitTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_file = Path(self.temp_dir.name) / "daily_posts.json"
        self.state_patch = patch.object(sky, "DAILY_STATE", self.state_file)
        self.state_patch.start()

    def tearDown(self):
        self.state_patch.stop()
        self.temp_dir.cleanup()

    def test_allows_at_most_three_distinct_daily_posts(self):
        day = "2026-12-28"
        self.assertTrue(sky.can_publish_daily(day, "tasks"))
        sky.mark_daily_published(day, "tasks")
        self.assertTrue(sky.can_publish_daily(day, "events"))
        sky.mark_daily_published(day, "events")
        self.assertTrue(sky.can_publish_daily(day, "news"))
        sky.mark_daily_published(day, "news")
        self.assertEqual(len(sky.daily_posts(day)), 3)
        self.assertEqual(sky.daily_message_count(day), 3)
        self.assertFalse(sky.can_publish_daily(day, "extra"))
        self.assertFalse(sky.can_publish_daily(day, "tasks"))

    def test_does_not_count_same_slot_twice(self):
        day = "2026-12-28"
        sky.mark_daily_published(day, "tasks")
        sky.mark_daily_published(day, "tasks")
        self.assertEqual(sky.daily_posts(day), ["tasks"])
        self.assertEqual(sky.daily_message_count(day), 1)

    def test_companion_photo_is_skipped_when_only_one_daily_slot_remains(self):
        day = "2026-12-28"
        self.assertTrue(sky.can_publish_companion_photo(day))
        sky.mark_daily_published(day, "events")
        self.assertTrue(sky.can_publish_companion_photo(day))
        sky.mark_daily_published(day, "news")
        self.assertFalse(sky.can_publish_companion_photo(day))


    def test_message_ids_are_saved_for_auditing(self):
        day = "2026-12-28"
        sky.mark_daily_published(day, "tasks", 12345)
        sky.mark_daily_published(day, "events", "12346")
        import json
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(state["published"], ["tasks", "events"])
        self.assertEqual(state["message_ids"], {"tasks": "12345", "events": "12346"})
        self.assertEqual(state["message_count"], 2)

    def test_optional_shard_photo_is_recorded_atomically_with_text(self):
        import json
        day = "2026-12-28"
        sky.mark_daily_published(day, "tasks", 100, extra_message_id=101)
        self.assertEqual(sky.daily_message_count(day), 2)
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(state["message_ids"], {"tasks": "100"})
        self.assertEqual(state["extra_message_ids"], ["101"])
        self.assertEqual(state["message_count"], 2)
        self.assertTrue(sky.can_publish_daily(day, "events"))
        sky.mark_daily_published(day, "events", 102)
        self.assertEqual(sky.daily_message_count(day), 3)
        self.assertFalse(sky.can_publish_daily(day, "news"))

    def test_recording_same_extra_message_id_twice_does_not_increment_count(self):
        day = "2026-12-28"
        sky.mark_daily_published(day, "tasks", 100, extra_message_id=101)
        sky.mark_daily_published(day, "tasks", 100, extra_message_id=101)
        self.assertEqual(sky.daily_message_count(day), 2)

    def test_atomic_post_and_photo_record_cannot_exceed_daily_cap(self):
        import json
        day = "2026-12-28"
        sky.mark_daily_published(day, "events", 200)
        sky.mark_daily_published(day, "news", 201)
        with self.assertRaises(RuntimeError):
            sky.mark_daily_published(day, "tasks", 202, extra_message_id=203)
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(state["published"], ["events", "news"])
        self.assertEqual(state["message_count"], 2)

    def test_legacy_daily_state_uses_published_slots_as_message_count(self):
        import json
        day = "2026-12-28"
        self.state_file.write_text(json.dumps({
            "day": day, "published": ["tasks", "events"],
            "message_ids": {"tasks": "1", "events": "2"},
        }), encoding="utf-8")
        self.assertEqual(sky.daily_message_count(day), 2)
        self.assertTrue(sky.can_publish_daily(day, "news"))

    def test_new_day_starts_with_empty_daily_count(self):
        sky.mark_daily_published("2026-12-27", "tasks")
        self.assertEqual(sky.daily_posts("2026-12-28"), [])
        self.assertTrue(sky.can_publish_daily("2026-12-28", "tasks"))

    def test_manual_slot_maps_only_to_its_publication_hour(self):
        self.assertEqual(sky.manual_slot_hour("tasks"), 12)
        self.assertEqual(sky.manual_slot_hour("events"), 17)
        self.assertEqual(sky.manual_slot_hour("news"), 21)

    def test_no_manual_slot_keeps_normal_schedule(self):
        self.assertIsNone(sky.manual_slot_hour(None))
        self.assertIsNone(sky.manual_slot_hour(""))

    def test_scheduled_slot_catches_up_within_each_publication_window(self):
        for hour in range(12, 17):
            with self.subTest(hour=hour):
                self.assertEqual(sky.scheduled_slot_hour(hour), 12)
        for hour in range(17, 21):
            with self.subTest(hour=hour):
                self.assertEqual(sky.scheduled_slot_hour(hour), 17)
        for hour in range(21, 24):
            with self.subTest(hour=hour):
                self.assertEqual(sky.scheduled_slot_hour(hour), 21)

    def test_scheduled_slot_is_inactive_outside_publication_windows(self):
        for hour in list(range(0, 12)):
            with self.subTest(hour=hour):
                self.assertIsNone(sky.scheduled_slot_hour(hour))

    def test_task_sources_are_only_needed_in_task_publication_slot(self):
        self.assertTrue(sky.should_process_tasks(12, False, False, True))
        self.assertFalse(sky.should_process_tasks(17, False, False, True))
        self.assertFalse(sky.should_process_tasks(21, False, False, True))

    def test_task_sources_are_skipped_when_task_post_is_already_done_or_blocked(self):
        self.assertFalse(sky.should_process_tasks(12, True, False, True))
        self.assertFalse(sky.should_process_tasks(12, False, True, True))
        self.assertFalse(sky.should_process_tasks(12, False, False, False))

    def test_manual_slot_still_respects_daily_cap_and_duplicate_protection(self):
        day = "2026-12-28"
        sky.mark_daily_published(day, "tasks")
        self.assertFalse(sky.can_publish_daily(day, "tasks"))
        self.assertTrue(sky.can_publish_daily(day, "events"))
        sky.mark_daily_published(day, "events")
        sky.mark_daily_published(day, "news")
        self.assertFalse(sky.can_publish_daily(day, "extra"))
        self.assertEqual(len(sky.daily_posts(day)), 3)


if __name__ == "__main__":
    unittest.main()
