import time
import requests
from PIL import Image

from web_server import board_base_url


def encode_rgb565(img):
    raw = img.convert("RGB").tobytes()  # r,g,b,r,g,b,...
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


class BoardClient:
    def __init__(self, board_url, width=128, height=64):
        self.base_url = board_base_url(board_url)
        self.width = width
        self.height = height
        self.session = requests.Session()
        self.marquee = None

    def _url(self, path):
        return self.base_url + path

    def send_frame(self, img, preserve_marquee=False, timings=None):
        started = time.monotonic()
        hexdata = encode_rgb565(img)
        if timings is not None:
            timings["encode"] = time.monotonic() - started
        params = {"preserveMarquee": "1"} if preserve_marquee else None
        started = time.monotonic()
        self.session.post(
            self._url("/frame"),
            params=params,
            data=hexdata,
            headers={"Content-Type": "text/plain"},
            timeout=10,
        ).raise_for_status()
        if not preserve_marquee:
            self.marquee = None
        if timings is not None:
            timings["board_post"] = time.monotonic() - started

    def send_region(self, img, box, timings=None):
        x0, y0, x1, y1 = box
        region = img.crop(box)
        started = time.monotonic()
        hexdata = encode_rgb565(region)
        if timings is not None:
            timings["region_encode"] = (
                timings.get("region_encode", 0.0) + (time.monotonic() - started)
            )
        params = {
            "x": x0,
            "y": y0,
            "w": region.width,
            "h": region.height,
        }
        started = time.monotonic()
        self.session.post(
            self._url("/region"),
            params=params,
            data=hexdata,
            headers={"Content-Type": "text/plain"},
            timeout=10,
        ).raise_for_status()
        if timings is not None:
            timings["region_post"] = (
                timings.get("region_post", 0.0) + (time.monotonic() - started)
            )

    def send_dynamic_region(self, img, box, timings=None):
        x0, y0, x1, y1 = box
        region = img.crop(box)
        started = time.monotonic()
        mask = encode_monochrome_mask(region)
        if timings is not None:
            timings["dynamic_encode"] = (
                timings.get("dynamic_encode", 0.0) + (time.monotonic() - started)
            )
        params = {
            "x": x0,
            "y": y0,
            "w": region.width,
            "h": region.height,
        }
        started = time.monotonic()
        self.session.post(
            self._url("/dynamic"),
            params=params,
            data=mask,
            headers={"Content-Type": "text/plain"},
            timeout=10,
        ).raise_for_status()
        if timings is not None:
            timings["dynamic_post"] = (
                timings.get("dynamic_post", 0.0) + (time.monotonic() - started)
            )

    def send_marquee(self, params, payload_hex, timings=None):
        started = time.monotonic()
        self.session.post(
            self._url("/marquee"),
            params=params,
            data=payload_hex,
            headers={"Content-Type": "text/plain"},
            timeout=10,
        ).raise_for_status()
        self.marquee = (params, payload_hex)
        if timings is not None:
            timings["marquee_post"] = time.monotonic() - started

    def set_alert_border(self, active, chime_allowed, high_altitude=False):
        self.session.get(
            self._url("/alert"),
            params={
                "active": "1" if active else "0",
                "chime": "1" if chime_allowed else "0",
                "color": "yellow" if high_altitude else "red",
            },
            timeout=5,
        ).raise_for_status()

    def set_display_power(self, active):
        self.session.get(
            self._url("/do"),
            params={"c": "on" if active else "off"},
            timeout=5,
        ).raise_for_status()

    def send_heartbeat(self, display_active):
        self.session.get(
            self._url("/heartbeat"),
            params={"on": "1" if display_active else "0"},
            timeout=5,
        ).raise_for_status()

    def blank_screen(self):
        try:
            self.send_frame(Image.new("RGB", (self.width, self.height), "black"))
        except requests.RequestException as e:
            print("Board blank failed:", e)
            return False
        return True
