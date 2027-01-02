from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

import aircraft_names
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
        self.names = self.root / "aircraftName.csv"
        for change in (
            patch.multiple(aircraft_names, NAME_FILE=self.names, _rules=[]),
            patch.multiple(airlines, OVERRIDES=self.root, FLIGHT_OVERRIDES={},
                           REGIONAL={}, REGISTRATIONS={}, BRANDING={}),
            patch.multiple(routes, ROUTE_OVERRIDE_FILE=self.codes, _route_overrides={}),
            patch.object(renderer, "LOGO_DIR", self.logos),
        ):
            change.start()
            self.addCleanup(change.stop)
        self.addCleanup(renderer._airline_logo.cache_clear)
        self.files = DisplayFiles()
        self.files.poll(0)

    def test_daily_vrs_refresh_replaces_airlines_after_pull(self):
        table = self.root / "airlines.csv"
        def download():
            table.write_text("ICAO,Name,IATA\nXYZ,Updated Airline,XY\n")

        with (patch.object(airlines, "AIRLINE_FILE", table),
              patch.object(airlines, "AIRLINES", {"OLD": ("Old Airline", "OA")}),
              patch.multiple(routes, _last_pull=0, _routes={}),
              patch("routes._pull", side_effect=download) as pull,
              patch("routes._load_airports"), patch("aircraft_icons.refresh_flags")):
            routes.lookup_route("XYZ123", 0, 0)
            self.assertEqual(airlines.display_airline("XYZ123"), "Updated Airline")
            self.assertEqual(airlines.display_flight("XYZ123"), "XY123")
            self.assertNotIn("OLD", airlines.AIRLINES)
            routes.lookup_route("XYZ123", 0, 0)
            pull.assert_called_once()

    def test_bad_vrs_refresh_preserves_previous_dictionary(self):
        table = self.root / "airlines.csv"
        old = {"XYZ": ("Previous Airline", "XY")}
        with (patch.object(airlines, "AIRLINE_FILE", table),
              patch.object(airlines, "AIRLINES", old)):
            for data in (None, "ICAO,Name,IATA\n", "ICAO,Name,IATA\nXYZ,New,XX\nBAD,Partial\n"):
                if data is not None:
                    table.write_text(data)
                airlines.reload_airlines()
                self.assertIs(airlines.AIRLINES, old)

    def test_aircraft_name_reload(self):
        self.names.write_text("match,replacement\nBoeing,\n(long wing),\nCessna Aircraft Company,Cessna\n")
        self.assertTrue(self.files.poll(30))
        display = aircraft_names.display_name
        self.assertEqual(display("BOEING 737 (long wing)"), "737")
        self.assertEqual(display("BOEING737"), "737")
        self.assertEqual(display("cessna aircraft company 172"), "CESSNA 172")
        self.assertEqual(display("A Boeing MODEL"), "A BOEING MODEL")
        self.names.write_text("match,replacement\nBoeing,B\n,invalid\n")
        self.assertFalse(self.files.poll(60))
        self.assertEqual(display("Boeing 737"), "737")
        self.names.write_text("match,replacement\n")
        self.assertTrue(self.files.poll(90))
        self.assertEqual(display("Boeing 737"), "BOEING 737")

    def test_refresh_all_overrides_without_vrs_update(self):
        (self.root / "branding.csv").write_text(
            "operator,brand,name,flightPrefix,logo\nSKW,UAL,SkyWest DBA United Express,UA,UAL\n")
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

    def test_display_offset_and_validation(self):
        path = self.root / "branding.csv"
        header = "operator,brand,name,flightPrefix,logo,flightOffset\n"
        path.write_text(header + "JZA,,Jazz,AC,ACA,8000\nXYZ,,Other,XY,XYZ,\n")
        self.assertTrue(self.files.poll(30))
        for number, expected in (("1", "8001"), ("51", "8051"), ("836", "8836"),
                                 ("999", "8999"), ("0", "0"), ("1000", "1000"),
                                 ("7951", "7951"), ("8836", "8836"), ("83A", "83A")):
            self.assertEqual(airlines.display_flight("JZA" + number), "AC" + expected)
        self.assertEqual(airlines.display_flight("XYZ836"), "XY836")
        self.assertEqual(airlines.logo_code("JZA836"), "ACA")
        self.assertEqual(airlines.display_flight("JZA836", "JZA836"), "JZA836")
        with patch.dict(airlines.FLIGHT_OVERRIDES, JZA836="AC123"):
            self.assertEqual(airlines.display_flight("JZA836"), "AC123")
        path.write_text(header + "JZA,,Jazz,AC,ACA,bad\n")
        self.assertFalse(self.files.poll(60))
        self.assertEqual(airlines.display_flight("JZA836"), "AC8836")

    def test_branding_priority_and_reload(self):
        path = self.root / "branding.csv"
        header = "operator,brand,name,flightPrefix,logo\n"
        default = "xyz,,Default,xy,xyz\n"
        path.write_text(header + default + "XYZ,abc,Partner,ab,abc\n")
        (self.root / "regional.csv").write_text(
            "reg,operator,brand\nN1,XYZ,ABC\nN2,OTHER,ABC\nN3,XYZ,\n")
        self.files.poll(30)

        def displayed(reg):
            return (airlines.display_airline("XYZ42", registration=reg),
                    airlines.display_flight("XYZ42", reg), airlines.logo_code("XYZ42", reg))

        self.assertEqual(displayed("N1"), ("Partner", "AB42", "ABC"))
        for reg in ("N2", "N3", None):
            self.assertEqual(displayed(reg), ("Default", "XY42", "XYZ"))
        path.write_text(header + default + default)
        self.assertFalse(self.files.poll(60))
        self.assertEqual(displayed("N1"), ("Partner", "AB42", "ABC"))
        path.write_text(header + default)
        self.assertTrue(self.files.poll(90))
        self.assertEqual(displayed("N1"), ("Default", "XY42", "XYZ"))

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
