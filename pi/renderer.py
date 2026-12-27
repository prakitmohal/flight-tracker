import math
import os
import time
from functools import lru_cache
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

import aircraft_names

# ---- Display layout & font settings ----

W, H = 128, 64
LOGO_SIZE = 34
NAME_FONT_SIZE = 12
NAME_WIDTH = 124
NAME_SCROLL_GAP = 24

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

DYNAMIC_TEXT_X = min(
    FLIGHT_NUMBER_X, DISTANCE_X, ALTITUDE_X, HEADING_X, ROUTE_X
)
ROUTE_REGION_BOTTOM = ROUTE_Y + 7

FONT_URL = "https://raw.githubusercontent.com/hzeller/rpi-rgb-led-matrix/f26333445a6efeeb328b1a2baf425a8e694b419d/fonts/7x13.bdf"
FONT_PATH = Path.home() / ".cache" / "flight-tracker" / "7x13.bdf"
LOGO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "airline-logos")

_font_pixel_size = None


def init_font():
    global _font_pixel_size
    if not FONT_PATH.is_file():
        response = requests.get(FONT_URL, timeout=15)
        response.raise_for_status()
        if not response.content.startswith(b"STARTFONT 2.1"):
            raise ValueError(f"Unexpected font data from {FONT_URL}")
        FONT_PATH.parent.mkdir(parents=True, exist_ok=True)
        FONT_PATH.write_bytes(response.content)

    pixel_size = None
    with FONT_PATH.open(encoding="ascii") as font_file:
        for line in font_file:
            if line.startswith("PIXEL_SIZE "):
                pixel_size = int(line.split()[1])
                break
    if pixel_size is None:
        raise ValueError(f"BDF font has no PIXEL_SIZE property: {FONT_PATH}")
    _font_pixel_size = pixel_size
    font.cache_clear()


@lru_cache(maxsize=16)
def font(size):
    if _font_pixel_size is None:
        init_font()
    load_size = _font_pixel_size or size
    try:
        return ImageFont.truetype(str(FONT_PATH), load_size)
    except OSError as e:
        raise OSError(f"Could not load display font {FONT_PATH} at {load_size}px") from e


@lru_cache(maxsize=128)
def load_logo(flight_num, registration=None):
    import airlines

    code = airlines.logo_code(flight_num, registration).upper()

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
            continue  # not an image, or unreadable: try the next match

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


# ---- Formatting helpers ----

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
    return directions[int((track % 360 + 22.5) // 45) % len(directions)]


# ---- Drawing & marquee generation ----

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


def draw_name(d, text, y):
    f = font(NAME_FONT_SIZE)
    text_width = d.textlength(text, font=f)
    if text_width <= NAME_WIDTH:
        d.text((64, y), text, font=f, fill="white", anchor="mm")
    else:
        d.text((2, y), text, font=f, fill="white", anchor="lm")


def render(m, timings=None):
    import airlines

    started = time.monotonic()
    img = Image.new("RGB", (W, H), "black")
    d = ImageDraw.Draw(img)
    d.fontmode = "1"  # no antialiasing: crisper on an LED matrix

    # Logo: top left, with a 1px white border around it
    logo = load_logo(m.flightNum, m.registration)
    logo_color = 80

    if logo:
        d.rectangle(
            (0, 0, LOGO_SIZE + 1, LOGO_SIZE + 1),
            outline=(logo_color, logo_color, logo_color),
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

    if timings is not None:
        timings["render"] = time.monotonic() - started
    return img


def display_signature(m):
    import airlines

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


def build_marquee_payload(m):
    import airlines

    airline = airlines.display_airline(m.flightNum, m.airline, m.registration)
    aircraft = aircraft_names.display_name(m.aircraft)
    airline_mask = marquee_mask(airline, AIRLINE_Y) if airline else None
    aircraft_mask = marquee_mask(aircraft, AIRCRAFT_Y) if aircraft else None
    if not airline_mask and not aircraft_mask:
        return None

    payload = bytearray()
    for mask in (airline_mask, aircraft_mask):
        if mask:
            payload.extend(mask["bitmap"])

    params = {}
    for prefix, mask in (("a", airline_mask), ("c", aircraft_mask)):
        params[prefix + "w"] = mask["width"] if mask else 0
        params[prefix + "t"] = mask["top"] if mask else 0
        params[prefix + "h"] = mask["height"] if mask else 0

    return params, payload.hex()
