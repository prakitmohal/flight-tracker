AIRCRAFT_NAMES_TO_STRIP = [
    "AIRBUS HELICOPTERS",
    "BOMBARDIER Regional Jet",
    "EMBRAER",
    "(long wing)",
    "(short wing)",
    "BOEING",
    "AIRBUS ",
    "BOMBARDIER ",
    "DE HAVILLAND",
]

AIRCRAFT_NAMES = AIRCRAFT_NAMES_TO_STRIP


def display_name(name):
    if not name:
        return name

    cleaned = name.strip()
    changed = True
    while changed:
        changed = False
        upper_name = cleaned.upper()
        for part in AIRCRAFT_NAMES_TO_STRIP:
            upper_part = part.upper()

            if upper_name.startswith(upper_part):
                cleaned = cleaned[len(part):].strip()
                changed = True
            elif upper_name.endswith(upper_part):
                cleaned = cleaned[:-len(part)].strip()
                changed = True

            if cleaned:
                upper_name = cleaned.upper()
            else:
                return cleaned.upper()

    return cleaned.upper()
