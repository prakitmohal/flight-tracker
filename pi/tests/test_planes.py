import runpy
import unittest
from pathlib import Path

import renderer

parse_planes = runpy.run_path(str(Path(__file__).resolve().parents[1] / "flight-tracker.py"))["parse_planes"]
AIRCRAFT = dict(flight="UAL123 ", lat=0, lon=0.0255, alt_baro=3000)


class PlaneTests(unittest.TestCase):
    def test_bad_entries_do_not_discard_valid_planes(self):
        entries = [AIRCRAFT, None, {"lat": 0, "alt_baro": 3000},
                   dict(AIRCRAFT, lon=None), dict(AIRCRAFT, lat=91),
                   dict(AIRCRAFT, flight=123), dict(AIRCRAFT, alt_baro=None),
                   dict(AIRCRAFT, flight="", r="N123", alt_baro="ground")]
        planes = parse_planes({"aircraft": entries}, (0, 0))
        self.assertEqual([p.flightNum for p in planes], ["UAL123", "N123"])

    def test_position_age(self):
        entries = [AIRCRAFT] + [dict(AIRCRAFT, seen_pos=age)
                                for age in (15, 15.01, "bad", None)]
        for callsign in (None, "UAL123"):
            self.assertEqual(len(parse_planes({"aircraft": entries}, (0, 0), callsign)), 2)

    def test_distance_is_rounded_only_for_display(self):
        plane, = parse_planes({"aircraft": [AIRCRAFT]}, (0, 0))
        self.assertGreater(plane.distance, 1.5)
        self.assertEqual(renderer.fmt_distance(plane.distance), "1.5nm")
