import math
from urllib.parse import quote

import requests


BASE_URL = "https://aeroapi.flightaware.com/aeroapi"
SESSION = requests.Session()
REQUEST_TIMEOUT_SECONDS = 3


def get_usage(api_key):
    response = SESSION.get(
        f"{BASE_URL}/account/usage",
        headers={"x-apikey": api_key},
        timeout=REQUEST_TIMEOUT_SECONDS, allow_redirects=False,
    )
    response.raise_for_status()
    usage = response.json()
    if not isinstance(usage, dict):
        raise ValueError("AeroAPI usage response is not an object.")

    total_cost = usage.get("total_cost")
    if (
        isinstance(total_cost, bool)
        or not isinstance(total_cost, (int, float))
        or not math.isfinite(total_cost)
    ):
        raise ValueError("AeroAPI usage response has no numeric total_cost.")

    return total_cost


def check_usage(api_key, quota, report=None):
    if not api_key:
        print("AeroAPI usage check skipped: aeroApiKey is empty.")
        return False

    try:
        quota_limit = float(quota)
    except (TypeError, ValueError) as e:
        raise ValueError("aeroApiQuota must be a number.") from e
    if not math.isfinite(quota_limit) or quota_limit < 0:
        raise ValueError("aeroApiQuota must be a finite, non-negative number.")

    try:
        total_cost = get_usage(api_key)
    except (requests.RequestException, ValueError):
        if report:
            report(api_key, None)
        raise
    if report:
        report(api_key, total_cost)
    within_quota = total_cost < quota_limit
    status = "below quota" if within_quota else "at or above quota"
    print(
        f"AeroAPI usage total_cost={total_cost:.2f}, "
        f"aeroApiQuota={quota_limit:.2f}: {status}."
    )
    return within_quota


def is_flight_number(ident, registration):
    ident = (ident or "").strip()
    registration = (registration or "").strip()
    return bool(ident) and ident.casefold() != registration.casefold()


def _airport_code(airport):
    if not isinstance(airport, dict):
        return ""
    code = airport.get("code_iata") or airport.get("code")
    return code.strip() if isinstance(code, str) else ""


def lookup_enroute_route(api_key, ident):
    response = SESSION.get(
        f"{BASE_URL}/flights/{quote(ident, safe='')}",
        headers={"x-apikey": api_key},
        timeout=REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("flights"), list):
        raise ValueError("AeroAPI flight response has no flights list.")

    for flight in payload["flights"]:
        if not isinstance(flight, dict):
            continue
        status = flight.get("status")
        if not isinstance(status, str) or "en route" not in status.casefold():
            continue

        origin = _airport_code(flight.get("origin"))
        destination = _airport_code(flight.get("destination"))
        if origin and destination:
            print(f"AeroAPI En Route route for {ident}: {origin}-{destination}.")
            return origin, destination

    print(f"AeroAPI returned no complete En Route route for {ident}.")
    return None


def lookup_route_if_allowed(api_key, quota, ident, registration, report=None):
    if not is_flight_number(ident, registration):
        print("Skipping AeroAPI flight lookup: ident is empty or is a registration.")
        return None
    if not check_usage(api_key, quota, report):
        print("Skipping AeroAPI flight lookup: usage is at or above quota.")
        return None
    return lookup_enroute_route(api_key, ident.strip())
