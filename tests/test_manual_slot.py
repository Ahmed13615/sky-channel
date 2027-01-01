import unittest

import sky


class ManualSlotIsolationTests(unittest.TestCase):
    def test_scheduled_run_allows_every_slot(self):
        for slot in ("tasks", "events", "news"):
            with self.subTest(slot=slot):
                self.assertTrue(sky.slot_enabled(slot, None))

    def test_manual_run_allows_only_the_selected_slot(self):
        for selected in ("tasks", "events", "news"):
            with self.subTest(selected=selected):
                for slot in ("tasks", "events", "news"):
                    self.assertEqual(sky.slot_enabled(slot, selected), slot == selected)


if __name__ == "__main__":
    unittest.main()
