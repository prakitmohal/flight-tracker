"""Compare ADS-B identifiers without losing the feeder's display spelling."""

import csv
import re
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _registration_formats():
    path = (Path(__file__).parent / "standing-data" / "registration-prefixes"
            / "schema-01" / "reg-prefixes.csv")
    patterns = []
    try:
        with path.open(encoding="utf-8-sig", newline="") as source:
            for row in csv.DictReader(source):
                # The standing data uses .NET named groups. Only a match is needed.
                pattern = row.get("DecodeNoHyphenRegex") or ""
                try:
                    patterns.append(re.compile(pattern.replace("(?<code>", "(?:")))
                except re.error:
                    continue
    except OSError:
        return ()
    return patterns


def matches_registration_format(key):
    return any(pattern.fullmatch(key) for pattern in _registration_formats())


def unpadded_flight(callsign):
    """Keep the three-letter operator, at least one digit and any suffix."""
    return re.sub(r"^([A-Za-z]{3})0+(?=[0-9])", r"\1", callsign)


def registration_key(value):
    return "".join((value or "").split()).replace("-", "").upper()


def is_registration(ident, registration):
    key = registration_key(registration)
    return bool(key) and (not (ident or "").strip() or registration_key(ident) == key)


def is_flight_number(ident, registration):
    return bool((ident or "").strip()) and not is_registration(ident, registration)
