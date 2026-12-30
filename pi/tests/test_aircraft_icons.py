import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import aircraft_icons as icons
import renderer
from tests.test_rendering import tracker


class IconTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        data = patch.object(icons, "DATA", root)
        data.start()
        self.addCleanup(data.stop)
        icons.clear_data_cache()
        self.addCleanup(icons.clear_data_cache)
        models = root / "model-type/schema-01"
        models.mkdir(parents=True)
        (models / "types.csv").write_text(
            "ICAO,SpeciesCode,EngineTypeCode,IsActive\n"
            "B752,L,J,1\nC172,L,P,1\nC130,L,T,1\nH60,H,T,1\nR44,H,P,1\n")
        blocks = root / "code-blocks/schema-01"
        blocks.mkdir(parents=True)
        (blocks / "code-blocks.csv").write_text(
            "Start,Finish,CountryISO2,IsMilitary\n"
            "A00000,AFFFFF,US,0\nADF800,ADFFFF,US,1\n"
            "C00000,C3FFFF,CA,0\nC20000,C3FFFF,CA,1\n")

    def test_artwork_and_nested_allocations(self):
        for address, country, role in [
            ("a00000", "US", "civilian"), ("adfeba", "US", "military"),
            ("c01442", "CA", "civilian"), ("c20000", "CA", "military"),
        ]:
            for code, kind in [("B752", "jet"), ("C172", "prop"), ("C130", "prop"),
                               ("H60", "heli"), ("R44", "heli")]:
                with self.subTest(code=code, address=address):
                    result = icons.fallback(code, address)
                    expected = Image.new("RGB", (34, 34))
                    with Image.open(icons.ROOT / "aircraft-icons" / f"{role}-{kind}.png") as icon:
                        expected.paste(icon, (0, 0))
                    with Image.open(icons.ROOT / "flags" / f"{country}.png") as flag:
                        expected.paste(flag, (7, 23))
                    self.assertEqual(result.tobytes(), expected.tobytes())

    def test_unknown_centered_and_non_icao_address_ignored(self):
        result = icons.fallback("", "~adfeba")
        with Image.open(icons.ROOT / "aircraft-icons/civilian-jet.png") as icon:
            self.assertEqual(result.crop((0, 6, 34, 28)).tobytes(), icon.tobytes())
        self.assertIsNone(result.crop((0, 28, 34, 34)).getbbox())

    def test_logo_priority_and_preview(self):
        message = tracker["Message"]("ZZZ1", 3000, "Test", "C-32A", "", "",
                                     120, "99-0004", 2, 180, None, "B752", "adfeba")
        with patch("renderer._airline_logo") as custom:
            self.assertIs(renderer.load_logo(message), custom.return_value)
            custom.return_value = None
            preview = renderer.render(message)
            self.assertEqual(preview.crop((1, 1, 35, 35)).tobytes(),
                             icons.fallback("B752", "adfeba").tobytes())
