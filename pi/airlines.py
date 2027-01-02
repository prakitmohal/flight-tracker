import csv
from pathlib import Path

from identifiers import is_registration, matches_registration_format, registration_key
from override_files import OVERRIDES, read_rows


def _load_airlines(filename=None):
    if filename is None:
        filename = (
            Path(__file__).parent
            / "standing-data"
            / "airlines"
            / "schema-01"
            / "airlines.csv"
        )
    try:
        csv_file = filename.open(encoding="utf-8-sig", newline="")
    except FileNotFoundError:
        return {}

    with csv_file:
        return {
            row["ICAO"].strip().upper(): (row["Name"].strip(), row["IATA"].strip())
            for row in csv.DictReader(csv_file)
            if row.get("ICAO") and row.get("Name")
        }


AIRLINES = _load_airlines()


def reload_override(filename):
    global FLIGHT_OVERRIDES, REGIONAL, REGISTRATIONS
    path = OVERRIDES / filename
    if filename == "flightNumber.csv":
        FLIGHT_OVERRIDES = {
            row["callsign"].upper(): row["flight"].upper()
            for row in read_rows(path, ("callsign", "flight"))
            if row["callsign"] and row["flight"]
        }
    elif filename == "regional.csv":
        REGIONAL = {
            registration_key(row["reg"]): row
            for row in read_rows(path, ("reg", "operator", "brand")) if row["reg"]
        }
    elif filename == "registration.csv":
        REGISTRATIONS = {
            registration_key(row["reg"]): row
            for row in read_rows(path, ("reg", "name", "logo")) if row["reg"]
        }


OVERRIDE_NAMES = ("flightNumber.csv", "regional.csv", "registration.csv")
FLIGHT_OVERRIDES, REGIONAL, REGISTRATIONS = {}, {}, {}
for filename in OVERRIDE_NAMES:
    try:
        reload_override(filename)
    except (OSError, ValueError, csv.Error) as exc:
        print(f"Could not load {filename}:", exc)


PARTNER_AIRLINES = {
    "RPA": {
        "AAL": ("Republic DBA American Eagle", "AA", "AAL"),
        "DAL": ("Republic DBA Delta Connection", "DL", "DAL"),
        "UAL": ("Republic DBA United Express", "UA", "UAL"),
    },
    "SKW": {
        "AAL": ("SkyWest DBA American Eagle", "AA", "AAL"),
        "DAL": ("SkyWest DBA Delta Connection", "DL", "DAL"),
        "UAL": ("SkyWest DBA United Express", "UA", "UAL"),
        "ASA": ("SkyWest DBA Alaska SkyWest", "AS", "ASA"),
    },
}


def _partner_airline(callsign, registration):
    prefix = callsign[:3].upper()
    if not registration:
        return None

    record = REGIONAL.get(registration_key(registration))
    if not record or record["operator"].upper() != prefix:
        return None

    return PARTNER_AIRLINES.get(prefix, {}).get(record["brand"].upper())

# Callsign prefix -> (display name, boarding-pass code, logo code).
CALLSIGN_AIRLINES = {
    "ASH": ("Mesa DBA United Express",          "UA", "UAL"),  # Mesa operates for United
    "EDV": ("Endeavor DBA Delta Connection",    "DL", "DAL"),  # Endeavor Air is owned by Delta
    "ENY": ("Envoy DBA American Eagle",         "AA", "AAL"),  # Envoy is owned by American
    "GJS": ("GoJet DBA United Express",         "UA", "UAL"),  # GoJet operates for United
    "JIA": ("PSA DBA American Eagle",           "AA", "AAL"),  # PSA Airlines is owned by American
    "JZA": ("Jazz DBA Air Canada Express",      "AC", "ACA"),  # Jazz Aviation operates Air Canada flights
    "PDT": ("Piedmont DBA American Eagle",      "AA", "AAL"),  # Piedmont is owned by American
    "ROU": ("Air Canada Rouge",                 "AC", "ROU"),  # Air Canada Rouge uses AC's code
    "QXE": ("Horizon Air DBA Alaska Horizon",   "AS", "ASA"),  # Horizon Air is owned by Alaska
    "UCA": ("CommuteAir DBA United Express",    "UA", "UAL"),  # CommuteAir operates for United
}


def _ambiguous_callsign(callsign, registration):
    # Only suppress prefix guesses. A known full callsign takes priority.
    import routes

    ident = callsign.strip().upper()
    key = registration_key(ident)
    return (bool(registration_key(registration)) and key.isalpha()
            and ident not in FLIGHT_OVERRIDES
            and matches_registration_format(key)
            and not routes.has_callsign(ident))


def display_airline(callsign, owner=None, registration=None):
    """Return a known airline, using the owner only when the callsign is unknown."""
    prefix = callsign[:3].upper()
    record = REGISTRATIONS.get(registration_key(registration))
    if record and record["name"]:
        return record["name"]
    if is_registration(callsign, registration):
        return (owner or "").strip()

    partner = _partner_airline(callsign, registration)
    if partner:
        return partner[0]
    if _ambiguous_callsign(callsign, registration):
        return ""
    airline = CALLSIGN_AIRLINES.get(prefix)
    if airline:
        return airline[0]
    airline = AIRLINES.get(prefix)
    if airline:
        return airline[0]
    owner_name = (owner or "").strip()
    return owner_name or prefix


def logo_code(callsign, registration=None):
    prefix = callsign[:3].upper()
    record = REGISTRATIONS.get(registration_key(registration))
    if record and record["logo"]:
        return record["logo"]
    if is_registration(callsign, registration):
        return ""

    partner = _partner_airline(callsign, registration)
    if partner:
        return partner[2]
    if _ambiguous_callsign(callsign, registration):
        return ""
    airline = CALLSIGN_AIRLINES.get(prefix)
    return airline[2] if airline and airline[2] else prefix


def display_flight(callsign, registration=None):
    if is_registration(callsign, registration):
        return registration.strip()
    override = FLIGHT_OVERRIDES.get(callsign.strip().upper())
    if override:
        return override
    prefix = callsign[:3].upper()
    flight_suffix = callsign[3:]
    if not flight_suffix or not flight_suffix[0].isdigit():
        return callsign

    partner = _partner_airline(callsign, registration)
    airline = CALLSIGN_AIRLINES.get(prefix)
    airline_data = AIRLINES.get(prefix)
    if partner:
        ticket = partner[1]
    elif airline:
        ticket = airline[1]
    else:
        ticket = airline_data[1] if airline_data else None
    return (ticket + flight_suffix) if ticket else callsign
