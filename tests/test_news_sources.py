import unittest

import sky


class OfficialSkyBlogParserTests(unittest.TestCase):
    def test_blog_links_keep_only_first_party_news_articles(self):
        page = """
        <a href="/news/this-month-in-sky-december-2026-edition/">December</a>
        <a href="https://www.thatskygame.com/news/dev-texts/">Dev Texts</a>
        <a href="https://example.com/news/fake/">Fake</a>
        <a href="/support/article/">Support</a>
        <a href="/news/">News index</a>
        <a href="/news/this-month-in-sky-december-2026-edition/">Duplicate</a>
        """
        self.assertEqual(
            sky.parse_official_blog_links(page),
            [
                "https://www.thatskygame.com/news/this-month-in-sky-december-2026-edition/",
                "https://www.thatskygame.com/news/dev-texts/",
            ],
        )

    def test_blog_timestamp_reads_iso8601_and_normalizes_to_utc(self):
        page = '<meta property="article:published_time" content="2026-12-15T10:30:00-08:00">'
        self.assertEqual(
            sky.parse_official_blog_timestamp(page),
            "2026-12-15T18:30:00+00:00",
        )

    def test_blog_timestamp_rejects_missing_or_invalid_dates(self):
        self.assertEqual(sky.parse_official_blog_timestamp("<html></html>"), "")
        self.assertEqual(
            sky.parse_official_blog_timestamp('<time datetime="not-a-date">'),
            "",
        )


if __name__ == "__main__":
    unittest.main()
