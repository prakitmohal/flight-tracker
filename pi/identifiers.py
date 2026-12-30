"""Compare ADS-B identifiers without losing the feeder's display spelling."""


def registration_key(value):
    return "".join((value or "").split()).replace("-", "").upper()


def is_registration(ident, registration):
    key = registration_key(registration)
    return bool(key) and (not (ident or "").strip() or registration_key(ident) == key)


def is_flight_number(ident, registration):
    return bool((ident or "").strip()) and not is_registration(ident, registration)
