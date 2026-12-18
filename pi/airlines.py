import csv
from pathlib import Path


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

# Callsign prefix -> (display name, boarding-pass code, optional logo override).
CALLSIGN_AIRLINES = {
    "AAL": ("American Airlines",                "AA", None),
    "AAY": ("Allegiant Air",                    "G4", None),
    "ACA": ("Air Canada",                       "AC", None),
    "ASH": ("Mesa DBA United Express",          "UA", None),  # Mesa operates for United
    "ASA": ("Alaska Airlines",                  "AS", None),
    "BAW": ("British Airways",                  "BA", None),
    "DAL": ("Delta Air Lines",                  "DL", None),
    "EDV": ("Endeavor DBA Delta Connection",    "DL", "DAL"),  # Endeavor Air is owned by Delta
    "ENY": ("Envoy DBA American Eagle",         "AA", "AAL"),  # Envoy is owned by American
    "FDX": ("FedEx Express",                    "FX", None),
    "FDY": ("Southern Airways Express",         "9X", None),
    "FFT": ("Frontier Airlines",                "F9", None),
    "FLE": ("Flair Airlines",                   "F8", None),
    "GJS": ("GoJet DBA United Express"          "UA", None),  # GoJet operates for United
    "JBU": ("JetBlue Airways",                  "B6", None),
    "JIA": ("PSA DBA American Eagle",           "AA", "AAL"),  # PSA Airlines is owned by American
    "JZA": ("Jazz DBA Air Canada Express",      "AC8", "ACA"),  # Jazz Aviation operates Air Canada flights
    "LBQ": ("Quest Diagnostics",                None, None),
    "MXY": ("Breeze Airways",                   "MX", None),
    "PDT": ("Piedmont DBA American Eagle",      "AA", "AAL"),  # Piedmont is owned by American
    "QXE": ("Horizon Air DBA Alaska Horizon",   "AS", "ASA"),  # Horizon Air is owned by Alaska
    "ROU": ("Air Canada Rouge",                 "AC", None),
    "SCX": ("Sun Country Airlines",             "SY", None),
    "SWA": ("Southwest Airlines",               "WN", None),
    "TSC": ("Air Transat",                      "TS", None),
    "UCA": ("CommuteAir DBA United Express"     "UA", None),  # CommuteAir operates for United
    "UAL": ("United Airlines",                  "UA", None),
    "UPS": ("UPS Airlines",                     "5X", None),
    "WJA": ("WestJet",                          "WS", None),
}

def display_airline(callsign, owner=None, registration=None):
    """Return a known airline, using the owner only when the callsign is unknown."""
    prefix = callsign[:3].upper()
    partner = _partner_airline(callsign, registration)
    if partner:
        return partner[0]
    if prefix in PARTNER_AIRLINES:
        return "Republic Airways" if prefix == "RPA" else "SkyWest Airlines"

    airline = CALLSIGN_AIRLINES.get(prefix)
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
    airline = CALLSIGN_AIRLINES.get(prefix)
    ticket = partner[1] if partner else (airline[1] if airline else None)
    return (ticket + flight_suffix) if ticket else callsign
