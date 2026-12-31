import unittest

from source_health import SourceHealthMonitor


class SourceHealthMonitorTests(unittest.TestCase):
    def test_aggregates_success_failure_and_latency_by_host(self):
        monitor = SourceHealthMonitor()
        monitor.record("https://9-bit.jp/a", 100)
        monitor.record("https://9-bit.jp/b", 300, TimeoutError())
        monitor.record("https://api.example.org/news", 50)
        result = monitor.snapshot()
        self.assertEqual(result["9-bit.jp"]["attempts"], 2)
        self.assertEqual(result["9-bit.jp"]["successes"], 1)
        self.assertEqual(result["9-bit.jp"]["failures"], 1)
        self.assertEqual(result["9-bit.jp"]["average_ms"], 200.0)
        self.assertEqual(result["9-bit.jp"]["last_error"], "TimeoutError")
        self.assertEqual(result["api.example.org"]["successes"], 1)

    def test_empty_report_is_clear(self):
        self.assertIn("لم تُسجّل", SourceHealthMonitor().report_lines()[1])

    def test_negative_duration_is_clamped(self):
        monitor = SourceHealthMonitor()
        monitor.record("https://example.org", -10)
        self.assertEqual(monitor.snapshot()["example.org"]["total_ms"], 0.0)


if __name__ == "__main__":
    unittest.main()
