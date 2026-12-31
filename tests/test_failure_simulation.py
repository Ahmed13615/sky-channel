import io
import unittest
import urllib.error
from unittest.mock import patch

import sky
import translation
from source_health import SourceHealthMonitor


class FetchFailureSimulationTests(unittest.TestCase):
    def setUp(self):
        self.original_monitor = sky.SOURCE_HEALTH
        sky.SOURCE_HEALTH = SourceHealthMonitor()

    def tearDown(self):
        sky.SOURCE_HEALTH = self.original_monitor

    @staticmethod
    def response(body=b"source data"):
        return io.BytesIO(body)

    def test_temporary_network_failure_recovers_on_next_attempt(self):
        with patch.object(
            sky.urllib.request,
            "urlopen",
            side_effect=[urllib.error.URLError("temporary outage"), self.response()],
        ) as urlopen:
            result = sky.fetch("https://source.example/data", tries=2)

        self.assertEqual(result, "source data")
        self.assertEqual(urlopen.call_count, 2)
        stats = sky.SOURCE_HEALTH.snapshot()["source.example"]
        self.assertEqual(stats["attempts"], 2)
        self.assertEqual(stats["failures"], 1)
        self.assertEqual(stats["successes"], 1)
        self.assertIsNone(stats["last_error"])

    def test_timeout_is_recorded_and_all_failed_attempts_raise(self):
        timeout = urllib.error.URLError(TimeoutError("read timed out"))
        with patch.object(sky.urllib.request, "urlopen", side_effect=timeout) as urlopen:
            with self.assertRaisesRegex(RuntimeError, "تعذّر جلب"):
                sky.fetch("https://slow.example/data", tries=3)

        self.assertEqual(urlopen.call_count, 3)
        stats = sky.SOURCE_HEALTH.snapshot()["slow.example"]
        self.assertEqual(stats["attempts"], 3)
        self.assertEqual(stats["failures"], 3)
        self.assertEqual(stats["successes"], 0)
        self.assertEqual(stats["last_error"], "URLError")

    def test_one_source_failure_does_not_prevent_an_independent_source_fetch(self):
        with patch.object(
            sky.urllib.request,
            "urlopen",
            side_effect=[OSError("source unavailable"), self.response(b"other source")],
        ):
            with self.assertRaises(RuntimeError):
                sky.fetch("https://broken.example/data", tries=1)
            result = sky.fetch("https://healthy.example/data", tries=1)

        self.assertEqual(result, "other source")
        stats = sky.SOURCE_HEALTH.snapshot()
        self.assertEqual(stats["broken.example"]["failures"], 1)
        self.assertEqual(stats["healthy.example"]["successes"], 1)

    def test_slow_successful_source_records_elapsed_latency(self):
        with patch.object(sky.urllib.request, "urlopen", return_value=self.response()), patch.object(
            sky.time, "monotonic", side_effect=[10.0, 10.375]
        ):
            self.assertEqual(sky.fetch("https://slow-success.example/data", tries=1), "source data")

        stats = sky.SOURCE_HEALTH.snapshot()["slow-success.example"]
        self.assertEqual(stats["successes"], 1)
        self.assertEqual(stats["total_ms"], 375.0)
        self.assertEqual(stats["max_ms"], 375.0)


class TranslationFailureSimulationTests(unittest.TestCase):
    def tearDown(self):
        translation._translate_auto_cached.cache_clear()
        translation._translate_cached.cache_clear()

    def test_english_translation_provider_failure_returns_no_translation(self):
        translation._translate_auto_cached.cache_clear()
        with patch.object(translation, "_request_translation_auto", side_effect=TimeoutError("offline")):
            self.assertIsNone(translation.translate_to_ar("A new Sky event begins"))

    def test_japanese_translation_provider_failure_returns_no_translation(self):
        translation._translate_cached.cache_clear()
        with patch.object(translation, "_request_translation", side_effect=TimeoutError("offline")):
            self.assertIsNone(translation.translate_jp_to_ar("未知の文章です"))


if __name__ == "__main__":
    unittest.main()
