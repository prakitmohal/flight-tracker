import time
import zlib
import requests

from web_server import board_base_url


def encode_rgb565(img):
    raw = img.convert("RGB").tobytes()  # r,g,b,r,g,b,...
    return "".join(
        f"{((raw[i] & 0xF8) << 8) | ((raw[i + 1] & 0xFC) << 3) | (raw[i + 2] >> 3):04x}"
        for i in range(0, len(raw), 3)
    )


class BoardClient:
    def __init__(self, board_url):
        self.base_url = board_base_url(board_url)
        self.session = requests.Session()
        self.logo_key = None

    def _url(self, path):
        return self.base_url + path

    def send_flight(self, fields, logo, timings=None):
        started = time.monotonic()
        key = f"{zlib.crc32(logo.tobytes()):08x}" if logo is not None else ""
        payload = dict(fields, logo=key)
        if key and key != self.logo_key:
            payload["logoData"] = encode_rgb565(logo)
        if timings is not None:
            timings["encode"] = time.monotonic() - started
        started = time.monotonic()
        response = self.session.post(self._url("/flight"), json=payload, timeout=10)
        if response.status_code == 409 and key and "logoData" not in payload:
            # Board restarted or a diagnostic replaced the logo in its canvas.
            response = self.session.post(
                self._url("/flight"), json=dict(payload, logoData=encode_rgb565(logo)),
                timeout=10)
        response.raise_for_status()
        self.logo_key = key
        if timings is not None:
            timings["board_post"] = time.monotonic() - started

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
            self.session.get(
                self._url("/do"), params={"c": "clear"}, timeout=5
            ).raise_for_status()
            self.logo_key = None
        except requests.RequestException as e:
            print("Board blank failed:", e)
            return False
        return True
