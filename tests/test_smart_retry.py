import io
import unittest
import urllib.error
from email.message import Message
from unittest.mock import patch

import sky
from source_health import SourceHealthMonitor


class SmartFetchRetryTests(unittest.TestCase):
    def setUp(self):
        self.original_monitor = sky.SOURCE_HEALTH
        sky.SOURCE_HEALTH = SourceHealthMonitor()

    def tearDown(self):
        sky.SOURCE_HEALTH = self.original_monitor

    @staticmethod
    def response(body=b"ok"):
        return io.BytesIO(body)

    @staticmethod
    def http_error(code, headers=None):
        message = Message()
        for key, value in (headers or {}).items():
            message[key] = value
        return urllib.error.HTTPError(
            "https://retry.example/data", code, "response error", message, None
        )

    def test_retries_temporary_url_error_then_recovers(self):
        with patch.object(
            sky.urllib.request, "urlopen",
            side_effect=[urllib.error.URLError("temporary"), self.response()],
        ) as request, patch.object(sky.time, "sleep") as sleep, patch.object(
            sky.random, "uniform", return_value=0.1
        ):
            self.assertEqual(sky.fetch("https://retry.example/data", tries=2), "ok")

        self.assertEqual(request.call_count, 2)
        sleep.assert_called_once_with(1.1)
        stats = sky.SOURCE_HEALTH.snapshot()["retry.example"]
        self.assertEqual((stats["attempts"], stats["failures"], stats["successes"]), (2, 1, 1))

    def test_retries_http_429_and_honors_retry_after(self):
        with patch.object(
            sky.urllib.request, "urlopen",
            side_effect=[self.http_error(429, {"Retry-After": "3"}), self.response()],
        ) as request, patch.object(sky.time, "sleep") as sleep:
            self.assertEqual(sky.fetch("https://retry.example/data", tries=2), "ok")

        self.assertEqual(request.call_count, 2)
        sleep.assert_called_once_with(3.0)

    def test_retries_server_error(self):
        with patch.object(
            sky.urllib.request, "urlopen",
            side_effect=[self.http_error(503), self.response()],
        ) as request, patch.object(sky.time, "sleep"), patch.object(
            sky.random, "uniform", return_value=0.0
        ):
            self.assertEqual(sky.fetch("https://retry.example/data", tries=2), "ok")
        self.assertEqual(request.call_count, 2)

    def test_does_not_retry_permanent_http_404(self):
        with patch.object(
            sky.urllib.request, "urlopen", side_effect=self.http_error(404)
        ) as request, patch.object(sky.time, "sleep") as sleep:
            with self.assertRaisesRegex(RuntimeError, "تعذّر جلب"):
                sky.fetch("https://retry.example/data", tries=4)

        request.assert_called_once()
        sleep.assert_not_called()
        stats = sky.SOURCE_HEALTH.snapshot()["retry.example"]
        self.assertEqual(stats["attempts"], 1)
        self.assertEqual(stats["last_error"], "HTTPError")

    def test_does_not_retry_invalid_request(self):
        with patch.object(
            sky.urllib.request, "urlopen", side_effect=ValueError("unknown url type")
        ) as request, patch.object(sky.time, "sleep") as sleep:
            with self.assertRaisesRegex(ValueError, "unknown url type"):
                sky.fetch("not a valid URL", tries=3)

        request.assert_not_called()
        sleep.assert_not_called()

    def test_retry_attempts_and_total_wait_are_bounded(self):
        failures = [urllib.error.URLError("offline") for _ in range(8)]
        with patch.object(
            sky.urllib.request, "urlopen", side_effect=failures
        ) as request, patch.object(sky.time, "sleep") as sleep, patch.object(
            sky.random, "uniform", return_value=0.0
        ):
            with self.assertRaises(RuntimeError):
                sky.fetch("https://retry.example/data", tries=20)

        self.assertEqual(request.call_count, sky.MAX_FETCH_ATTEMPTS)
        self.assertLessEqual(sum(call.args[0] for call in sleep.call_args_list),
                             sky.MAX_FETCH_RETRY_WAIT)
        stats = sky.SOURCE_HEALTH.snapshot()["retry.example"]
        self.assertEqual(stats["attempts"], sky.MAX_FETCH_ATTEMPTS)
        self.assertEqual(stats["failures"], sky.MAX_FETCH_ATTEMPTS)

    def test_timeout_is_retried_and_each_attempt_is_recorded(self):
        timeout = urllib.error.URLError(TimeoutError("read timeout"))
        with patch.object(
            sky.urllib.request, "urlopen",
            side_effect=[timeout, timeout, self.response()],
        ) as request, patch.object(sky.time, "sleep"), patch.object(
            sky.random, "uniform", return_value=0.0
        ):
            self.assertEqual(sky.fetch("https://retry.example/data", tries=3), "ok")

        self.assertEqual(request.call_count, 3)
        stats = sky.SOURCE_HEALTH.snapshot()["retry.example"]
        self.assertEqual((stats["attempts"], stats["failures"], stats["successes"]), (3, 2, 1))


if __name__ == "__main__":
    unittest.main()
