# TODO: Resolve RPA/SKW ticket codes without inferring the carrier from aircraft ownership.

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

def display_airline(callsign, owner=None):
    """Returns the known airline for a callsign, falling back to the aircraft owner."""
    prefix = callsign[:3].upper()
    airline = CALLSIGN_AIRLINES.get(prefix)
    if airline:
        return airline[0]
    owner_name = (owner or "").strip()
    return owner_name or prefix

def logo_code(callsign):
    prefix = callsign[:3].upper()
    airline = CALLSIGN_AIRLINES.get(prefix)
    return airline[2] if airline and airline[2] else prefix

def display_flight(callsign):
    prefix = callsign[:3].upper()
    flight_suffix = callsign[3:]
    if not flight_suffix or not flight_suffix[0].isdigit():
        return callsign

    airline = CALLSIGN_AIRLINES.get(prefix)
    ticket = airline[1] if airline else None
    return (ticket + flight_suffix) if ticket else callsign
