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

    def test_unlimited_distinct_daily_posts(self):
        day = "2026-12-28"
        for index in range(25):
            slot = f"post-{index}"
            self.assertTrue(sky.can_publish_daily(day, slot))
            sky.mark_daily_published(day, slot, index + 1)
        self.assertEqual(len(sky.daily_posts(day)), 25)
        self.assertEqual(sky.daily_message_count(day), 25)

    def test_same_slot_is_never_published_twice(self):
        day = "2026-12-28"
        self.assertTrue(sky.can_publish_daily(day, "tasks"))
        sky.mark_daily_published(day, "tasks", 12345)
        self.assertFalse(sky.can_publish_daily(day, "tasks"))
        self.assertEqual(sky.daily_message_count(day), 1)

    def test_companion_photo_has_no_daily_quota(self):
        self.assertTrue(sky.can_publish_companion_photo("2026-12-28"))
        for index in range(10):
            sky.mark_daily_published("2026-12-28", f"post-{index}", index + 1)
        self.assertTrue(sky.can_publish_companion_photo("2026-12-28"))

    def test_message_ids_are_saved_for_auditing(self):
        import json
        day = "2026-12-28"
        sky.mark_daily_published(day, "tasks", 12345, extra_message_id=12346)
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(state["published"], ["tasks"])
        self.assertEqual(state["message_ids"], {"tasks": "12345"})
        self.assertEqual(state["extra_message_ids"], ["12346"])
        self.assertEqual(state["message_count"], 2)

    def test_new_day_starts_with_empty_daily_count(self):
        sky.mark_daily_published("2026-12-27", "tasks", 1)
        self.assertEqual(sky.daily_posts("2026-12-28"), [])
        self.assertEqual(sky.daily_message_count("2026-12-28"), 0)

    def test_scheduled_slot_is_available_at_any_hour(self):
        for hour in range(24):
            with self.subTest(hour=hour):
                self.assertEqual(sky.scheduled_slot_hour(hour), 12)

    def test_tasks_can_publish_at_any_hour_except_before_reset_or_if_already_sent(self):
        for hour in range(24):
            with self.subTest(hour=hour):
                self.assertTrue(sky.should_process_tasks(12, False, False, True))
        self.assertFalse(sky.should_process_tasks(12, True, False, True))
        self.assertFalse(sky.should_process_tasks(12, False, True, True))
        self.assertFalse(sky.should_process_tasks(12, False, False, False))


class TelegramRetryTests(unittest.TestCase):
    def test_retries_transient_failure_up_to_success(self):
        responses = [
            {"ok": False, "error_code": 500, "description": "temporary"},
            {"ok": False, "error_code": 429, "parameters": {"retry_after": 0}},
            {"ok": True, "result": {"message_id": 7}},
        ]
        sender = unittest.mock.Mock(side_effect=responses)
        with patch.object(sky.time, "sleep"):
            result = sky._telegram_send_with_retry(sender, "payload")
        self.assertTrue(sky.tg_message_ok(result))
        self.assertEqual(sender.call_count, 3)

    def test_stops_after_five_attempts(self):
        sender = unittest.mock.Mock(return_value={"ok": False, "error_code": 500})
        with patch.object(sky.time, "sleep"):
            result = sky._telegram_send_with_retry(sender, "payload")
        self.assertFalse(sky.tg_message_ok(result))
        self.assertEqual(sender.call_count, 5)

    def test_does_not_retry_permanent_errors(self):
        sender = unittest.mock.Mock(return_value={"ok": False, "error_code": 400})
        result = sky._telegram_send_with_retry(sender, "payload")
        self.assertFalse(sky.tg_message_ok(result))
        self.assertEqual(sender.call_count, 1)


if __name__ == "__main__":
    unittest.main()
