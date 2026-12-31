import unittest
from datetime import datetime, timedelta, timezone

from news_quality import filter_news_items


class FuzzyNewsDeduplicationTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)

    def item(self, path, title, age_hours=1):
        return {
            "url": f"https://9-bit.jp/news/{path}",
            "title": title,
            "ts": (self.now - timedelta(hours=age_hours)).isoformat(),
        }

    def test_near_identical_titles_from_different_urls_keep_newest(self):
        older = self.item(
            "old",
            "Sky Children of the Light announces a special winter season event!",
            age_hours=5,
        )
        newer = self.item(
            "new",
            "SKY: Children of the Light announces a special winter-season event",
            age_hours=1,
        )
        result = filter_news_items([older, newer], now=self.now)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["url"], "https://9-bit.jp/news/new")

    def test_independent_headlines_are_not_collapsed(self):
        items = [
            self.item("season", "Sky Children of the Light announces a new season with spirits"),
            self.item("maintenance", "Sky Children of the Light announces server maintenance and fixes"),
        ]
        self.assertEqual(len(filter_news_items(items, now=self.now)), 2)

    def test_similar_titles_outside_window_are_kept(self):
        items = [
            self.item("old", "Sky Children of the Light announces a special winter season event", 60),
            self.item("new", "Sky Children of the Light announces a special winter season event", 1),
        ]
        self.assertEqual(len(filter_news_items(items, now=self.now)), 2)

    def test_short_generic_titles_are_never_fuzzy_matched(self):
        items = [
            self.item("one", "Sky update"),
            self.item("two", "Sky update!"),
        ]
        self.assertEqual(len(filter_news_items(items, now=self.now)), 2)

    def test_fuzzy_matching_does_not_mutate_input(self):
        original = self.item(
            "one",
            "Sky Children of the Light announces a special winter season event",
        )
        before = dict(original)
        filter_news_items([original], now=self.now)
        self.assertEqual(original, before)


if __name__ == "__main__":
    unittest.main()
