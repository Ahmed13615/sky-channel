import unittest
from datetime import datetime,timezone,date
from bot import game_date,shard_text,render
class Tests(unittest.TestCase):
 def test_pacific_reset(self):
  self.assertEqual(game_date(datetime(2026,12,31,7,30,tzinfo=timezone.utc)),date(2026,12,30))
  self.assertEqual(game_date(datetime(2026,12,31,8,30,tzinfo=timezone.utc)),date(2026,12,31))
 def test_no_shards_phrase(self):
  self.assertGreaterEqual("\n".join(shard_text({"exists":False})).count("لا يوجد شظايا"),9)
 def test_status_visible(self):
  d={"date":"2026-12-31","status":"غير مؤكّد","quests":[{"number":i,"text_ar":"مهمة","location_ar":"غير محدد"} for i in range(1,5)],"shards":{"exists":False}}
  self.assertIn("غير مؤكّد",render(d))
if __name__=="__main__": unittest.main()
