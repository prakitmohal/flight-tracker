import csv, glob, math, os, subprocess, time
import geopy.distance
import aircraft_icons

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "standing-data")
ROUTE_OVERRIDE_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "routeOverride.csv"
)
REPO_URL = "https://github.com/vradarserver/standing-data.git"
REFRESH_SECONDS = 24 * 3600

_airports = {}     # ICAO code -> (iata, lat, lon)
_routes = {}       # airline code -> {callsign: [airport-code strings]}
_route_overrides = {}
_last_pull = 0

def _pull():
    try:
        if not os.path.exists(DATA_DIR):
            subprocess.run(["git", "clone", "--depth", "1", REPO_URL, DATA_DIR],
                           timeout=120, check=True, capture_output=True)
            return
        subprocess.run(["git", "-C", DATA_DIR, "pull", "--ff-only", "-q"],
                       timeout=120, check=True, capture_output=True)
    except (subprocess.SubprocessError, OSError) as e:
        print("standing-data update failed (using existing copy):", e)

def _load_airports():
    _airports.clear()
    pattern = os.path.join(DATA_DIR, "airports", "**", "*.csv")
    for path in glob.glob(pattern, recursive=True):
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            cols = {n.lower().replace(" ", ""): n for n in (reader.fieldnames or [])}
            icao = cols.get("icao") or cols.get("code")
            iata = cols.get("iata")
            lat = cols.get("latitude") or cols.get("lat")
            lon = cols.get("longitude") or cols.get("lon") or cols.get("lng")
            if not (icao and lat and lon):
                continue
            for row in reader:
                try:
                    _airports[row[icao]] = ((row.get(iata) or "") if iata else "",
                                            float(row[lat]), float(row[lon]))
                except (ValueError, KeyError, TypeError):
                    continue
    print(f"Loaded {len(_airports)} airports")

def _load_route_overrides():
    _route_overrides.clear()
    try:
        with open(ROUTE_OVERRIDE_FILE, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            columns = {
                name.strip().lower(): name
                for name in (reader.fieldnames or [])
            }
            if "code" not in columns or "override" not in columns:
                raise ValueError(
                    f"{ROUTE_OVERRIDE_FILE} must have code and override columns"
                )
            for row in reader:
                code = (row.get(columns["code"]) or "").strip().upper()
                override = (row.get(columns["override"]) or "").strip().upper()
                if code and override:
                    _route_overrides[code] = override
    except FileNotFoundError:
        return
    print(f"Loaded {len(_route_overrides)} route overrides")

def apply_overrides(origin, destination):
    """Apply configured display-code overrides to a route."""
    return (
        _route_overrides.get((origin or "").strip().upper(), origin),
        _route_overrides.get((destination or "").strip().upper(), destination),
    )

def _load_airline(code):
    if code in _routes:
        return _routes[code]
    table = {}
    path = os.path.join(DATA_DIR, "routes", "schema-01", code[0], code + "-all.csv")
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            for row in csv.reader(f):
                if len(row) >= 2:
                    table.setdefault(row[0].strip().upper(), []).append(row[-1].strip())
    except OSError:
        pass
    _routes[code] = table
    return table

def init():
    global _last_pull
    _pull()
    aircraft_icons.clear_data_cache()
    _last_pull = time.time()
    _load_airports()
    _load_route_overrides()
    _routes.clear()

def _nm(a, b):
    return geopy.distance.great_circle(a, b).nm

def _bearing(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    delta_lon = lon2 - lon1
    y = math.sin(delta_lon) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(delta_lon)
    return (math.degrees(math.atan2(y, x)) + 360) % 360

def _heading_error(track, bearing):
    try:
        track = float(track)
    except (TypeError, ValueError):
        return 0
    if not math.isfinite(track):
        return 0
    return abs((track - bearing + 180) % 360 - 180)

def lookup_route(callsign, lat, lon, track=None):
    """Returns the current route leg as IATA codes, or ("", "") if unknown."""
    if time.time() - _last_pull > REFRESH_SECONDS:
        init()

    callsign = callsign.strip().upper()
    if len(callsign) < 4 or not callsign[:3].isalpha():
        return "", ""

    table = _load_airline(callsign[:3])
    plane = (lat, lon)

    best = None
    for codes in table.get(callsign, []):
        stops = codes.split("-")
        for o, d in zip(stops, stops[1:]):
            if o not in _airports or d not in _airports:
                continue
            op, dp = _airports[o][1:], _airports[d][1:]
            leg = _nm(op, dp)
            detour = _nm(plane, op) + _nm(plane, dp) - leg   # ~0 when on the path
            heading_error = _heading_error(track, _bearing(plane, dp))
            # Reciprocal legs share a path; tolerate floating-point drift before using heading.
            same_path = best is not None and abs(detour - best[0]) <= 0.1
            if (best is None or detour < best[0] - 0.1
                    or (same_path and heading_error < best[1])):
                best = (detour, heading_error, leg, o, d)

    if best is None:
        return "", ""

    detour, _, leg, o, d = best
    if detour > max(40, 0.15 * leg):
        print(f"{o}-{d} for {callsign} doesn't fit the plane's position; ignoring")
        return "", ""
    return (_airports[o][0] or o), (_airports[d][0] or d)
