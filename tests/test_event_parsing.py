import unittest
from unittest.mock import patch

import sky


class EventParsingTests(unittest.TestCase):
    def test_same_guide_link_can_have_multiple_dated_occurrences(self):
        page = """
        <table>
          <tr><td><a href="https://9-bit.jp/skygold/123/">季節のイベント</a></td><td>2026年12月1日〜12月10日</td></tr>
          <tr><td><a href="https://9-bit.jp/skygold/123/">季節のイベント</a></td><td>2026年12月11日〜12月20日</td></tr>
          <tr><td><a href="https://9-bit.jp/skygold/123/">季節のイベント</a></td><td>2026年12月11日〜12月20日</td></tr>
        </table>
        """
        with patch.object(sky, "fetch", return_value=page):
            events = sky.get_events()
        self.assertEqual(len(events), 2)
        self.assertNotEqual(events[0]["start"], events[1]["start"])

    def test_conflicting_titles_for_same_dated_occurrence_fail_closed(self):
        page = """
        <table>
          <tr><td><a href="https://9-bit.jp/skygold/123/">季節のイベント</a></td><td>2026年12月1日〜12月10日</td></tr>
          <tr><td><a href="https://9-bit.jp/skygold/123/">別のイベント</a></td><td>2026年12月1日〜12月10日</td></tr>
        </table>
        """
        with patch.object(sky, "fetch", return_value=page):
            with self.assertRaisesRegex(RuntimeError, "تعارض اسم الحدث"):
                sky.get_events()


if __name__ == "__main__":
    unittest.main()
