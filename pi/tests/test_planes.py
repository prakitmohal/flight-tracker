import runpy
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import renderer

tracker = runpy.run_path(str(Path(__file__).resolve().parents[1] / "flight-tracker.py"))
parse_planes = tracker["parse_planes"]
AircraftHistory = tracker["AircraftHistory"]
AIRCRAFT = dict(flight="UAL123 ", lat=0, lon=0.0255, alt_baro=3000)


class PlaneTests(unittest.TestCase):
    def test_missing_row_keeps_last_message_deadline(self):
        cache = AircraftHistory()
        near = dict(AIRCRAFT, hex="abc123", type="adsb_icao", seen=12, seen_pos=14)
        far = dict(AIRCRAFT, flight="UAL456", hex="123456", lon=1)

        def read(now, *entries):
            return parse_planes({"now": now, "aircraft": [far, *entries]}, (0, 0),
                                live_cache=cache)

        read(100, near)
        for now in (102, 146):
            planes = read(now)
            self.assertEqual(len(planes), 2)
            first = min(planes, key=lambda p: p.distance)
            self.assertEqual(first.flightNum, "UAL123")
            self.assertEqual(first.seen_pos, now - 86)
            self.assertTrue(first.position_cached)
        self.assertEqual(len(read(147)), 1)
        self.assertEqual(len(read(148, dict(near, seen=0))), 2)
        self.assertEqual(len(read(149, dict(near, type="mode_s"))), 1)
        self.assertEqual(len(read(150)), 1)

    def test_vertical_rate_priority(self):
        for baro, geom, legacy, expected in [
                (0, 500, -500, 0), (None, 500, -500, 500),
                (None, None, -500, -500), (None, None, None, None)]:
            row = dict(AIRCRAFT, baro_rate=baro, geom_rate=geom, vert_rate=legacy)
            plane, = parse_planes({"aircraft": [row]}, (0, 0))
            self.assertEqual(plane.baro_rate, expected)

    def test_speed_rounds_like_dashboard(self):
        for value, expected in [(104.49, "104kt"), (104.5, "105kt"), (105.5, "106kt"),
                                (104.51, "105kt"), (0, "0kt"), (None, "")]:
            self.assertEqual(renderer.fmt_speed(value), expected)

    def test_live_callsign_dropout_preserves_flight_identity(self):
        cache = AircraftHistory()
        def read(now, **values):
            entry = dict(AIRCRAFT, hex="ad675d", r="N963AT", type="adsb_icao")
            del entry["flight"]
            entry.update(values)
            planes = parse_planes({"now": now, "aircraft": [entry]}, (0, 0), live_cache=cache)
            return next(p for p in planes if p.hex_code == entry["hex"])

        first = read(100, flight="DAL1345 ")
        for plane in (read(102), read(104, flight=None), read(106, flight=None, r=None)):
            self.assertEqual(tracker["flight_key"](plane), tracker["flight_key"](first))
            self.assertFalse(plane.has_callsign)
        self.assertEqual(read(108, hex="a00001").flightNum, "N963AT")
        self.assertEqual(read(110, flight="DAL123").flightNum, "DAL123")
        self.assertEqual(read(112).flightNum, "DAL123")
        self.assertEqual(read(171).flightNum, "DAL123")
        read(172, flight="DAL123")
        self.assertEqual(read(173, r="N100AA").flightNum, "N100AA")

    def test_hidden_aircraft_returns_without_altitude(self):
        cache = AircraftHistory()
        entry = dict(AIRCRAFT, type="adsb_icao", hex="ab786d", flight="N8380C",
                     r="N8380C", alt_baro=2000, seen=47.886)

        def read(now):
            return parse_planes({"now": now, "aircraft": [entry]}, (0, 0), live_cache=cache)

        self.assertEqual(read(100)[0].altitude, 2000)
        entry["seen"] = 59.886
        self.assertEqual(read(112), [])
        del entry["alt_baro"]
        entry.update(seen=8.432, lon=0.03)
        plane, = read(130)
        self.assertEqual((plane.altitude, plane.lon), (2000, 0.03))
        self.assertTrue(plane.altitude_cached)
        self.assertFalse(plane.position_cached)
        entry["seen"] = 0
        self.assertEqual(read(1040)[0].altitude, "")

    def test_callsign_expires_separately_and_explicit_clear_wins(self):
        cache = AircraftHistory()
        def read(now, flight=None):
            entry = dict(AIRCRAFT, hex="abc123", r="N123", flight=flight)
            return parse_planes({"now": now, "aircraft": [entry]}, (0, 0), live_cache=cache)[0]

        read(100, "UAL123")
        self.assertEqual(read(700).flightNum, "UAL123")
        self.assertEqual(read(701).flightNum, "N123")
        for value in ("@@@@@@@@", "   "):
            read(702, "UAL456")
            self.assertEqual(read(703, value).flightNum, "N123")
            self.assertEqual(read(704).flightNum, "N123")

    def test_live_adsb_ranking_and_cached_fields(self):
        cache = AircraftHistory()
        near = dict(AIRCRAFT, type="adsb_icao", hex="AbC123", seen=2)
        far = dict(AIRCRAFT, type="adsb_icao", flight="UAL456", hex="aaaaaa", lon=0.1)

        def closest(now):
            planes = parse_planes({"now": now, "aircraft": [near, far]}, (0, 0),
                                  live_cache=cache)
            return min(planes, key=lambda plane: plane.distance)

        self.assertFalse(closest(100).altitude_cached)
        del near["alt_baro"]
        near.update(hex="abc123", seen=0)
        plane = closest(102)
        self.assertEqual((plane.flightNum, plane.altitude), ("UAL123", 3000))
        self.assertTrue(plane.altitude_cached)
        del near["lat"], near["lon"]
        self.assertTrue(closest(140).position_cached)
        self.assertEqual(closest(178).altitude, 3000)
        near["seen"] = 59
        self.assertEqual(closest(237).flightNum, "UAL456")
        self.assertIn("abc123", cache)
        self.assertEqual(closest(1079).flightNum, "UAL456")
        self.assertNotIn("abc123", cache)

    def test_live_source_filter_and_missing_fields(self):
        cache = AircraftHistory()
        def parse(**values):
            entry = dict(AIRCRAFT, **values)
            return parse_planes({"now": 100, "aircraft": [entry]}, (0, 0), live_cache=cache)

        for source in ("mode_s", "mlat", "tisb_icao", "adsr_icao"):
            self.assertFalse(parse(type=source))
        self.assertFalse(parse(type="adsb_icao", mlat=["lat", "lon"]))
        plane, = parse(type="adsb_icao", flight="", r="N100", alt_baro=None, alt_geom=2200)
        self.assertEqual((plane.flightNum, plane.altitude), ("N100", 2200))
        plane, = parse(type="adsb_icao", flight="", hex="abcdef", alt_baro=None)
        self.assertEqual((plane.flightNum, plane.altitude), ("ABCDEF", ""))
        remaining, = parse(type="adsb_icao", hex="000001", lat=None, lon=None)
        self.assertEqual(remaining.hex_code, "abcdef")
        self.assertEqual(parse(type="adsb_icao", hex="abcdef", alt_baro="ground")[0].altitude, "ground")

    def test_spherical_distance_matches_dashboard_order(self):
        east = dict(AIRCRAFT, flight="EAST", lat=0, lon=0.0999)
        north = dict(AIRCRAFT, flight="NORTH", lat=0.1, lon=0)
        planes = parse_planes({"now": 100, "aircraft": [north, east]}, (0, 0), live_cache=AircraftHistory())
        self.assertEqual(min(planes, key=lambda p: p.distance).flightNum, "EAST")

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
