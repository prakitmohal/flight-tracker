"""Build fallback matrix logos from local VRS standing data."""
import csv
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).parent
DATA = ROOT / "standing-data"


def _rows(path):
    try:
        with path.open(encoding="utf-8-sig", newline="") as source:
            yield from csv.DictReader(source)
    except (OSError, UnicodeError, csv.Error):
        return


@lru_cache(maxsize=1)
def _models():
    models = {}
    for path in (DATA / "model-type" / "schema-01").glob("*.csv"):
        for row in _rows(path):
            if row.get("IsActive") != "1":
                continue
            if row.get("SpeciesCode") in {"H", "G", "T"}:
                kind = "heli"
            elif row.get("EngineTypeCode") in {"P", "T", "E"}:
                kind = "prop"
            else:
                kind = "jet"
            models[row.get("ICAO")] = kind
    return models


@lru_cache(maxsize=1)
def _blocks():
    blocks = []
    for row in _rows(DATA / "code-blocks/schema-01/code-blocks.csv"):
        try:
            start, end = int(row["Start"], 16), int(row["Finish"], 16)
        except (KeyError, TypeError, ValueError):
            continue
        country = row.get("CountryISO2") or ""
        blocks.append((start, end, country, row.get("IsMilitary") == "1"))
    # Military subranges overlap larger national allocations.
    return sorted(blocks, key=lambda block: block[1] - block[0])


def clear_data_cache():
    _models.cache_clear()
    _blocks.cache_clear()
    _allocation.cache_clear()


@lru_cache(maxsize=512)
def _allocation(hex_code):
    if re.fullmatch(r"[0-9a-fA-F]{6}", hex_code):
        address = int(hex_code, 16)
        for start, end, country, military in _blocks():
            if start <= address <= end:
                return country, military
    return "", False


def fallback(type_code, hex_code):
    kind = _models().get(type_code.strip().upper(), "jet")
    country, military = _allocation(hex_code.strip())
    return _compose("military" if military else "civilian", kind, country)


@lru_cache(maxsize=64)
def _compose(role, kind, country):
    logo = Image.new("RGB", (34, 34))
    top = 6
    if re.fullmatch("[A-Z]{2}", country):
        try:
            with Image.open(ROOT / "flags" / f"{country}.png") as flag:
                if flag.size == (20, 11):
                    logo.paste(flag.convert("RGB"), (7, 23))
                    top = 0
        except OSError:
            pass
    try:
        with Image.open(ROOT / "aircraft-icons" / f"{role}-{kind}.png") as icon:
            logo.paste(icon.convert("RGB"), (0, top))
    except OSError:
        return None
    return logo
