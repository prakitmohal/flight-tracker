import csv
from pathlib import Path

from identifiers import is_registration, matches_registration_format, registration_key, unpadded_flight
from override_files import OVERRIDES, read_rows


AIRLINE_FILE = Path(__file__).parent / "standing-data/airlines/schema-01/airlines.csv"
AIRLINES = {}


def reload_airlines():
    """Publish the new VRS table only after reading the entire file."""
    global AIRLINES
    try:
        updated = {
            row["icao"].upper(): (row["name"], row["iata"])
            for row in read_rows(AIRLINE_FILE, ("icao", "name", "iata"))
            if row["icao"] and row["name"]
        }
        if not updated:
            raise ValueError("missing or empty airline table")
    except (OSError, ValueError, csv.Error) as exc:
        print("Could not load VRS airlines:", exc)
        return
    AIRLINES = updated


# The first download may happen later, when tracking starts.
if AIRLINE_FILE.exists():
    reload_airlines()


def reload_override(filename):
    global FLIGHT_OVERRIDES, REGIONAL, REGISTRATIONS, BRANDING
    path = OVERRIDES / filename
    if filename == "flightNumber.csv":
        FLIGHT_OVERRIDES = {
            row["callsign"].upper(): row["flight"].upper()
            for row in read_rows(path, ("callsign", "flight"))
            if row["callsign"] and row["flight"]
        }
    elif filename == "branding.csv":
        rules = {}
        fields = ("operator", "brand", "name", "flightprefix", "logo")
        for row in read_rows(path, fields, optional=("flightoffset",)):
            operator = row["operator"].upper()
            key = (operator, row["brand"].upper())
            if len(operator) != 3 or not row["name"]:
                raise ValueError("expected a three-character operator and display name")
            if key in rules:
                raise ValueError(f"duplicate branding rule for {key}")
            offset = row["flightoffset"] or "0"
            if not offset.isascii() or not offset.isdigit() or int(offset) > 9000:
                raise ValueError(f"expected flightOffset from 0 to 9000 for {key}")
            rules[key] = (row["name"], row["flightprefix"].upper(), row["logo"].upper(), int(offset))
        BRANDING = rules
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


OVERRIDE_NAMES = ("flightNumber.csv", "regional.csv", "registration.csv", "branding.csv")
BRANDING = {}
FLIGHT_OVERRIDES, REGIONAL, REGISTRATIONS = {}, {}, {}
for filename in OVERRIDE_NAMES:
    try:
        reload_override(filename)
    except (OSError, ValueError, csv.Error) as exc:
        print(f"Could not load {filename}:", exc)


def _partner_airline(callsign, registration):
    prefix = callsign[:3].upper()
    if not registration:
        return None

    record = REGIONAL.get(registration_key(registration))
    if not record or record["operator"].upper() != prefix:
        return None

    brand = record["brand"].upper()
    return BRANDING.get((prefix, brand)) if brand else None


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
    airline = BRANDING.get((prefix, ""))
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
        return partner[2] or prefix
    if _ambiguous_callsign(callsign, registration):
        return ""
    airline = BRANDING.get((prefix, ""))
    return airline[2] if airline and airline[2] else prefix


def display_flight(callsign, registration=None):
    if is_registration(callsign, registration):
        return registration.strip()
    override = FLIGHT_OVERRIDES.get(callsign.strip().upper())
    if override:
        return override
    callsign = unpadded_flight(callsign)
    prefix = callsign[:3].upper()
    flight_suffix = callsign[3:]
    if not flight_suffix or not flight_suffix[0].isdigit():
        return callsign

    branding = _partner_airline(callsign, registration) or BRANDING.get((prefix, ""))
    if branding:
        _, ticket, _, offset = branding
        # Only the displayed number changes. Keep the broadcast ID for routes.
        if ticket and offset and flight_suffix.isascii() and flight_suffix.isdigit():
            number = int(flight_suffix)
            if 1 <= number <= 999:
                flight_suffix = str(number + offset)
    else:
        airline_data = AIRLINES.get(prefix)
        ticket = airline_data[1] if airline_data else None
    return (ticket + flight_suffix) if ticket else callsign
