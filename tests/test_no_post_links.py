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

    def test_news_post_has_no_source_attribution_or_url(self):
        post = sky.build_news_post({
            "title": "خبر تجريبي",
            "desc": "ملخص تجريبي",
            "ts": "2026-12-31",
            "source": "مدونة Sky الرسمية",
            "url": "https://example.com/article",
        })

        self.assertNotRegex(post, r"https?://")
        self.assertNotIn("المصدر", post)
        self.assertNotIn("مدونة Sky الرسمية", post)

    def test_publication_cleaner_removes_urls_and_source_lines(self):
        text = "عنوان الخبر\\nالمصدر: موقع تجريبي\\nتفاصيل الخبر https://example.com/a\\nSource: example.org\\nالنهاية"
        cleaned = sky.clean_publication_text(text)

        self.assertEqual(cleaned, "عنوان الخبر\\nتفاصيل الخبر\\nالنهاية")
        self.assertNotRegex(cleaned, r"https?://")
        self.assertNotIn("المصدر", cleaned)
        self.assertNotIn("Source:", cleaned)

    def test_text_and_photo_sends_are_cleaned_before_sending(self):
        with patch("sky._telegram_send_with_retry", return_value={"ok": True}) as send:
            sky.tg_send("نص\\nالمصدر: موقع\\nhttps://example.com", "token", "channel")
            sky.tg_send_photo("https://images.example/photo.jpg", "صورة\\nالمصدر: موقع", "token", "channel")
            sky.tg_send_photo_file("/tmp/photo.jpg", "صورة https://example.com", "token", "channel")

        self.assertEqual(send.call_args_list[0].args[1], "نص")
        self.assertEqual(send.call_args_list[1].args[2], "صورة")
        self.assertEqual(send.call_args_list[2].args[2], "صورة")


if __name__ == "__main__":
    unittest.main()
