from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

import airlines
from display_files import DisplayFiles
import renderer
import routes


class DisplayFileTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.logos = self.root / "logos"
        self.logos.mkdir()
        self.codes = self.root / "airportCode.csv"
        for change in (
            patch.multiple(airlines, OVERRIDES=self.root, FLIGHT_OVERRIDES={},
                           REGIONAL={}, REGISTRATIONS={}),
            patch.multiple(routes, ROUTE_OVERRIDE_FILE=self.codes, _route_overrides={}),
            patch.object(renderer, "LOGO_DIR", self.logos),
        ):
            change.start()
            self.addCleanup(change.stop)
        self.addCleanup(renderer._airline_logo.cache_clear)
        self.files = DisplayFiles()
        self.files.poll(0)

    def test_refresh_all_overrides_without_vrs_update(self):
        (self.root / "flightNumber.csv").write_text("callsign,flight\nVIR46K,VS46\n")
        (self.root / "registration.csv").write_text("reg,name,logo\nN123,Example,custom\n")
        (self.root / "regional.csv").write_text("reg,operator,brand\nN456,SKW,UAL\n")
        self.codes.write_text("code,override\nJFK,NYC\n")
        self.assertFalse(self.files.poll(29))
        self.assertNotIn("VIR46K", airlines.FLIGHT_OVERRIDES)
        with patch("routes.init") as init:
            self.assertTrue(self.files.poll(30))
            init.assert_not_called()
        self.assertEqual(airlines.display_flight("VIR46K"), "VS46")
        self.assertEqual(airlines.display_airline("N123", registration="N123"), "Example")
        self.assertEqual(airlines.logo_code("N123", "N123"), "custom")
        self.assertEqual(airlines.logo_code("SKW123", "N456"), "UAL")
        self.assertEqual(routes.apply_overrides("JFK", "ORD"), ("NYC", "ORD"))
        self.assertFalse(self.files.poll(60))
        self.codes.unlink()
        self.assertTrue(self.files.poll(90))
        self.assertEqual(routes.apply_overrides("JFK", "ORD"), ("JFK", "ORD"))

    def test_incomplete_save_keeps_previous_values(self):
        self.codes.write_text("code,override\nJFK,NYC\n")
        self.files.poll(30)
        self.codes.write_text("code,override\nJFK\n")
        self.assertFalse(self.files.poll(60))
        self.assertEqual(routes.apply_overrides("JFK", ""), ("NYC", ""))
        self.codes.write_text("code,override\nJFK,NEW\n")
        self.assertTrue(self.files.poll(90))
        self.assertEqual(routes.apply_overrides("JFK", ""), ("NEW", ""))

    def test_cached_logo_miss_replacement_and_removal(self):
        path = self.logos / "example.png"
        self.assertIsNone(renderer._airline_logo("EXAMPLE"))
        Image.new("RGB", (8, 8), "red").save(path)
        self.assertTrue(self.files.poll(30))
        self.assertEqual(renderer._airline_logo("EXAMPLE").getpixel((15, 15)), (255, 0, 0))
        Image.new("RGB", (34, 34), "blue").save(path)
        self.assertTrue(self.files.poll(60))
        self.assertEqual(renderer._airline_logo("EXAMPLE").getpixel((15, 15)), (0, 0, 255))
        path.unlink()
        self.assertTrue(self.files.poll(90))
        self.assertIsNone(renderer._airline_logo("EXAMPLE"))
