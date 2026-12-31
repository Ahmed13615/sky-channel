import unittest
from unittest.mock import patch

import sky


class TelegramPostLinkTests(unittest.TestCase):
    def test_daily_quest_and_shard_post_has_no_source_url(self):
        quests = {
            "realm_jp": "草原",
            "quests": [{"jp": "quest one"} for _ in range(4)],
        }
        shard = {"unknown": False, "none": True}

        with patch("sky.realm_ar", return_value="مرج ضوء النهار"), patch(
            "sky.translate_quest",
            return_value={"emoji": "🌟", "text": "مهمة تجريبية", "location": "أي مكان"},
        ):
            post, _ = sky.build_post(quests, shard)

        self.assertNotRegex(post, r"https?://")
        self.assertNotIn("cotlpocketlab.com", post)

    def test_news_post_has_no_source_url(self):
        post = sky.build_news_post({
            "title": "خبر تجريبي",
            "desc": "ملخص تجريبي",
            "ts": "2026-12-31",
            "source": "مدونة Sky الرسمية",
            "url": "https://example.com/article",
        })

        self.assertNotRegex(post, r"https?://")


if __name__ == "__main__":
    unittest.main()
