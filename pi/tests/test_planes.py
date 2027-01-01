import runpy
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import renderer

tracker = runpy.run_path(str(Path(__file__).resolve().parents[1] / "flight-tracker.py"))
parse_planes = tracker["parse_planes"]
AIRCRAFT = dict(flight="UAL123 ", lat=0, lon=0.0255, alt_baro=3000)


class PlaneTests(unittest.TestCase):
    def test_selection_diagnostics(self):
        previous = dict(AIRCRAFT, r="N123", seen_pos=15)
        other = dict(AIRCRAFT, flight="UAL456", lon=0.01)
        key = ("UAL123", "N123")
        reason = tracker["switch_reason"]
        for age, expected in [(15, "closer_aircraft"), (59, "stale_message"),
                              (None, "invalid_data")]:
            data = {"aircraft": [dict(previous, seen=age, seen_pos=65), other]}
            rejected = {}
            planes = parse_planes(data, (0, 0), rejected=rejected)
            self.assertEqual(planes, parse_planes(data, (0, 0)))
            displayed = planes[0] if age == 15 else None
            self.assertEqual(reason(key, displayed, planes[-1], rejected), expected)
        self.assertEqual(reason(key, None, None, {}), "missing_from_feed")

    def test_log_position_age_and_receiver_bearing(self):
        plane, = parse_planes({"aircraft": [dict(AIRCRAFT, seen_pos=4.5, track=270)]}, (0, 0))
        output = StringIO()
        with redirect_stdout(output):
            tracker["log_selection"](1, (0, 0), 0, plane, "unchanged")
        for field in ("seen_pos=4.5", "bearing=90.0 deg", "switch_reason=unchanged"):
            self.assertIn(field, output.getvalue())

    def test_bad_entries_do_not_discard_valid_planes(self):
        entries = [AIRCRAFT, None, {"lat": 0, "alt_baro": 3000},
                   dict(AIRCRAFT, lon=None), dict(AIRCRAFT, lat=91),
                   dict(AIRCRAFT, flight=123), dict(AIRCRAFT, alt_baro=None),
                   dict(AIRCRAFT, flight="", r="N123", alt_baro="ground")]
        planes = parse_planes({"aircraft": entries}, (0, 0))
        self.assertEqual([p.flightNum for p in planes], ["UAL123", "N123"])

    def test_message_age_and_position_age_fallback(self):
        entries = [AIRCRAFT] + [dict(AIRCRAFT, seen_pos=age)
                                for age in (15, 15.01, 59, "bad", None)]
        entries.append(dict(AIRCRAFT, seen=58.9, seen_pos=75))
        for callsign in (None, "UAL123"):
            self.assertEqual(len(parse_planes({"aircraft": entries}, (0, 0), callsign)), 4)

    def test_distance_is_rounded_only_for_display(self):
        plane, = parse_planes({"aircraft": [AIRCRAFT]}, (0, 0))
        self.assertGreater(plane.distance, 1.5)
        self.assertEqual(renderer.fmt_distance(plane.distance), "1.5nm")
