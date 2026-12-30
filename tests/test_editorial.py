import unittest

import sky


class EditorialSelectionTests(unittest.TestCase):
    def test_updates_rank_above_general_articles(self):
        update = {"title_jp": "アップデート情報", "desc_jp": "", "ts": "2026-12-20", "url": "https://9-bit.jp/a"}
        general = {"title_jp": "Skyの遊び方", "desc_jp": "", "ts": "2026-12-28", "url": "https://9-bit.jp/b"}
        self.assertGreater(sky.news_priority(update), sky.news_priority(general))
        # The newer article wins overall; editorial priority only breaks date ties.
        self.assertGreater(sky.news_sort_key(general), sky.news_sort_key(update))

    def test_newer_article_wins_when_priority_matches(self):
        older = {"title_jp": "Skyの遊び方", "desc_jp": "", "ts": "2026-12-20", "url": "https://9-bit.jp/a"}
        newer = {"title_jp": "Skyの案内", "desc_jp": "", "ts": "2026-12-28", "url": "https://9-bit.jp/b"}
        self.assertGreater(sky.news_sort_key(newer), sky.news_sort_key(older))

    def test_news_template_includes_summary_date_and_source_without_links(self):
        post = sky.build_news_post({
            "title": "تحديث جديد",
            "desc": "ملخص مختصر",
            "ts": "2026-12-28T09:00:00+00:00",
            "url": "https://9-bit.jp/skygold/12345/",
        })
        self.assertIn("تحديث جديد", post)
        self.assertIn("ملخص مختصر", post)
        self.assertIn("2026-12-28", post)
        self.assertIn("9-bit.jp", post)
        self.assertNotIn("https://", post)

    def test_events_template_includes_event_without_source_links(self):
        from datetime import datetime
        from sky import JST
        event = {
            "title_jp": "イベント",
            "start": datetime(2026, 12, 1, tzinfo=JST),
            "end": datetime(2026, 12, 10, tzinfo=JST),
            "link": "https://9-bit.jp/skygold/12345/",
        }
        from unittest.mock import patch
        with patch("sky.tr", return_value="حدث تجريبي"):
            post = sky.build_events_post([event])
        self.assertIn("حدث تجريبي", post)
        self.assertNotIn("https://", post)


if __name__ == "__main__":
    unittest.main()
