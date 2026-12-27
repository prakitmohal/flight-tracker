import os, requests, time, geopy.distance, argparse, base64, datetime, re, configparser, math, routes, aircraft_names, aeroapi, web_server
from PIL import Image, ImageDraw, ImageFont, ImageOps
from collections import namedtuple
from functools import lru_cache
from pathlib import Path

##########################################################
# User Configurable Settings

# Proximity limit for normal display and alerts; --all only bypasses display filtering.
# If a plane is too high don't do a loud chime, just turn the background yellow
ALERT_DISTANCE_NM = 1.5
HIGH_ALTITUDE_ALERT_FT = 30000

# Set False to disable all AeroAPI network lookups.
AEROAPI_ENABLED = False

# use this font
FONT_URL = "https://raw.githubusercontent.com/hzeller/rpi-rgb-led-matrix/f26333445a6efeeb328b1a2baf425a8e694b419d/fonts/7x13.bdf"

# Set False for testing; test mode ignores the time schedules.
PRODUCTION_MODE = False

# Schedule uses the Raspberry Pi's local timezone.
DISPLAY_START_TIME = datetime.time(9, 0)
DISPLAY_END_TIME = datetime.time(21, 0)
WEEKDAY_CHIME_QUIET_START = datetime.time(9, 0)
WEEKDAY_CHIME_QUIET_END = datetime.time(17, 0)

# How often to refresh the display, in seconds.
REFRESH_INTERVAL_SECONDS = 5
SLOW_OPERATION_LOG_THRESHOLD_SECONDS = 0.25
WEB_PORT = web_server.DEFAULT_PORT

# Row positions on the 128x64 display. Change these to move a line vertically.
FLIGHT_NUMBER_Y = 7
ALTITUDE_HEADING_Y = 19
ROUTE_Y = 31
AIRCRAFT_Y = 43
AIRLINE_Y = 55

# Column positions for the six data fields on the first three lines.
FLIGHT_NUMBER_X = 37
ALTITUDE_X = 37
ROUTE_X = 37

DISTANCE_X = 93
HEADING_X = 100
SPEED_X = 93

COLUMN_GAP = 2

ARROW_LOGO = "→"
UP_ARROW = "↑"
DOWN_ARROW = "↓"

############################################################

W, H = 128, 64
FEEDER_DATA_PATH = "/data/aircraft.json"
BOARD_URL = "http://matrix-driver.local/frame"
LOGO_SIZE = 34
NAME_FONT_SIZE = 12
NAME_WIDTH = 124
NAME_SCROLL_GAP = 24

DYNAMIC_TEXT_X = min(
    FLIGHT_NUMBER_X, DISTANCE_X, ALTITUDE_X, HEADING_X, ROUTE_X
)
ROUTE_REGION_BOTTOM = ROUTE_Y + 7

FONT = Path.home() / ".cache" / "flight-tracker" / "7x13.bdf"

if not FONT.is_file():
    response = requests.get(FONT_URL, timeout=15)
    response.raise_for_status()
    if not response.content.startswith(b"STARTFONT 2.1"):
        raise ValueError(f"Unexpected font data from {FONT_URL}")
    FONT.parent.mkdir(parents=True, exist_ok=True)
    FONT.write_bytes(response.content)

FONT_PIXEL_SIZE = None
with FONT.open(encoding="ascii") as font_file:
    for line in font_file:
        if line.startswith("PIXEL_SIZE "):
            FONT_PIXEL_SIZE = int(line.split()[1])
            break
if FONT_PIXEL_SIZE is None:
    raise ValueError(f"BDF font has no PIXEL_SIZE property: {FONT}")

LOGO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "airline-logos")
FEEDER_SESSION = requests.Session()
BOARD_SESSION = requests.Session()
PERFORMANCE_TIMINGS = {}

@lru_cache(maxsize=16)
def font(size):
    load_size = FONT_PIXEL_SIZE or size
    try:
        return ImageFont.truetype(str(FONT), load_size)
    except OSError as e:
        raise OSError(f"Could not load display font {FONT} at {load_size}px") from e

@lru_cache(maxsize=128)
def load_logo(flightNum, registration=None):
    code = airlines.logo_code(flightNum, registration).upper()

    try:
        names = sorted(os.listdir(LOGO_DIR))
    except OSError:
        names = []

    matches = [
        name for name in names
        if os.path.splitext(name)[0].upper() == code
    ]

    for name in matches + ["jet-emoji.jpeg"]:
        try:
            logo = Image.open(os.path.join(LOGO_DIR, name)).convert("RGBA")
        except OSError:
            continue   # not an image, or unreadable: try the next match

        # flatten any transparency onto black
        bg = Image.new("RGBA", logo.size, "black")
        logo = Image.alpha_composite(bg, logo).convert("RGB")

        # scale to fit the logo area, keeping aspect ratio, then center on black
        logo = ImageOps.contain(logo, (LOGO_SIZE, LOGO_SIZE), Image.LANCZOS)
        box = Image.new("RGB", (LOGO_SIZE, LOGO_SIZE), "black")
        box.paste(logo, ((LOGO_SIZE - logo.width) // 2, (LOGO_SIZE - logo.height) // 2))
        return box

    return None

def fit_font(d, text, max_w, start=12, min_size=6):
    # largest font size (up to `start`) at which the text fits max_w pixels
    for size in range(start, min_size - 1, -1):
        f = font(size)
        if d.textlength(text, font=f) <= max_w:
            return f
    return font(min_size)

def is_numeric_altitude(altitude):
    return isinstance(altitude, (int, float)) and not isinstance(altitude, bool)

def vertical_rate_arrow(baro_rate):
    if (
        not isinstance(baro_rate, (int, float))
        or isinstance(baro_rate, bool)
        or not math.isfinite(baro_rate)
    ):
        return ""
    if baro_rate > 0:
        return UP_ARROW
    if baro_rate < 0:
        return DOWN_ARROW
    return ""

def fmt_alt(alt, baro_rate=None):
    # alt_baro can be the string "ground"
    if is_numeric_altitude(alt):
        return f"{alt:}ft{vertical_rate_arrow(baro_rate)}"
    return str(alt)

def is_high_altitude(altitude):
    return is_numeric_altitude(altitude) and altitude >= HIGH_ALTITUDE_ALERT_FT

def fmt_distance(distance):
    if distance >= 10:
        return f"{distance:.0f}nm"
    return f"{distance:.1f}nm"

def fmt_speed(speed):
    if (
        not isinstance(speed, (int, float))
        or isinstance(speed, bool)
        or not math.isfinite(speed)
    ):
        return ""
    return f"{speed:.0f}kt"

def fmt_route_line(origin, destination, speed):
    route = f"{origin}{ARROW_LOGO}{destination}" if origin else ""
    return " ".join(part for part in (route, fmt_speed(speed)) if part)

def draw_route_line(d, origin, destination, speed, y):
    route = f"{origin}{ARROW_LOGO}{destination}" if origin else ""
    speed_text = fmt_speed(speed)
    route_width = SPEED_X - ROUTE_X

    if route and speed_text:
        route_width -= COLUMN_GAP
    if route and route_width > 0:
        d.text(
            (ROUTE_X, y), route, font=fit_font(d, route, route_width),
            fill="white", anchor="lm",
        )
    if speed_text:
        d.text(
            (SPEED_X, y), speed_text,
            font=fit_font(d, speed_text, W - SPEED_X),
            fill="white", anchor="lm",
        )

def fmt_heading(track):
    directions = (
        "N ↑", "NE↗", "E →", "SE↘", "S ↓", "SW↙", "W ←", "NW↖",
    )
    if (
        not isinstance(track, (int, float))
        or isinstance(track, bool)
        or not math.isfinite(track)
    ):
        return ""
    direction = directions[int((track % 360 + 22.5) // 45) % len(directions)]
    return direction

def is_display_scheduled(now):
    return (
        not PRODUCTION_MODE
        or DISPLAY_START_TIME <= now.time() < DISPLAY_END_TIME
    )

def is_chime_scheduled(now):
    if not PRODUCTION_MODE:
        return True

    current_time = now.time()
    quiet_hours = (
        now.weekday() < 5
        and WEEKDAY_CHIME_QUIET_START <= current_time < WEEKDAY_CHIME_QUIET_END
    )
    return is_display_scheduled(now) and not quiet_hours

def draw_name(d, text, y):
    f = font(NAME_FONT_SIZE)
    text_width = d.textlength(text, font=f)
    if text_width <= NAME_WIDTH:
        d.text((64, y), text, font=f, fill="white", anchor="mm")
    else:
        d.text((2, y), text, font=f, fill="white", anchor="lm")


def render(m):
    started = time.monotonic()
    img = Image.new("RGB", (W, H), "black")
    d = ImageDraw.Draw(img)
    d.fontmode = "1"   # no antialiasing: crisper on an LED matrix

    # Logo: top left, with a 1px white border around it
    logo = load_logo(m.flightNum, m.registration)
    LOGO_COLOR = 80

    if logo:
        d.rectangle(
            (0, 0, LOGO_SIZE + 1, LOGO_SIZE + 1),
            outline=(LOGO_COLOR, LOGO_COLOR, LOGO_COLOR),
        )
        img.paste(logo, (1, 1))

    # Lines 1-3: right of the logo
    flight = airlines.display_flight(m.flightNum, m.registration)
    distance = fmt_distance(m.distance)
    flight_width = DISTANCE_X - FLIGHT_NUMBER_X - COLUMN_GAP
    distance_width = W - 2 - DISTANCE_X
    d.text(
        (FLIGHT_NUMBER_X, FLIGHT_NUMBER_Y), flight,
        font=fit_font(d, flight, flight_width), fill="white", anchor="lm",
    )
    d.text(
        (DISTANCE_X, FLIGHT_NUMBER_Y), distance,
        font=fit_font(d, distance, distance_width), fill="white", anchor="lm",
    )

    alt = fmt_alt(m.altitude, m.baro_rate)
    heading = fmt_heading(m.track)
    if heading:
        altitude_width = HEADING_X - ALTITUDE_X - COLUMN_GAP
        heading_width = W - 2 - HEADING_X
        d.text(
            (ALTITUDE_X, ALTITUDE_HEADING_Y), alt,
            font=fit_font(d, alt, altitude_width), fill="white", anchor="lm",
        )
        d.text(
            (HEADING_X, ALTITUDE_HEADING_Y), heading,
            font=fit_font(d, heading, heading_width), fill="white", anchor="lm",
        )
    else:
        altitude_width = W - 2 - ALTITUDE_X
        d.text(
            (ALTITUDE_X, ALTITUDE_HEADING_Y), alt,
            font=fit_font(d, alt, altitude_width), fill="white", anchor="lm",
        )

    # Route stays right of the logo; airline and aircraft names are centered.
    draw_route_line(d, m.origin, m.destination, m.speed, ROUTE_Y)

    airline = airlines.display_airline(m.flightNum, m.airline, m.registration)
    if airline:
        draw_name(d, airline, AIRLINE_Y)

    aircraft = aircraft_names.display_name(m.aircraft)
    if aircraft:
        draw_name(d, aircraft, AIRCRAFT_Y)

    PERFORMANCE_TIMINGS["render"] = time.monotonic() - started
    return img


def display_signature(m):
    return (
        airlines.display_flight(m.flightNum, m.registration),
        airlines.logo_code(m.flightNum, m.registration),
        fmt_distance(m.distance),
        fmt_alt(m.altitude, m.baro_rate),
        fmt_heading(m.track),
        fmt_route_line(m.origin, m.destination, m.speed),
        airlines.display_airline(m.flightNum, m.airline, m.registration),
        aircraft_names.display_name(m.aircraft),
        m.registration,
    )


def marquee_mask(text, y):
    f = font(NAME_FONT_SIZE)
    measure = ImageDraw.Draw(Image.new("1", (1, H), 0))
    text_width = math.ceil(measure.textlength(text, font=f))
    if text_width <= NAME_WIDTH:
        return None
    cycle_width = text_width + NAME_SCROLL_GAP

    image = Image.new("1", (cycle_width, H), 0)
    d = ImageDraw.Draw(image)
    d.fontmode = "1"
    d.text((0, y), text, font=f, fill=1, anchor="lm")
    bbox = image.getbbox()
    if not bbox:
        return None

    top, bottom = bbox[1], bbox[3]
    image = image.crop((0, top, cycle_width, bottom))
    row_bytes = (cycle_width + 7) // 8
    bitmap = bytearray(row_bytes * image.height)
    for row in range(image.height):
        for x in range(cycle_width):
            if image.getpixel((x, row)):
                bitmap[row * row_bytes + x // 8] |= 0x80 >> (x % 8)

    return {
        "width": cycle_width,
        "top": top,
        "height": image.height,
        "bitmap": bitmap,
    }


def send_marquee(m):
    airline = airlines.display_airline(m.flightNum, m.airline, m.registration)
    aircraft = aircraft_names.display_name(m.aircraft)
    airline_mask = marquee_mask(airline, AIRLINE_Y) if airline else None
    aircraft_mask = marquee_mask(aircraft, AIRCRAFT_Y) if aircraft else None

    payload = bytearray()
    for mask in (airline_mask, aircraft_mask):
        if mask:
            payload.extend(mask["bitmap"])

    params = {}
    for prefix, mask in (("a", airline_mask), ("c", aircraft_mask)):
        params[prefix + "w"] = mask["width"] if mask else 0
        params[prefix + "t"] = mask["top"] if mask else 0
        params[prefix + "h"] = mask["height"] if mask else 0

    url = boardUrl.replace("/frame", "/marquee")
    started = time.monotonic()
    BOARD_SESSION.post(url, params=params, data=payload.hex(),
                       headers={"Content-Type": "text/plain"}, timeout=10).raise_for_status()
    PERFORMANCE_TIMINGS["marquee_post"] = time.monotonic() - started


def show_message(m, duration=None):
    airline = airlines.display_airline(m.flightNum, m.airline, m.registration)
    aircraft = aircraft_names.display_name(m.aircraft)
    names = [name for name in (airline, aircraft) if name]
    scroll = any(font(NAME_FONT_SIZE).getlength(name) > NAME_WIDTH for name in names)

    if not scroll:
        send_frame(render(m))
        if duration is not None:
            time.sleep(duration)
        return

    send_frame(render(m))
    send_marquee(m)
    if duration is not None:
        time.sleep(duration)


def encode_rgb565(img):
    raw = img.convert("RGB").tobytes()   # r,g,b,r,g,b,...
    return "".join(
        f"{((raw[i] & 0xF8) << 8) | ((raw[i + 1] & 0xFC) << 3) | (raw[i + 2] >> 3):04x}"
        for i in range(0, len(raw), 3)
    )


def encode_monochrome_mask(img):
    image = img.convert("1")
    row_bytes = (image.width + 7) // 8
    packed = bytearray(row_bytes * image.height)
    for y in range(image.height):
        for x in range(image.width):
            if image.getpixel((x, y)):
                packed[y * row_bytes + x // 8] |= 0x80 >> (x % 8)
    return packed.hex()


def send_frame(img, preserve_marquee=False):
    started = time.monotonic()
    hexdata = encode_rgb565(img)
    PERFORMANCE_TIMINGS["encode"] = time.monotonic() - started
    params = {"preserveMarquee": "1"} if preserve_marquee else None
    started = time.monotonic()
    BOARD_SESSION.post(boardUrl, params=params, data=hexdata,
                       headers={"Content-Type": "text/plain"}, timeout=10).raise_for_status()
    PERFORMANCE_TIMINGS["board_post"] = time.monotonic() - started


def send_region(img, box):
    x0, y0, x1, y1 = box
    region = img.crop(box)
    started = time.monotonic()
    hexdata = encode_rgb565(region)
    PERFORMANCE_TIMINGS["region_encode"] += time.monotonic() - started
    params = {
        "x": x0,
        "y": y0,
        "w": region.width,
        "h": region.height,
    }
    url = boardUrl.replace("/frame", "/region")
    started = time.monotonic()
    BOARD_SESSION.post(
        url, params=params, data=hexdata,
        headers={"Content-Type": "text/plain"}, timeout=10,
    ).raise_for_status()
    PERFORMANCE_TIMINGS["region_post"] += time.monotonic() - started


def send_dynamic_region(img, box):
    x0, y0, x1, y1 = box
    region = img.crop(box)
    started = time.monotonic()
    mask = encode_monochrome_mask(region)
    PERFORMANCE_TIMINGS["dynamic_encode"] += time.monotonic() - started
    params = {
        "x": x0,
        "y": y0,
        "w": region.width,
        "h": region.height,
    }
    url = boardUrl.replace("/frame", "/dynamic")
    started = time.monotonic()
    BOARD_SESSION.post(
        url, params=params, data=mask,
        headers={"Content-Type": "text/plain"}, timeout=10,
    ).raise_for_status()
    PERFORMANCE_TIMINGS["dynamic_post"] += time.monotonic() - started


def set_alert_border(active, chime_allowed, high_altitude=False):
    url = boardUrl.replace("/frame", "/alert")
    BOARD_SESSION.get(
        url,
        params={
            "active": "1" if active else "0",
            "chime": "1" if chime_allowed else "0",
            "color": "yellow" if high_altitude else "red",
        },
        timeout=5,
    ).raise_for_status()

def set_display_power(active):
    url = boardUrl.replace("/frame", "/do")
    BOARD_SESSION.get(
        url, params={"c": "on" if active else "off"}, timeout=5
    ).raise_for_status()

def send_heartbeat(display_active):
    url = boardUrl.replace("/frame", "/heartbeat")
    BOARD_SESSION.get(
        url, params={"on": "1" if display_active else "0"}, timeout=5
    ).raise_for_status()

def blank_screen():
    try:
        send_frame(Image.new("RGB", (W, H), "black"))
    except requests.RequestException as e:
        print("Board blank failed:", e)
        return False
    return True

def display_flight_once(message, display_duration=0):
    print(message)

    try:
        show_message(message, display_duration)
    except requests.RequestException as e:
        print("Board update failed:", e)


key_config = configparser.ConfigParser()
key_config.read("keys.ini")
k = key_config["settings"]
AEROAPI_KEY = k.get("aeroApiKey", "").strip()
AEROAPI_QUOTA = k.get("aeroApiQuota", "").strip()

feederUrl = "http://" + k["localIp"] + FEEDER_DATA_PATH
lat = float(k["lat"])
lon = float(k["lon"])
boardUrl = k.get("boardUrl", BOARD_URL).strip() or BOARD_URL

myCoords = (lat,lon)
Plane = namedtuple("Plane",[
    "flightNum", "distance", "altitude", "aircraft", "airline",
    "lat", "lon", "track", "registration", "speed", "baro_rate",
])
Message = namedtuple("Message",[
    "flightNum", "altitude", "airline", "aircraft", "origin",
    "destination", "track", "registration", "distance", "speed",
    "baro_rate",
], defaults=(None,))


def flight_key(plane):
    return (
        (plane.flightNum or "").strip().upper(),
        (plane.registration or "").strip().upper(),
    )


parser = argparse.ArgumentParser()
display_mode = parser.add_mutually_exclusive_group()
display_mode.add_argument("--flight", metavar="CALLSIGN",
                          help="look up a callsign in the current ADS-B feed and display it once")
display_mode.add_argument("--blank", action="store_true",
                          help="blank the LED display and exit")
parser.add_argument("--all", action="store_true",
                    help="always display the closest aircraft, regardless of "
                         "distance")
args = parser.parse_args()

if args.blank:
    if blank_screen():
        print("Board blanked.")
        raise SystemExit(0)
    raise SystemExit(1)

routes.init()
import airlines

if args.flight:
    flight_run_time = datetime.datetime.now()
    if not is_display_scheduled(flight_run_time):
        print("The display is outside its scheduled hours; one-off display skipped.")
        raise SystemExit(0)
    try:
        set_display_power(True)
    except requests.RequestException as e:
        print("Board display power update failed:", e)
        raise SystemExit(1)
    blank_screen()
    try:
        response = FEEDER_SESSION.get(feederUrl, timeout=10)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as e:
        print("Could not read aircraft feeder:", e)
        raise SystemExit(1)

    callsign = args.flight.strip().upper()
    if not callsign:
        parser.error("--flight requires a non-empty callsign")

    aircraft_data = next(
        (plane for plane in data.get("aircraft", [])
         if (plane.get("flight") or "").strip().upper() == callsign),
        None,
    )

    if aircraft_data is None:
        print(f"{callsign} was not found in the current ADS-B feed.")
        raise SystemExit(1)
    if any(aircraft_data.get(key) is None for key in ("lat", "lon", "alt_baro")):
        print(f"{callsign} is in the feed but is missing position or altitude data.")
        raise SystemExit(1)

    origin, destination = routes.lookup_route(
        callsign, aircraft_data["lat"], aircraft_data["lon"],
        aircraft_data.get("track"))
    origin, destination = routes.apply_overrides(origin, destination)
    distance = round(geopy.distance.distance(
        myCoords, (aircraft_data["lat"], aircraft_data["lon"])).nm, 1)
    message = Message(
        callsign,
        aircraft_data["alt_baro"],
        aircraft_data.get("ownOp"),
        aircraft_data.get("desc") or aircraft_data.get("t"),
        origin,
        destination,
        aircraft_data.get("track"),
        aircraft_data.get("r"),
        distance,
        aircraft_data.get("gs"),
        aircraft_data.get("baro_rate"),
    )
    flight_run_time = datetime.datetime.now()
    if not is_display_scheduled(flight_run_time):
        print("The display schedule ended before the one-off flight was ready.")
        blank_screen()
        try:
            set_display_power(False)
        except requests.RequestException as e:
            print("Board display power update failed:", e)
        raise SystemExit(0)

    display_end = datetime.datetime.combine(
        flight_run_time.date(), DISPLAY_END_TIME
    )
    display_duration = min(
        30, max(0, (display_end - flight_run_time).total_seconds())
    )
    display_flight_once(message, display_duration=display_duration)
    if not is_display_scheduled(datetime.datetime.now()):
        blank_screen()
        try:
            set_display_power(False)
        except requests.RequestException as e:
            print("Board display power update failed:", e)
    raise SystemExit(0)

displayed_flight_key = None
last_display_signature = None
alert_state = None
aeroapi_alert_active = False
aeroapi_routes = {}
display_power_active = None
tracker_state = web_server.TrackerState()

try:
    web_server.start_in_background(
        boardUrl, port=WEB_PORT, tracker_state=tracker_state
    )
except OSError as e:
    print(f"Web UI failed to start on port {WEB_PORT}: {e}")

while(1):
    iteration_started = time.monotonic()
    PERFORMANCE_TIMINGS.clear()
    PERFORMANCE_TIMINGS.update({
        "route": 0.0,
        "render": 0.0,
        "encode": 0.0,
        "board_post": 0.0,
        "marquee_post": 0.0,
        "region_encode": 0.0,
        "region_post": 0.0,
        "dynamic_encode": 0.0,
        "dynamic_post": 0.0,
        "alert_post": 0.0,
        "aeroapi_lookup": 0.0,
        "power_post": 0.0,
        "heartbeat_post": 0.0,
    })

    current_time = datetime.datetime.now()
    display_scheduled = is_display_scheduled(current_time)
    chime_scheduled = is_chime_scheduled(current_time)

    resumed = tracker_state.consume_resume()
    if resumed:
        displayed_flight_key = None
        last_display_signature = None
        alert_state = None
    paused = tracker_state.is_paused()

    heartbeat_started = time.monotonic()
    try:
        send_heartbeat(display_scheduled)
    except requests.RequestException as e:
        print("Board heartbeat failed:", e)
    PERFORMANCE_TIMINGS["heartbeat_post"] = time.monotonic() - heartbeat_started

    if paused:
        tracker_state.wait(
            max(0, REFRESH_INTERVAL_SECONDS - (time.monotonic() - iteration_started))
        )
        continue

    if display_scheduled != display_power_active:
        if not display_scheduled:
            blank_screen()
        power_started = time.monotonic()
        try:
            set_display_power(display_scheduled)
        except requests.RequestException as e:
            print("Board display power update failed:", e)
        else:
            display_power_active = display_scheduled
            displayed_flight_key = None
            last_display_signature = None
            if display_scheduled:
                blank_screen()
        PERFORMANCE_TIMINGS["power_post"] = time.monotonic() - power_started

    # Clear Screen and Data
    #os.system("cls" if os.name == "nt" else "clear") 
    flightData = []
    
    # Load data into the program
    fetch_started = time.monotonic()
    try:
        response = FEEDER_SESSION.get(feederUrl, timeout=10)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as e:
        print("Could not read aircraft feeder:", e)
        time.sleep(max(
            0, REFRESH_INTERVAL_SECONDS - (time.monotonic() - iteration_started)
        ))
        continue
    fetch_seconds = time.monotonic() - fetch_started

    scan_started = time.monotonic()
    for x in range(len(data['aircraft'])):

        # only add if if a latitude and altitude are available to pull
        if 'lat' in data['aircraft'][x] and 'alt_baro' in data['aircraft'][x]:
 
            # create a list of flight numbers, distance from myself, and altitude
            flightNum = (data['aircraft'][x].get('flight') or '').strip()
            if not flightNum:
                flightNum = (data['aircraft'][x].get('r') or '').strip()

            dataCoords = (data['aircraft'][x]['lat'],data['aircraft'][x]['lon'])
            distance = round(geopy.distance.distance(myCoords,dataCoords).nm,1)

            altitude = data['aircraft'][x]['alt_baro']
            aircraft = data['aircraft'][x].get('desc') or data['aircraft'][x].get('t')
            airline = data['aircraft'][x].get('ownOp')

            flightData.append(Plane(
                flightNum, distance, altitude, aircraft, airline,
                dataCoords[0], dataCoords[1], data['aircraft'][x].get('track'),
                data['aircraft'][x].get('r'), data['aircraft'][x].get('gs'),
                data['aircraft'][x].get('baro_rate')))

    selected_plane = None
    closest = min(flightData, key=lambda plane: plane.distance, default=None)
    nearby = closest is not None and closest.distance <= ALERT_DISTANCE_NM

    displayed_plane = next(
        (plane for plane in flightData
         if flight_key(plane) == displayed_flight_key),
        None,
    ) if displayed_flight_key is not None else None

    if closest is not None:
        # print a timestamp to see when it last ran
        print(datetime.datetime.fromtimestamp(data['now']).strftime('%Y-%m-%d %I:%M:%S %p\n'))
        print(closest)

        if args.all:
            selected_plane = closest
        elif nearby:
            displayed_is_nearby = (
                displayed_plane is not None
                and displayed_plane.distance <= ALERT_DISTANCE_NM
            )
            selected_plane = (
                displayed_plane
                if displayed_is_nearby
                and displayed_plane.distance <= closest.distance
                else closest
            )

    restart_marquee = (
        selected_plane is not None
        and flight_key(selected_plane) != displayed_flight_key
    )
    high_altitude_alert = (
        nearby and closest is not None and is_high_altitude(closest.altitude)
    )

    scan_seconds = time.monotonic() - scan_started
    present_flight_keys = {flight_key(plane) for plane in flightData}
    aeroapi_routes = {
        key: route for key, route in aeroapi_routes.items()
        if key in present_flight_keys
    }

    border_active = nearby and display_scheduled
    high_altitude_alert = border_active and high_altitude_alert
    if (
        AEROAPI_ENABLED
        and border_active
        and not high_altitude_alert
        and not aeroapi_alert_active
    ):
        aeroapi_started = time.monotonic()
        try:
            if selected_plane is not None:
                route_key = flight_key(selected_plane)
                if route_key not in aeroapi_routes:
                    aeroapi_route = aeroapi.lookup_route_if_allowed(
                        AEROAPI_KEY,
                        AEROAPI_QUOTA,
                        selected_plane.flightNum,
                        selected_plane.registration,
                    )
                    if aeroapi_route is not None:
                        aeroapi_routes[route_key] = aeroapi_route
        except (requests.RequestException, ValueError) as e:
            print("AeroAPI lookup failed:", e)
        PERFORMANCE_TIMINGS["aeroapi_lookup"] = time.monotonic() - aeroapi_started
    aeroapi_alert_active = (
        AEROAPI_ENABLED and border_active and not high_altitude_alert
    )

    alert_started = time.monotonic()
    next_alert_state = (
        "high_altitude" if high_altitude_alert
        else "normal" if border_active
        else "off"
    )
    with tracker_state.board_lock:
        paused = tracker_state.is_paused()
        if not paused and next_alert_state != alert_state:
            try:
                set_alert_border(
                    border_active,
                    border_active and chime_scheduled and not high_altitude_alert,
                    high_altitude_alert,
                )
            except requests.RequestException as e:
                print("Board proximity alert failed:", e)
            else:
                alert_state = next_alert_state
    PERFORMANCE_TIMINGS["alert_post"] = time.monotonic() - alert_started

    display_started = time.monotonic()
    if paused:
        pass
    elif display_scheduled and selected_plane is not None:
        flightNum = selected_plane.flightNum
        origin = ""
        destination = ""

        if flightNum:
            aeroapi_route = (
                None if high_altitude_alert or not AEROAPI_ENABLED
                else aeroapi_routes.get(flight_key(selected_plane))
            )
            if aeroapi_route is not None:
                origin, destination = aeroapi_route
            else:
                route_started = time.monotonic()
                origin, destination = routes.lookup_route(
                    flightNum, selected_plane.lat, selected_plane.lon,
                    selected_plane.track)
                PERFORMANCE_TIMINGS["route"] = time.monotonic() - route_started
            origin, destination = routes.apply_overrides(origin, destination)

        message = Message(
            flightNum, selected_plane.altitude, selected_plane.airline,
            selected_plane.aircraft, origin, destination,
            selected_plane.track, selected_plane.registration,
            selected_plane.distance, selected_plane.speed,
            selected_plane.baro_rate)

        with tracker_state.board_lock:
            if not tracker_state.is_paused():
                try:
                    if restart_marquee:
                        print("\nGathering info on flight", flightNum)
                        show_message(message)
                        displayed_flight_key = flight_key(selected_plane)
                        last_display_signature = display_signature(message)
                    else:
                        signature = display_signature(message)
                        if signature != last_display_signature:
                            frame = render(message)
                            if (
                                last_display_signature is None
                                or signature[1] != last_display_signature[1]
                                or signature[6:] != last_display_signature[6:]
                            ):
                                send_frame(frame, preserve_marquee=True)
                            else:
                                flight_line_changed = (
                                    signature[0] != last_display_signature[0]
                                    or signature[2] != last_display_signature[2]
                                )
                                altitude_heading_changed = (
                                    signature[3:5] != last_display_signature[3:5]
                                )
                                route_changed = signature[5] != last_display_signature[5]
                                if route_changed and (
                                    flight_line_changed or altitude_heading_changed
                                ):
                                    send_dynamic_region(
                                        frame,
                                        (DYNAMIC_TEXT_X, 0, W, ROUTE_Y - 5),
                                    )
                                    send_region(
                                        frame,
                                        (DYNAMIC_TEXT_X, ROUTE_Y - 5, W, ROUTE_REGION_BOTTOM),
                                    )
                                elif route_changed:
                                    send_region(
                                        frame,
                                        (
                                            DYNAMIC_TEXT_X, ROUTE_Y - 5,
                                            W, ROUTE_REGION_BOTTOM,
                                        ),
                                    )
                                elif flight_line_changed or altitude_heading_changed:
                                    send_dynamic_region(
                                        frame,
                                        (DYNAMIC_TEXT_X, 0, W, ROUTE_Y - 5),
                                    )
                            last_display_signature = signature
                except requests.RequestException as e:
                    print("Board update failed:", e)
                    displayed_flight_key = None
                    last_display_signature = None
    elif display_scheduled and (last_display_signature is not None or resumed):
        with tracker_state.board_lock:
            if not tracker_state.is_paused() and blank_screen():
                displayed_flight_key = None
                last_display_signature = None
    elif not display_scheduled:
        displayed_flight_key = None
        last_display_signature = None

    display_seconds = time.monotonic() - display_started
    iteration_seconds = time.monotonic() - iteration_started
    slow_component, slow_seconds = max(
        PERFORMANCE_TIMINGS.items(), key=lambda item: item[1]
    )
    if (
        iteration_seconds > REFRESH_INTERVAL_SECONDS
        or slow_seconds >= SLOW_OPERATION_LOG_THRESHOLD_SECONDS
    ):
        summary = (
            f"Refresh overrun {iteration_seconds:.2f}s"
            if iteration_seconds > REFRESH_INTERVAL_SECONDS
            else (
                f"Slow update: {slow_component} took {slow_seconds:.2f}s "
                f"(loop {iteration_seconds:.2f}s)"
            )
        )
        print(
            f"{summary} "
            f"(feeder {fetch_seconds:.2f}s, scan {scan_seconds:.2f}s, "
            f"display {display_seconds:.2f}s; "
            f"route {PERFORMANCE_TIMINGS['route']:.2f}s, "
            f"render {PERFORMANCE_TIMINGS['render']:.2f}s, "
            f"encode {PERFORMANCE_TIMINGS['encode']:.2f}s, "
            f"frame POST {PERFORMANCE_TIMINGS['board_post']:.2f}s, "
            f"marquee POST {PERFORMANCE_TIMINGS['marquee_post']:.2f}s, "
            f"region encode {PERFORMANCE_TIMINGS['region_encode']:.2f}s, "
            f"region POST {PERFORMANCE_TIMINGS['region_post']:.2f}s, "
            f"dynamic encode {PERFORMANCE_TIMINGS['dynamic_encode']:.2f}s, "
            f"dynamic POST {PERFORMANCE_TIMINGS['dynamic_post']:.2f}s, "
            f"AeroAPI lookup GETs {PERFORMANCE_TIMINGS['aeroapi_lookup']:.2f}s, "
            f"alert GET {PERFORMANCE_TIMINGS['alert_post']:.2f}s, "
            f"power GET {PERFORMANCE_TIMINGS['power_post']:.2f}s, "
            f"heartbeat GET {PERFORMANCE_TIMINGS['heartbeat_post']:.2f}s)")
    tracker_state.wait(max(0, REFRESH_INTERVAL_SECONDS - iteration_seconds))

