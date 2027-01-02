from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from override_files import prepare_overrides


class OverrideFileTests(unittest.TestCase):
    def test_aircraft_names_seeded_once(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            names = prepare_overrides(root) / "aircraftName.csv"
            example = Path(__file__).resolve().parents[1] / "overrides/aircraftName.example.csv"
            self.assertEqual(names.read_bytes(), example.read_bytes())
            names.write_text("match,replacement\n")
            prepare_overrides(root)
            self.assertEqual(names.read_text(), "match,replacement\n")

    def test_split_preserves_blank_brands_and_optional_fields(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "reglist.csv").write_text(
                "reg,operator,brand,override,logo_key\n"
                "N11002,SKW,UAL,\nN11003,RPA,,\nN11000,,,Example Airways,example\n"
            )
            folder = prepare_overrides(root)
            prepare_overrides(root)
            self.assertEqual((folder / "regional.csv").read_text(),
                             "reg,operator,brand\nN11002,SKW,UAL\nN11003,RPA,\n")
            self.assertEqual((folder / "registration.csv").read_text(),
                             "reg,name,logo\nN11000,Example Airways,example\n")

    def test_new_files_only_contain_example_headers(self):
        with TemporaryDirectory() as tmp:
            folder = prepare_overrides(Path(tmp))
            examples = Path(__file__).resolve().parents[1] / "overrides"
            for name in ("airportCode", "flightNumber", "regional", "registration"):
                example = examples / f"{name}.example.csv"
                header = example.read_text(encoding="utf-8-sig").splitlines()[0]
                self.assertEqual((folder / f"{name}.csv").read_text(), header + "\n")

    def test_migration_preserves_existing_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "flightOverride.csv"
            data = b"callsign,flight\r\nVIR46K,VS46\r\n"
            old.write_bytes(data)
            current = prepare_overrides(root) / "flightNumber.csv"
            self.assertFalse(old.exists())
            old.write_bytes(b"callsign,flight\n")
            prepare_overrides(root)
            self.assertEqual(current.read_bytes(), data)
            self.assertTrue(old.exists())
