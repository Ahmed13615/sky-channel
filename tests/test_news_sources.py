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


    def test_blog_links_strip_query_fragment_and_normalize_host(self):
        page = """
        <a href="https://thatskygame.com/news/dev-texts/?ref=home#top">One</a>
        <a href="https://www.thatskygame.com/news/dev-texts/">Duplicate</a>
        <a href="https://thatskygame.com:444/news/not-allowed/">Bad port</a>
        """
        self.assertEqual(
            sky.parse_official_blog_links(page),
            ["https://www.thatskygame.com/news/dev-texts/"],
        )

    def test_blog_metadata_accepts_reversed_attribute_order(self):
        page = """
        <meta content="2026-12-15T10:30:00-08:00" property="article:published_time">
        <meta content="Dev Texts: A Letter" property="og:title">
        <meta content="A development update &amp; notes." name="description">
        """
        self.assertEqual(
            sky.parse_official_blog_timestamp(page),
            "2026-12-15T18:30:00+00:00",
        )
        self.assertEqual(sky._blog_meta(page, "og:title"), "Dev Texts: A Letter")
        self.assertEqual(sky._blog_meta(page, "description"), "A development update & notes.")

    def test_news_sort_key_prefers_editorial_priority_over_recency(self):
        older_urgent = {
            "ts": "2026-12-01T00:00:00+00:00",
            "title_source": "Update patch notes",
            "url": "https://example.com/older",
        }
        newer_general = {
            "ts": "2026-12-20T00:00:00+00:00",
            "title_source": "Community news",
            "url": "https://example.com/newer",
        }
        self.assertLess(
            sky.news_sort_key(newer_general),
            sky.news_sort_key(older_urgent),
        )


    def test_news_sort_key_normalizes_timezone_offsets(self):
        same_moment_a = {
            "ts": "2026-12-20T10:00:00+02:00",
            "title_source": "Community news",
            "url": "https://example.com/a",
        }
        same_moment_b = {
            "ts": "2026-12-20T08:00:00+00:00",
            "title_source": "Community news",
            "url": "https://example.com/b",
        }
        self.assertEqual(
            sky.news_sort_key(same_moment_a)[:2],
            sky.news_sort_key(same_moment_b)[:2],
        )

    def test_blog_timestamp_rejects_missing_or_invalid_dates(self):
        self.assertEqual(sky.parse_official_blog_timestamp("<html></html>"), "")
        self.assertEqual(
            sky.parse_official_blog_timestamp('<time datetime="not-a-date">'),
            "",
        )


if __name__ == "__main__":
    unittest.main()
