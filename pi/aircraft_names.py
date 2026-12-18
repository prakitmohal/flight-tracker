AIRCRAFT_NAME_PREFIXES = {
    "AIRBUS HELICOPTERS ": "",
    "BOMBARDIER Regional Jet ": "",
}


def display_name(name):
    if not name:
        return name

    upper_name = name.upper()
    for prefix, replacement in AIRCRAFT_NAME_PREFIXES.items():
        if upper_name.startswith(prefix.upper()):
            return replacement + name[len(prefix):]
    return name
