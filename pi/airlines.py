# this is maddening
# AA owns Envoy, PSA, Piedmont
# DL owns Endeavor
# AS owns Horizon

# AA uses Republic and SkyWest
# DL uses Republic and SkyWest
# UA uses CommuteAir, GoJet, Mesa (which is owned by Republic WTF?), Republic, and SkyWest
# AS uses SkyWest

# Regionals that fly for exactly one mainline airline.
# callsign prefix -> (logo file code, ticket code shown on the board)
SINGLE = {
    "JIA": ("AAL", "AA"),   # PSA Airlines - owned by AA
    "PDT": ("AAL", "AA"),   # Piedmont - owned by AA
    "ENY": ("AAL", "AA"),   # Envoy - owned by AA
    "EDV": ("DAL", "DL"),   # Endeavor Air - owned by DL
    "QXE": ("ASA", "AS"),   # Horizon Air - owned by AS
    "UCA": ("UCA", "UA"),   # CommuteAir - Exclusive to UA
    "GJS": ("GJS", "UA"),   # GoJet - Exclusive to UA
    "ASH": ("ASH", "UA"),   # Mesa - Exclusive to UA
    "JZA": ("ACA", None),  # Jazz Aviation (Air Canada)
}

# Regionals that fly for several airlines: the brand comes from the aircraft's owner
MULTI = {"RPA", "SKW"}   # Republic, SkyWest

# keyword in the owner name -> (logo file code, ticket code)
OWNER_BRANDS = [
    ("DELTA",    "DAL", "DL"),
    ("UNITED",   "UAL", "UA"),
    ("AMERICAN", "AAL", "AA"),
    ("ALASKA",   "ASA", "AS"),
]

# Common callsign prefixes override the aircraft owner's registered name.
PREFIX_AIRLINES = {
    "AAL": "American Airlines",
    "ACA": "Air Canada",
    "AAY": "Allegiant Air",
    "ASA": "Alaska Airlines",
    "BAW": "British Airways",
    "DAL": "Delta Air Lines",
    "FDX": "FedEx Express",
    "FDY": "Southern Airways Express",
    "FFT": "Frontier Airlines",
    "JBU": "JetBlue Airways",
    "JZA": "Air Canada",
    "LBQ": "Quest Diagnostics",
    "ROU": "Air Canada Rouge",
    "SWA": "Southwest Airlines",
    "UAL": "United Airlines",
    "UPS": "UPS Airlines",
    "WJA": "WestJet",
}

TICKET_AIRLINES = {
    "AA": "American Airlines",
    "AC": "Air Canada",
    "AS": "Alaska Airlines",
    "DL": "Delta Air Lines",
    "UA": "United Airlines",
}

OWNER_DISPLAY_NAME_PREFIXES = {
    "CENTER FOR EMERGENCY MEDICINE OF WESTERN PA": "STAT MedEvac",
}

def brand(callsign, owner=None):
    """Returns (logo_code, ticket_code or None)."""
    prefix = callsign[:3].upper()
    if prefix in SINGLE:
        return SINGLE[prefix]
    if prefix in MULTI and owner:
        name = owner.upper()
        for keyword, logo, ticket in OWNER_BRANDS:
            if keyword in name:
                return logo, ticket
    return prefix, None

def display_airline(callsign, owner=None):
    """Returns the known airline for a callsign, falling back to the aircraft owner."""
    prefix = callsign[:3].upper()
    if prefix in PREFIX_AIRLINES:
        return PREFIX_AIRLINES[prefix]
    _, ticket = brand(callsign, owner)
    if ticket in TICKET_AIRLINES:
        return TICKET_AIRLINES[ticket]
    owner_name = (owner or "").strip()
    owner_name_upper = owner_name.upper()
    for name_prefix, display_name in OWNER_DISPLAY_NAME_PREFIXES.items():
        if owner_name_upper.startswith(name_prefix):
            return display_name
    return owner_name or prefix

def logo_code(callsign, owner=None):
    return brand(callsign, owner)[0]

def display_flight(callsign, owner=None):
    prefix = callsign[:3].upper()
    logo, ticket = brand(callsign, owner)
    if prefix in MULTI and ticket is None:
        print(f"No brand match for {callsign} (owner: {owner!r}) - add it to airlines.py")
    return (ticket + callsign[3:]) if ticket else callsign
