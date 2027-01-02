"""Apply local aircraft description rules to the board and marquee."""
import csv

from override_files import OVERRIDES, read_rows

NAME_FILE = OVERRIDES / "aircraftName.csv"
_rules = []


def reload_names():
    global _rules
    rules = []
    for row in read_rows(NAME_FILE, ("match", "replacement")):
        if not row["match"]:
            raise ValueError("aircraft name match cannot be empty")
        rules.append((row["match"].upper(), row["replacement"].upper()))
    _rules = rules


try:
    reload_names()
except (OSError, ValueError, csv.Error) as exc:
    print(f"Could not load {NAME_FILE.name}:", exc)


def display_name(name):
    if not name:
        return name

    cleaned = name.strip().upper()
    # Each row runs once, so replacements cannot loop back on themselves.
    for match, replacement in _rules:
        if cleaned.startswith(match):
            cleaned = (replacement + cleaned[len(match):]).strip()
        elif cleaned.endswith(match):
            cleaned = (cleaned[:-len(match)] + replacement).strip()
    return cleaned
