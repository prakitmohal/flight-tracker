import csv
from pathlib import Path


def _load_airlines():
    filename = (
        Path(__file__).parent
        / "standing-data"
        / "airlines"
        / "schema-01"
        / "airlines.csv"
    )
    with filename.open(encoding="utf-8-sig", newline="") as csv_file:
        return {
            row["ICAO"].strip().upper(): (row["Name"].strip(), row["IATA"].strip())
            for row in csv.DictReader(csv_file)
            if row.get("ICAO") and row.get("Name")
        }


AIRLINES = _load_airlines()


def _load_registration_airlines(filename):
    with Path(__file__).with_name(filename).open(newline="") as csv_file:
        return {
            row["Reg"].strip().upper(): (row["Airline"] or "").strip().upper()
            for row in csv.DictReader(csv_file)
            if row.get("Reg")
        }


REGISTRATION_AIRLINES = {
    "RPA": _load_registration_airlines("republic.csv"),
    "SKW": _load_registration_airlines("skywest.csv"),
}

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
    registrations = REGISTRATION_AIRLINES.get(prefix)
    if not registrations or not registration:
        return None

    airline_code = registrations.get(registration.strip().upper())
    return PARTNER_AIRLINES.get(prefix, {}).get(airline_code)

# Callsign prefix -> (display name, boarding-pass code, logo code).
CALLSIGN_AIRLINES = {
    "ASH": ("Mesa DBA United Express",          "UA", "UAL"),  # Mesa operates for United
    "EDV": ("Endeavor DBA Delta Connection",    "DL", "DAL"),  # Endeavor Air is owned by Delta
    "ENY": ("American Airlines",                "AA", "AAL"),  # Envoy operates for American
    "GJS": ("GoJet DBA United Express",         "UA", "UAL"),  # GoJet operates for United
    "JIA": ("PSA DBA American Eagle",           "AA", "AAL"),  # PSA Airlines is owned by American
    "JZA": ("Jazz DBA Air Canada Express",      "AC", "ACA"),  # Jazz Aviation operates Air Canada flights
    "PDT": ("Piedmont DBA American Eagle",      "AA", "AAL"),  # Piedmont is owned by American
    "QXE": ("Horizon Air DBA Alaska Horizon",   "AS", "ASA"),  # Horizon Air is owned by Alaska
    "UCA": ("CommuteAir DBA United Express",    "UA", "UAL"),  # CommuteAir operates for United
}


def display_airline(callsign, owner=None, registration=None):
    """Return a known airline, using the owner only when the callsign is unknown."""
    prefix = callsign[:3].upper()
    partner = _partner_airline(callsign, registration)
    if partner:
        return partner[0]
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
    partner = _partner_airline(callsign, registration)
    if partner:
        return partner[2]
    airline = CALLSIGN_AIRLINES.get(prefix)
    return airline[2] if airline and airline[2] else prefix


def display_flight(callsign, registration=None):
    prefix = callsign[:3].upper()
    flight_suffix = callsign[3:]
    if not flight_suffix or not flight_suffix[0].isdigit():
        return callsign

    partner = _partner_airline(callsign, registration)
    if prefix in PARTNER_AIRLINES and not partner:
        return callsign

    airline = CALLSIGN_AIRLINES.get(prefix)
    airline_data = AIRLINES.get(prefix)
    if partner:
        ticket = partner[1]
    elif airline:
        ticket = airline[1]
    else:
        ticket = airline_data[1] if airline_data else None
    return (ticket + flight_suffix) if ticket else callsign
