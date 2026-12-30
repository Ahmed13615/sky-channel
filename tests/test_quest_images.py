import unittest
from unittest.mock import MagicMock, patch

import sky


class DailyQuestImageTests(unittest.TestCase):
    def test_parser_extracts_only_images_from_daily_guide_directory(self):
        page = """
        <a href="/daily-guide/abc123-t.jpg"><img alt="Relive a Spirit's Memory"></a>
        <a href="https://example.com/unrelated.jpg"><img alt="Unrelated"></a>
        <a href="/daily-guide/def456-t.jpg"><img alt="Ride a giant manta"></a>
        """
        images = sky.parse_daily_quest_image_links(page)
        self.assertEqual(len(images), 2)
        self.assertEqual(images[0]["url"],
                         "https://cotlpocketlab.com/daily-guide/abc123-t.jpg")
        self.assertEqual(images[1]["alt"], "Ride a giant manta")

    @patch("sky.urllib.request.urlopen")
    def test_rejects_oversized_remote_image_before_reading(self, urlopen):
        response = MagicMock()
        response.__enter__.return_value = response
        response.headers = {
            "Content-Length": str(sky.MAX_DAILY_QUEST_IMAGE_BYTES + 1)
        }
        urlopen.return_value = response

        with self.assertRaisesRegex(ValueError, "تتجاوز الحد المسموح"):
            sky._fetch_image_bytes(
                "https://cotlpocketlab.com/daily-guide/abc123-t.jpg"
            )
        response.read.assert_not_called()


    def test_matches_images_by_translated_task_text_not_page_position(self):
        page = """
        <a href="/daily-guide/abc123-t.jpg"><img alt="Daily Quest Guide - Relive a Spirit's Memory"></a>
        <a href="/daily-guide/def456-t.jpg"><img alt="Ride a giant manta in Sanctuary Islands"></a>
        """
        quests = {"quests": [{"jp": "quest one"}, {"jp": "quest two"}]}
        with patch("sky.translate_quest", side_effect=[
            {"text": "أيقظ ذكرى روح"}, {"text": "اركب مانتا عملاقة في جزر الملاذ"}
        ]), patch("sky.translate_to_ar", side_effect=[
            "دليل المهمة اليومية استعد ذكرى روح",
            "اركب مانتا عملاقة في جزر الملاذ",
        ]):
            matches = sky.match_daily_quest_images(quests, page)

        self.assertEqual([item["quest_index"] for item in matches], [0, 1])
        self.assertTrue(all(item["score"] >= 0.40 for item in matches))

    def test_unrelated_or_ambiguous_image_is_not_assigned(self):
        page = """
        <a href="/daily-guide/abc123-t.jpg"><img alt="Seasonal Candle Location in Hidden Forest"></a>
        """
        quests = {"quests": [{"jp": "quest one"}, {"jp": "quest two"}]}
        with patch("sky.translate_quest", side_effect=[
            {"text": "أيقظ ذكرى روح"}, {"text": "اركب مانتا عملاقة"}
        ]), patch("sky.translate_to_ar", return_value="موقع الشموع الموسمية في الغابة المخفية"):
            self.assertEqual(sky.match_daily_quest_images(quests, page), [])


if __name__ == "__main__":
    unittest.main()
