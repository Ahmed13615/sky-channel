import unittest

from sky import news_priority, news_sort_key


class NewsPrioritizationTests(unittest.TestCase):
    def item(self, path, title, ts, source="9-bit.jp", title_jp=""):
        return {
            "url": f"https://example.invalid/{path}",
            "title_source": title,
            "title_jp": title_jp,
            "desc_source": "",
            "desc_jp": "",
            "source": source,
            "ts": ts,
        }

    def test_important_official_update_outranks_newer_minor_article(self):
        official = self.item(
            "patch",
            "Patch Notes: gameplay update and bug fixes",
            "2026-12-30T08:00:00+00:00",
            source="مركز دعم thatgamecompany الرسمي",
        )
        minor = self.item(
            "minor",
            "A small community news note",
            "2026-12-31T11:00:00+00:00",
        )
        self.assertGreater(news_priority(official), news_priority(minor))
        self.assertLess(news_sort_key(minor), news_sort_key(official))

    def test_official_source_bonus_applies_only_to_important_topics(self):
        official_update = self.item(
            "update", "Patch Notes: update", "2026-12-31T10:00:00+00:00",
            source="مدونة Sky الرسمية",
        )
        official_generic = self.item(
            "generic", "A general announcement", "2026-12-31T10:00:00+00:00",
            source="مدونة Sky الرسمية",
        )
        third_party_update = self.item(
            "third-party", "Patch Notes: update", "2026-12-31T10:00:00+00:00",
        )
        self.assertEqual(news_priority(official_update), news_priority(third_party_update) + 2)
        self.assertEqual(news_priority(official_generic), 1)

    def test_newer_article_wins_when_editorial_priority_is_equal(self):
        older = self.item(
            "older", "Patch Notes: update", "2026-12-30T10:00:00+00:00",
        )
        newer = self.item(
            "newer", "Patch Notes: update", "2026-12-31T10:00:00+00:00",
        )
        self.assertLess(news_sort_key(older), news_sort_key(newer))

    def test_sorting_is_deterministic_for_equal_priority_and_timestamp(self):
        first = self.item("a", "Patch Notes: update", "2026-12-31T10:00:00+00:00")
        second = self.item("b", "Patch Notes: update", "2026-12-31T10:00:00+00:00")
        self.assertNotEqual(news_sort_key(first), news_sort_key(second))


if __name__ == "__main__":
    unittest.main()
