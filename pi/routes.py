import csv, glob, os, subprocess, time
import geopy.distance

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "standing-data")
REPO_URL = "https://github.com/vradarserver/standing-data.git"
REFRESH_SECONDS = 24 * 3600

_airports = {}     # ICAO code -> (iata, lat, lon)
_routes = {}       # airline code -> {callsign: [airport-code strings]}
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
    _last_pull = time.time()
    _load_airports()
    _routes.clear()

def _nm(a, b):
    return geopy.distance.great_circle(a, b).nm

def lookup_route(callsign, lat, lon):
    """Returns (origin, destination) as IATA codes, or ("", "") if unknown or it doesn't fit."""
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
            if best is None or detour < best[0]:
                best = (detour, leg, o, d)

    if best is None:
        return "", ""

    detour, leg, o, d = best
    if detour > max(40, 0.15 * leg):
        print(f"{o}-{d} for {callsign} doesn't fit the plane's position; ignoring")
        return "", ""
    return (_airports[o][0] or o), (_airports[d][0] or d)
