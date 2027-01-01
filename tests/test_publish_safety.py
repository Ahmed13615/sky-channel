import json
import tempfile
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from io import BytesIO

import sky


class StatePersistenceTests(unittest.TestCase):
    def test_save_state_writes_valid_json_and_leaves_no_temp_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "state.json"
            expected = {"day": "2026-12-30", "published": ["tasks"]}
            sky.save_state(path, expected)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), expected)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_corrupt_state_fails_closed_instead_of_resetting_history(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            path.write_text("{broken", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "ملف الحالة تالف"):
                sky.load_state(path)

    def test_daily_state_rejects_invalid_published_list(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "daily.json"
            sky.DAILY_STATE = path
            path.write_text(json.dumps({
                "day": "2026-12-30", "published": "tasks"
            }), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "حقل published في ملف الحالة غير صالح"):
                sky.daily_posts("2026-12-30")


    def test_daily_state_rejects_duplicate_slots(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "daily.json"
            sky.DAILY_STATE = path
            path.write_text(json.dumps({
                "day": "2026-12-30", "published": ["tasks", "tasks"]
            }), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "حقل published"):
                sky.daily_posts("2026-12-30")

    def test_mark_daily_published_rejects_invalid_message_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "daily.json"
            sky.DAILY_STATE = path
            path.write_text(json.dumps({
                "day": "2026-12-30", "published": ["tasks"],
                "message_ids": ["not", "a", "mapping"]
            }), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "معرّفات الرسائل اليومية"):
                sky.mark_daily_published("2026-12-30", "events", 42)

    def test_mark_daily_published_allows_more_than_three_distinct_posts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "daily.json"
            sky.DAILY_STATE = path
            path.write_text(json.dumps({
                "day": "2026-12-30",
                "published": ["tasks", "events", "news"],
                "message_ids": {}
            }), encoding="utf-8")
            sky.mark_daily_published("2026-12-30", "extra", 43)
            self.assertEqual(sky.daily_message_count("2026-12-30"), 4)
            self.assertIn("extra", sky.daily_posts("2026-12-30"))


class TelegramDeliveryTests(unittest.TestCase):
    @patch("sky.urllib.request.urlopen")
    def test_send_message_uses_plain_text_without_markdown(self, urlopen):
        response = BytesIO(b'{"ok":true,"result":{"message_id":12}}')
        urlopen.return_value = response

        result = sky.tg_send("نص فيه _رموز_ و [أقواس]", "token", "@channel")

        self.assertTrue(sky.tg_message_ok(result))
        request = urlopen.call_args.args[0]
        self.assertNotIn(b"parse_mode", request.data)
        self.assertIn(b"text=", request.data)

    @patch("sky.urllib.request.urlopen")
    def test_http_error_returns_telegram_error_payload(self, urlopen):
        headers = Message()
        error = urllib.error.HTTPError(
            "https://api.telegram.org/botTOKEN/sendMessage",
            400, "Bad Request", headers,
            BytesIO(b'{"ok":false,"description":"Bad Request: chat not found"}')
        )
        urlopen.side_effect = error

        result = sky.tg_send("test", "token", "@missing")

        self.assertFalse(sky.tg_message_ok(result))
        self.assertEqual(result["error_code"], 400)
        self.assertIn("chat not found", result["description"])

    @patch("sky.urllib.request.urlopen")
    def test_oversized_message_is_rejected_before_network_request(self, urlopen):
        with self.assertRaises(ValueError):
            sky.tg_send("ا" * 4097, "token", "@channel")
        urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
