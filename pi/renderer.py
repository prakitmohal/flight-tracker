import math
import os
import time
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

import aircraft_icons
import aircraft_names

# ---- Display layout & font settings ----

W, H = 128, 64
LOGO_SIZE = 34
NAME_WIDTH = 124
NAME_SCROLL_GAP = 24

# Row positions on the 128x64 display. Change these to move a line vertically.
FLIGHT_NUMBER_Y = 7
ALTITUDE_HEADING_Y = 31
ROUTE_Y = 19
AIRCRAFT_Y = 43
AIRLINE_Y = 55

# Column positions for the six data fields on the first three lines.
FLIGHT_NUMBER_X = 37
ALTITUDE_X = 37
ROUTE_X = 37

DISTANCE_X = 92
HEADING_X = 106
SPEED_X = 92


ARROW_LOGO = "→"
UP_ARROW = "↑"
DOWN_ARROW = "↓"

FONT_PATH = Path(__file__).with_name("fonts") / "7x13.bdf"
LOGO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "airline-logos")


@lru_cache(maxsize=1)
def init_font():
    """Load the bundled fixed-size bitmap font at its native height."""
    return ImageFont.truetype(str(FONT_PATH), 13)


def load_logo(message):
    import airlines

    code = airlines.logo_code(message.flightNum, message.registration)
    if code:
        logo = _airline_logo(code.upper())
        if logo is not None:
            return logo
    return aircraft_icons.fallback(message.type_code, message.hex_code)


@lru_cache(maxsize=128)
def _airline_logo(code):

    try:
        names = sorted(os.listdir(LOGO_DIR))
    except OSError:
        names = []

    matches = [
        name for name in names
        if os.path.splitext(name)[0].upper() == code
    ]

    for name in matches:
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

def draw_arrow_field(d, x, y, text):
    font = init_font()
    for char in text:
        offset = -1 if char in "←↑→↓↖↗↘↙" else 0
        d.text((x, y + offset), char, font=font, fill="white", anchor="lm")
        x += font.getlength(char)


def draw_route_line(d, origin, destination, speed, y):
    route = f"{origin}{ARROW_LOGO}{destination}" if origin else ""
    speed_text = fmt_speed(speed)
    if route:
        draw_arrow_field(d, ROUTE_X, y, route)
    if speed_text:
        d.text(
            (SPEED_X, y), speed_text,
            font=init_font(),
            fill="white", anchor="lm",
        )


def draw_name(d, text, y):
    f = init_font()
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
    logo = load_logo(m)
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
    d.text(
        (FLIGHT_NUMBER_X, FLIGHT_NUMBER_Y), flight,
        font=init_font(), fill="white", anchor="lm",
    )
    d.text(
        (DISTANCE_X, FLIGHT_NUMBER_Y), distance,
        font=init_font(), fill="white", anchor="lm",
    )

    alt = fmt_alt(m.altitude, m.baro_rate)
    heading = fmt_heading(m.track)
    draw_arrow_field(d, ALTITUDE_X, ALTITUDE_HEADING_Y, alt)
    if heading:
        draw_arrow_field(d, HEADING_X, ALTITUDE_HEADING_Y, heading)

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

    # Compare the actual transmitted values, plus the inputs to logo selection.
    fields = {
        "flight": airlines.display_flight(m.flightNum, m.registration) or "",
        "origin": m.origin or "",
        "destination": m.destination or "",
        "distance": fmt_distance(m.distance),
        "speed": fmt_speed(m.speed),
        "altitude": fmt_alt(m.altitude, m.baro_rate),
        "heading": fmt_heading(m.track),
        "airline": airlines.display_airline(m.flightNum, m.airline, m.registration) or "",
        "aircraft": aircraft_names.display_name(m.aircraft) or "",
    }
    return fields, m.flightNum, m.registration, m.type_code, m.hex_code


def marquee_mask(text, y):
    measure = ImageDraw.Draw(Image.new("1", (1, H), 0))
    f = init_font()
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
