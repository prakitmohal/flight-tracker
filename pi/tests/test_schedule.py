from datetime import datetime
from pathlib import Path
import runpy
import unittest

duration = runpy.run_path(str(Path(__file__).resolve().parents[1] / "flight-tracker.py"))["one_off_duration"]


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
