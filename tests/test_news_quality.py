import unittest
from datetime import datetime, timedelta, timezone

from news_quality import (canonical_news_url, filter_news_items, parse_news_timestamp,\n                          normalize_sitemap_timestamp)


class NewsQualityTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)

    def item(self, url, title="Sky update", age_hours=1):
        return {
            "url": url,
            "title": title,
            "ts": (self.now - timedelta(hours=age_hours)).isoformat(),
        }

    def test_canonical_url_removes_tracking_and_fragment(self):
        self.assertEqual(
            canonical_news_url("https://www.thatskygame.com/news/a/?utm_source=x&b=2#top"),
            "https://thatskygame.com/news/a?b=2",
        )

    def test_rejects_untrusted_or_insecure_urls(self):
        for url in (
            "http://9-bit.jp/post/1",
            "https://example.com/post/1",
            "https://user@9-bit.jp/post/1",
            "https://9-bit.jp:444/post/1",
            "javascript:alert(1)",
        ):
            with self.subTest(url=url):
                self.assertIsNone(canonical_news_url(url))

    def test_timestamp_requires_timezone(self):
        self.assertIsNone(parse_news_timestamp("2026-12-31T12:00:00"))
        self.assertEqual(
            parse_news_timestamp("2026-12-31T15:00:00+03:00"),
            self.now,
        )

    def test_normalizes_sitemap_date_only_and_timezone_values(self):
        self.assertEqual(
            normalize_sitemap_timestamp("2026-12-31"),
            "2026-12-31T00:00:00+00:00",
        )
        self.assertEqual(
            normalize_sitemap_timestamp("2026-12-31T15:00:00+03:00"),
            "2026-12-31T12:00:00+00:00",
        )
        self.assertIsNone(normalize_sitemap_timestamp("not-a-date"))
        self.assertIsNone(normalize_sitemap_timestamp(""))

    def test_filters_old_future_malformed_and_missing_articles(self):
        items = [
            self.item("https://9-bit.jp/new", age_hours=1),
            self.item("https://9-bit.jp/old", age_hours=24 * 22),
            {"url": "https://9-bit.jp/future", "title": "Future", "ts": (self.now + timedelta(days=3)).isoformat()},
            {"url": "https://9-bit.jp/bad-date", "title": "Bad date", "ts": "not-a-date"},
            {"url": "https://9-bit.jp/no-title", "title": " ", "ts": self.now.isoformat()},
            {"url": "https://example.com/foreign", "title": "Foreign", "ts": self.now.isoformat()},
        ]
        result = filter_news_items(items, now=self.now)
        self.assertEqual([item["url"] for item in result], ["https://9-bit.jp/new"])

    def test_known_url_with_tracking_variant_is_skipped(self):
        items = [self.item("https://www.thatskygame.com/news/patch/?utm_campaign=mail")]
        result = filter_news_items(
            items,
            known_urls={"https://www.thatskygame.com/news/patch"},
            now=self.now,
        )
        self.assertEqual(result, [])

    def test_duplicate_canonical_urls_keep_newest_item(self):
        items = [
            self.item("https://9-bit.jp/post/1/?utm_source=a", title="Old title", age_hours=4),
            self.item("https://www.9-bit.jp/post/1#section", title="New title", age_hours=1),
        ]
        result = filter_news_items(items, now=self.now)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["title"], "New title")
        self.assertEqual(result[0]["url"], "https://9-bit.jp/post/1")

    def test_result_is_sorted_newest_first(self):
        items = [
            self.item("https://9-bit.jp/older", age_hours=3),
            self.item("https://9-bit.jp/newer", age_hours=1),
        ]
        result = filter_news_items(items, now=self.now)
        self.assertEqual(result[0]["url"], "https://9-bit.jp/newer")

    def test_does_not_mutate_input(self):
        original = self.item("https://9-bit.jp/post/?utm_medium=x")
        before = dict(original)
        filter_news_items([original], now=self.now)
        self.assertEqual(original, before)


if __name__ == "__main__":
    unittest.main()
