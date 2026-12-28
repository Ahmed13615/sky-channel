import unittest
from datetime import datetime, timezone

import sky


class OfficialNewsSourceTests(unittest.TestCase):
    def test_parse_steam_news_accepts_official_announcement(self):
        stamp = int(datetime(2026, 12, 15, tzinfo=timezone.utc).timestamp())
        parsed = sky.parse_steam_news({
            "appnews": {
                "newsitems": [{
                    "title": "Dev Texts: Letter from the Dear Van Gogh Team",
                    "url": "https://steamcommunity.com/games/2325290/announcements/detail/123",
                    "date": stamp,
                    "contents": "<p>Official Sky announcement</p>",
                    "preview": "https://cdn.example/image.jpg",
                }]
            }
        })
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["source"], "إعلانات مطوري Sky على Steam")
        self.assertIn("2026-12-15", parsed[0]["ts"])
        self.assertEqual(parsed[0]["desc_source"], "Official Sky announcement")

    def test_parse_steam_news_rejects_non_steam_links_and_missing_dates(self):
        parsed = sky.parse_steam_news({
            "appnews": {"newsitems": [
                {"title": "Fake", "url": "https://example.com/a", "date": 1},
                {"title": "No date", "url": "https://steamcommunity.com/a"},
            ]}
        })
        self.assertEqual(parsed, [])

    def test_helpshift_parser_extracts_dated_patch_notes_and_discards_excerpt(self):
        page = (
            '<a href="/hc/en/17-sky-children-of-the-light/articles/123-update-35-5">'
            'Update 35.5 - November 24, 2026 Greetings, Adventurers! Patch details follow.'
            '</a>'
            '<a href="/hc/en/17-sky-children-of-the-light/articles/456-old">'
            'Known Issues - no date</a>'
        )
        parsed = sky.parse_helpshift_entries(page)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["title_source"], "Update 35.5 - November 24, 2026")
        self.assertEqual(parsed[0]["desc_source"], "Greetings, Adventurers! Patch details follow")
        self.assertIn("/articles/123-update-35-5", parsed[0]["url"])
        self.assertIn("2026-11-24", parsed[0]["ts"])

    def test_official_news_dedup_preserves_distinct_japanese_titles(self):
        from unittest.mock import patch

        steam = [
            {"url": "https://steamcommunity.com/a", "title_source": "季節の発表",
             "source": "إعلانات مطوري Sky على Steam"},
            {"url": "https://steamcommunity.com/b", "title_source": "新しいアップデート",
             "source": "إعلانات مطوري Sky على Steam"},
            {"url": "https://steamcommunity.com/c", "title_source": "季節の発表",
             "source": "إعلانات مطوري Sky على Steam"},
        ]
        with patch.object(sky, "fetch", side_effect=[
            __import__("json").dumps({"appnews": {"newsitems": []}}),
            '<a href="/articles/1">Patch Notes - November 24, 2026</a>',
        ]), patch.object(sky, "parse_steam_news", return_value=steam):
            entries = sky.official_news_entries()

        self.assertEqual(
            {item["title_source"] for item in entries},
            {"季節の発表", "新しいアップデート", "Patch Notes - November 24, 2026"},
        )
        self.assertEqual(len(entries), 3)

    def test_official_updates_receive_higher_editorial_priority(self):
        official = {
            "title_source": "Hotfix 35.6",
            "title_jp": "Hotfix 35.6",
            "desc_source": "Bug fixes",
            "desc_jp": "Bug fixes",
            "ts": "2026-12-20",
            "url": "https://steamcommunity.com/a",
        }
        general = {
            "title_source": "A community story",
            "title_jp": "A community story",
            "desc_source": "",
            "desc_jp": "",
            "ts": "2026-12-28",
            "url": "https://steamcommunity.com/b",
        }
        self.assertGreater(sky.news_priority(official), sky.news_priority(general))

    def test_news_template_shows_actual_source(self):
        post = sky.build_news_post({
            "title": "تحديث رسمي",
            "desc": "ملخص",
            "ts": "2026-12-28T09:00:00+00:00",
            "source": "مركز دعم thatgamecompany الرسمي",
            "url": "https://thatgamecompany.helpshift.com/article/123",
        })
        self.assertIn("مركز دعم thatgamecompany الرسمي", post)
        self.assertIn("https://thatgamecompany.helpshift.com/article/123", post)


if __name__ == "__main__":
    unittest.main()
