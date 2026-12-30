from datetime import datetime
from pathlib import Path
import runpy
import unittest

tracker = runpy.run_path(str(Path(__file__).resolve().parents[1] / "flight-tracker.py"))
duration = tracker["one_off_duration"]


class ScheduleTests(unittest.TestCase):
    def test_custom_hours(self):
        settings = {"dispStart_1": "22:00", "dispEnd_1": "23:10"}
        self.assertEqual(duration(datetime(2026, 12, 28, 15), settings), 0)
        self.assertEqual(duration(datetime(2026, 12, 28, 22), settings), 30)
        self.assertEqual(duration(datetime(2026, 12, 28, 23, 9, 51), settings), 9)

    def test_midnight(self):
        settings = {"dispStart_1": "22:00", "dispEnd_1": "02:00"}
        now = datetime(2026, 12, 28, 23, 59, 53)
        self.assertEqual(duration(now, settings), 7)
        settings.update(dispStart_2="00:00", dispEnd_2="02:00")
        self.assertEqual(duration(now, settings), 30)

    def test_override_preserves_quiet_hours_and_saved_schedule(self):
        settings = dict(dispStart_1="", dispEnd_1="", chimeQuietStart_1="22:00",
                        chimeQuietEnd_1="06:00", ignoreSchedule=True)
        for hour, audible in [(5, False), (6, True), (21, True), (22, False)]:
            now = datetime(2026, 12, 28, hour)
            self.assertTrue(tracker["is_display_scheduled"](now, settings))
            self.assertEqual(tracker["is_chime_scheduled"](now, settings), audible)
        settings["ignoreSchedule"] = False
        self.assertFalse(tracker["is_display_scheduled"](now, settings))
        self.assertFalse(tracker["is_chime_scheduled"](now, settings))
