# Regionals that fly for exactly one mainline airline.
# callsign prefix -> (logo file code, ticket code shown on the board)
SINGLE = {
    "JIA": ("AAL", "AA"),   # PSA Airlines
    "PDT": ("AAL", "AA"),   # Piedmont
    "ENY": ("AAL", "AA"),   # Envoy
    "WSN": ("AAL", "AA"),   # Air Wisconsin
    "EDV": ("DAL", "DL"),   # Endeavor Air
    "QXE": ("ASA", "AS"),   # Horizon Air
    "JZA": ("ACA", None),  # Jazz Aviation (Air Canada)
}

# Regionals that fly for several airlines: the brand comes from the aircraft's owner
MULTI = {"RPA", "SKW", "GJS", "ASH"}   # Republic, SkyWest, GoJet, Mesa

# keyword in the owner name -> (logo file code, ticket code)
OWNER_BRANDS = [
    ("DELTA",    "DAL", "DL"),
    ("UNITED",   "UAL", "UA"),
    ("AMERICAN", "AAL", "AA"),
    ("ALASKA",   "ASA", "AS"),
]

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

def logo_code(callsign, owner=None):
    return brand(callsign, owner)[0]

def display_flight(callsign, owner=None):
    prefix = callsign[:3].upper()
    logo, ticket = brand(callsign, owner)
    if prefix in MULTI and ticket is None:
        print(f"No brand match for {callsign} (owner: {owner!r}) - add it to airlines.py")
    return (ticket + callsign[3:]) if ticket else callsign
