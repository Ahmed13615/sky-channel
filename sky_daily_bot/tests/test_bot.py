import unittest
from datetime import datetime, timezone, date
from unittest.mock import patch\nfrom bot import game_date, shard_text, render, parse_quests, parse_shards, load_today

QUEST_FIXTURE = """
<h1>Thursday, 31 December 2026</h1>
<h2>Quests</h2>
<p>1.High-five a friend</p><p>2.Forge a candle</p>
<p>3.Catch the wandering lights along the Lower Valley Track</p>
<p>4.Relive the Bowing Medalist</p><h2>Treasure candles</h2>
"""
DANGEROUS_SHARD_FIXTURE = """
<h1>Shard eruptions</h1><p>All times are shown in your local time.11:17 CET</p>
<h2>Prairie Cave</h2><p>Today · 31 Dec</p><p>Daylight Prairie</p><p>Dangerous</p>
<p>2</p><p>Dark crab</p><p>1. 10:48:40–13:40:00 Active</p>
<p>2. 16:48:40–19:40:00</p><p>3. 22:48:40–Fri 01:40:00</p>
<p>4. Fri 04:48:40–07:40:00</p>
"""
REGULAR_SHARD_FIXTURE = DANGEROUS_SHARD_FIXTURE.replace("Dangerous", "Regular")
NO_SHARD_FIXTURE = "<h1>Shard eruptions</h1><p>Sun 10 Jan</p><p>No eruption</p>"

class Tests(unittest.TestCase):
    def test_pacific_reset_winter(self):
        self.assertEqual(game_date(datetime(2026,12,31,7,30,tzinfo=timezone.utc)), date(2026,12,30))
        self.assertEqual(game_date(datetime(2026,12,31,8,30,tzinfo=timezone.utc)), date(2026,12,31))
    def test_pacific_reset_summer(self):
        self.assertEqual(game_date(datetime(2026,7,1,6,30,tzinfo=timezone.utc)), date(2026,6,30))
        self.assertEqual(game_date(datetime(2026,7,1,7,30,tzinfo=timezone.utc)), date(2026,7,1))
    def test_quest_fixture_extracts_four_items(self):
        quests = parse_quests(QUEST_FIXTURE, date(2026,12,31))
        self.assertEqual(len(quests), 4)
        self.assertIn("High-five a friend", quests[0]["source_text"])
        self.assertIn("Lower Valley Track", quests[2]["source_text"])
    def test_quest_fixture_rejects_stale_date(self):
        with self.assertRaisesRegex(ValueError, "تاريخ صفحة المهام"):
            parse_quests(QUEST_FIXTURE, date(2027,1,1))
    def test_dangerous_shard_extracts_four_windows_and_mecca_time(self):
        shard = parse_shards(DANGEROUS_SHARD_FIXTURE, date(2026,12,31))
        self.assertEqual(shard["color"], "أحمر ❤️")
        self.assertEqual(shard["world"], "مرج ضوء النهار")
        self.assertEqual(shard["map"], "كهف المرج")
        self.assertEqual(len(shard["times"]), 4)
        self.assertEqual(shard["times"][0]["start"], "12:48 م")
        self.assertEqual(shard["times"][2]["start"], "12:48 ص")
    def test_regular_shard_is_black(self):
        self.assertEqual(parse_shards(REGULAR_SHARD_FIXTURE, date(2026,12,31))["color"], "أسود 🖤")
    def test_no_shard_is_explicitly_reported(self):
        shard = parse_shards(NO_SHARD_FIXTURE, date(2027,1,10))
        self.assertFalse(shard["exists"])
        self.assertIn("لا يوجد شظايا", shard["world"])
    def test_no_shards_phrase_is_repeated(self):
        self.assertGreaterEqual("\\n".join(shard_text({"exists":False})).count("لا يوجد شظايا"), 9)
    def test_load_today_fails_instead_of_using_stored_fallback(self):\n        with patch("bot.game_date", return_value=date(2026,12,31)), patch("bot.fetch", side_effect=RuntimeError("source offline")):\n            with self.assertRaisesRegex(RuntimeError, "source offline"):\n                load_today()\n    def test_status_visible(self):
        d={"date":"2026-12-31","status":"غير مؤكّد","quests":[{"number":i,"text_ar":"مهمة","location_ar":"غير محدد"} for i in range(1,5)],"shards":{"exists":False}}
        self.assertIn("غير مؤكّد",render(d))
if __name__ == "__main__":
    unittest.main()
