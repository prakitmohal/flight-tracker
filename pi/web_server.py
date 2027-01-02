import argparse
import re
import connections
import aeroapi
from collections import deque
import io
import json
import math
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_PORT = 8090
MAX_POST_BYTES = 64 * 1024

DEFAULT_SETTINGS = {
    **connections.DEFAULTS,
    "alertDistanceNm": 1.5,
    "highAltitudeFt": 20000,
    "aeroapiEnabled": False,
    "trackingActive": False,
    "ignoreSchedule": False,
    "trackingAutostart": True,
    "refreshIntervalSeconds": 2,
    "showAllFlights": True,
}

DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
DEFAULT_DAY_TIMES = {}
for _i in range(7):
    DEFAULT_DAY_TIMES[f"dispStart_{_i}"] = "09:00"
    DEFAULT_DAY_TIMES[f"dispEnd_{_i}"] = "21:00"
    weekday = 1 <= _i <= 5
    DEFAULT_DAY_TIMES[f"soundStart_{_i}"] = "17:00" if weekday else "00:00"
    DEFAULT_DAY_TIMES[f"soundEnd_{_i}"] = "09:00" if weekday else "00:00"

DEFAULT_SETTINGS.update(DEFAULT_DAY_TIMES)

SETTINGS_PATH = Path(__file__).resolve().parent / "settings.json"
WEB_DIR = Path(__file__).resolve().parent / "web"
PAGE_ROUTES = {
    "/": (WEB_DIR / "dashboard.html", "text/html; charset=utf-8"),
    "/index.html": (WEB_DIR / "dashboard.html", "text/html; charset=utf-8"),
    "/connections": (WEB_DIR / "connections.html", "text/html; charset=utf-8"),
    "/connections.html": (WEB_DIR / "connections.html", "text/html; charset=utf-8"),
    "/dashboard": (WEB_DIR / "dashboard.html", "text/html; charset=utf-8"),
    "/dashboard.html": (WEB_DIR / "dashboard.html", "text/html; charset=utf-8"),
    "/display": (WEB_DIR / "display.html", "text/html; charset=utf-8"),
    "/display.html": (WEB_DIR / "display.html", "text/html; charset=utf-8"),
    "/diagnostics": (WEB_DIR / "diagnostics.html", "text/html; charset=utf-8"),
    "/diagnostics.html": (WEB_DIR / "diagnostics.html", "text/html; charset=utf-8"),
    "/log-page": (WEB_DIR / "diagnostics.html", "text/html; charset=utf-8"),
    "/style.css": (WEB_DIR / "style.css", "text/css; charset=utf-8"),
    "/nav.js": (WEB_DIR / "nav.js", "application/javascript"),
}
GET_PROXY_PATHS = {"/status", "/do", "/color", "/b", "/vol", "/config"}
POST_PROXY_PATHS = {"/img"}


def _validate_alert_distance(value):
    if isinstance(value, bool):
        raise ValueError("alertDistanceNm must be a number")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError("alertDistanceNm must be finite")
    return round(min(50.0, max(0.1, num)), 1)


def _validate_high_altitude(value):
    if isinstance(value, bool):
        raise ValueError("highAltitudeFt must be a number")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError("highAltitudeFt must be finite")
    return int(round(min(60000.0, max(0.0, num))))


def _validate_bool(value, name="setting"):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    raise ValueError(f"{name} must be a boolean")


def _validate_aeroapi_enabled(value):
    return _validate_bool(value, "aeroapiEnabled")


def _validate_show_all_flights(value):
    return _validate_bool(value, "showAllFlights")


def _validate_tracking_active(value):
    return _validate_bool(value, "trackingActive")


def _validate_tracking_autostart(value):
    return _validate_bool(value, "trackingAutostart")


def _validate_refresh_interval(value):
    if isinstance(value, bool):
        raise ValueError("refreshIntervalSeconds must be a number")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError("refreshIntervalSeconds must be finite")
    return int(round(min(30.0, max(1.0, num))))


def _validate_day_time(value, allow_empty=True):
    if allow_empty and value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("time must be a string")
    value = value.strip()
    if allow_empty and value == "":
        return ""
    parts = value.split(":")
    if len(parts) != 2:
        raise ValueError("time must be HH:MM")
    try:
        hh = int(parts[0])
        mm = int(parts[1])
    except ValueError:
        raise ValueError("time must be HH:MM")
    if hh < 0 or hh > 23 or mm < 0 or mm > 59:
        raise ValueError("time out of range")
    return f"{hh:02d}:{mm:02d}"


SETTING_VALIDATORS = {
    **connections.VALIDATORS,
    "alertDistanceNm": _validate_alert_distance,
    "highAltitudeFt": _validate_high_altitude,
    "aeroapiEnabled": _validate_aeroapi_enabled,
    "trackingActive": _validate_tracking_active,
    "ignoreSchedule": lambda value: _validate_bool(value, "ignoreSchedule"),
    "trackingAutostart": _validate_tracking_autostart,
    "showAllFlights": _validate_show_all_flights,
    "refreshIntervalSeconds": _validate_refresh_interval,
}
for _i in range(7):
    SETTING_VALIDATORS[f"dispStart_{_i}"] = _validate_day_time
    SETTING_VALIDATORS[f"dispEnd_{_i}"] = _validate_day_time
    SETTING_VALIDATORS[f"soundStart_{_i}"] = _validate_day_time
    SETTING_VALIDATORS[f"soundEnd_{_i}"] = _validate_day_time


class TrackerSettings:
    def __init__(self, path=None):
        self._lock = threading.Lock()
        self.path = Path(path) if path is not None else SETTINGS_PATH
        self._values = dict(DEFAULT_SETTINGS)
        self.usage = {}
        self.started_once = False
        self._load()

    def _load(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raw = {}
        if not isinstance(raw, dict):
            raise ValueError("Invalid settings.json")
        migrating = "feederHost" not in raw
        if migrating:
            raw.update(connections.migrate(self.path.with_name("keys.ini")))
            self.started_once = connections.ready({**connections.DEFAULTS, **raw})
        else:
            self.started_once = raw.get("startedOnce") is True
        # The complement of a quiet interval swaps its endpoints on the same day.
        for day in range(7):
            start, end = f"soundStart_{day}", f"soundEnd_{day}"
            old_start, old_end = f"chimeQuietStart_{day}", f"chimeQuietEnd_{day}"
            if start in raw or end in raw or not (old_start in raw or old_end in raw):
                continue
            try:
                first = _validate_day_time(raw.get(old_start, DEFAULT_DAY_TIMES[end]))
                last = _validate_day_time(raw.get(old_end, DEFAULT_DAY_TIMES[start]))
            except ValueError:
                first = last = None
            if first is None:
                raw[start] = raw[end] = ""
            elif not first or not last or first == last:
                raw[start] = raw[end] = "00:00"
            else:
                raw[start], raw[end] = last, first

        for key, validator in SETTING_VALIDATORS.items():
            if key in raw:
                try:
                    self._values[key] = validator(raw[key])
                except (TypeError, ValueError):
                    pass

        if not self._values["aeroApiKey"] or not self._values["aeroApiQuota"]:
            self._values["aeroapiEnabled"] = False
        if migrating:
            self._save(self._values, self.started_once)

    def _save(self, values, started):
        tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        with open(tmp_path, "w", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
            json.dump(dict(values, startedOnce=started), f, indent=2)
            f.write("\n")
        tmp_path.replace(self.path)

    def get(self):
        with self._lock:
            return dict(self._values)

    def record_usage(self, key, cost):
        with self._lock:
            if key != self._values["aeroApiKey"]:
                return
            if cost is None:
                self.usage = {**self.usage, "failed": True}
            else:
                self.usage = {"cost": cost, "updated": time.time()}

    def refresh_usage(self):
        key = self.get()["aeroApiKey"]
        if key:
            try:
                cost = aeroapi.get_usage(key)
            except (OSError, ValueError):
                cost = None
            self.record_usage(key, cost)

    def _payload(self):
        values = dict(self._values)
        has_key = bool(values.pop("aeroApiKey"))
        return {"values": values, "defaults": dict(DEFAULT_SETTINGS), "usage": dict(self.usage),
                "hasApiKey": has_key, "configured": connections.ready(values)}

    def payload(self):
        with self._lock:
            return self._payload()

    def startup(self):
        active = self.started_once and connections.ready(self._values) and self._values["trackingAutostart"]
        self.update({"trackingActive": active})

    def update(self, updates):
        if not isinstance(updates, dict):
            raise ValueError("Expected a JSON object")
        with self._lock:
            values = dict(self._values)
            for key, value in updates.items():
                if key not in SETTING_VALIDATORS:
                    raise ValueError("Unknown setting")
                values[key] = SETTING_VALIDATORS[key](value)
            if not connections.ready(values):
                if "trackingActive" in updates and values["trackingActive"]:
                    raise ValueError("Configure the feeder and matrix in Connections first")
                values["trackingActive"] = False
            if values["aeroapiEnabled"] and not (values["aeroApiKey"] and values["aeroApiQuota"]):
                raise ValueError("Enter an AeroAPI key and spending threshold or disable lookups")
            started = connections.ready(values) and (self.started_once or values["trackingActive"])
            self._save(values, started)
            self.started_once = started
            key_changed = values["aeroApiKey"] != self._values["aeroApiKey"]
            if key_changed:
                self.usage = {}
            self._values = values
        if key_changed:
            self.refresh_usage()
        return self.payload()

    def reset(self):
        return self.update(DEFAULT_SETTINGS)


class TrackerState:
    def __init__(self):
        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self.board_lock = threading.Lock()
        self.shutdown_requested = threading.Event()
        self._feeder_error = None
        self._preview = None
        self._preview_version = 0
        self._marquee = None
        self._marquee_version = 0
        self.scroll_speed = None
        self._border = "off"
        self._paused = False
        self._reason = None
        self._resume_pending = False

        self._lookup = None
        self._lookup_status = ""

    def request_lookup(self, callsign):
        with self._lock:
            self._lookup = callsign
            self._lookup_status = f"Looking for {callsign}..."
        self.wake()

    def take_lookup(self):
        """Consume the most recent request, leaving the slot open for another."""
        with self._lock:
            callsign, self._lookup = self._lookup, None
            return callsign

    def lookup_status(self, message):
        with self._lock:
            if not self._lookup:
                self._lookup_status = message
        print(message, flush=True)

    def is_paused(self):
        with self._lock:
            return self._paused

    def snapshot(self, known_marquee=None):
        with self._lock:
            data = {"paused": self._paused, "reason": self._reason,
                    "feederError": self._feeder_error,
                    "lookup": self._lookup, "lookupStatus": self._lookup_status,
                    "preview": self._preview_version if self._preview is not None else None,
                    "scrollSpeed": self.scroll_speed, "border": self._border}
            if known_marquee is not None:
                data["marqueeVersion"] = self._marquee_version
                if known_marquee != str(self._marquee_version):
                    data["marquee"] = self._marquee
            return data

    def set_preview(self, frame, marquee=None):
        # Keep preview scrolling continuous across telemetry updates.
        with self._lock:
            if self._marquee != marquee:
                self._marquee = marquee
                self._marquee_version = time.time_ns() // 1000
            self._preview = frame
            self._preview_version += 1

    def set_border(self, border):
        with self._lock:
            self._border = border
            self._preview_version += 1

    def preview_png(self):
        with self._lock:
            if self._preview is None or self._paused or self._feeder_error:
                return None
            frame = self._preview.copy()
            border = self._border
        if border in ("normal", "high_altitude"):
            from PIL import ImageDraw
            color = "yellow" if border == "high_altitude" else "red"
            ImageDraw.Draw(frame).rectangle((0, 0, frame.width - 1, frame.height - 1), outline=color)
        output = io.BytesIO()
        frame.save(output, format="PNG")
        return output.getvalue()

    def set_feeder_error(self, error):
        with self._lock:
            self._feeder_error = error

    def request_shutdown(self):
        self.shutdown_requested.set()
        self.wake()

    def pause(self, reason="test"):
        with self._lock:
            previous = (self._paused, self._reason)
            self._paused = True
            self._reason = reason
            self._resume_pending = False
            return previous

    def restore(self, previous):
        with self._lock:
            self._paused, self._reason = previous

    def stop(self):
        with self.board_lock, self._lock:
            self._paused = False
            self._reason = None
            self._resume_pending = False
            self._preview = None
            self._border = "off"
        self.wake()

    def resume(self):
        with self._lock:
            was_paused = self._paused
            self._paused = False
            self._reason = None
            if was_paused:
                self._resume_pending = True
        self._wake_event.set()

    def wake(self):
        self._wake_event.set()

    def consume_resume(self):
        with self._lock:
            pending = self._resume_pending
            self._resume_pending = False
            return pending

    def wait(self, timeout):
        if timeout <= 0:
            self._wake_event.clear()
            return
        deadline = time.monotonic() + timeout
        while not self._wake_event.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(0.5, remaining))
        self._wake_event.clear()


def board_base_url(board_url):
    parsed = urllib.parse.urlsplit(board_url.strip())
    path = parsed.path.rstrip("/")
    if path.endswith("/frame"):
        path = path[: -len("/frame")]
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def pause_reason_for_request(method, path, query):
    if method == "POST" and path == "/img":
        return "image"
    if method == "GET" and path == "/color":
        return "color"
    if method == "GET" and path == "/do":
        params = urllib.parse.parse_qs(query)
        if params.get("c") == ["clear"]:
            return "blank"
    return None


class LogSink:
    def __init__(self, max_chars=1_000_000):
        self._lock = threading.Lock()
        self._chunks = deque()
        self._max_chars = max_chars
        self._offset = 0
        self._stream = str(time.time_ns())

    def write(self, text):
        if not text:
            return
        with self._lock:
            self._offset += len(text)
            self._chunks.append((self._offset, text[-self._max_chars:]))
            cutoff = self._offset - self._max_chars
            while self._chunks[0][0] <= cutoff:
                self._chunks.popleft()
            end, first = self._chunks[0]
            if len(first) > end - cutoff:
                self._chunks[0] = (end, first[-(end - cutoff):])

    def flush(self):
        pass

    def snapshot(self, offset=0, stream=None):
        with self._lock:
            start = max(0, self._offset - self._max_chars)
            reset = stream != self._stream or not start <= offset <= self._offset
            if reset:
                offset = start
            parts = []
            for end, text in reversed(self._chunks):
                if end <= offset:
                    break
                parts.append(text[-(end - offset):])
            return {"text": "".join(reversed(parts)), "offset": self._offset,
                    "stream": self._stream, "reset": reset, "limit": self._max_chars}


log_sink = LogSink()


class Tee:
    def __init__(self, sink, stream):
        self.sink = sink
        self._suppress = True

    def write(self, data):
        if not data:
            return
        self.sink.write(data)

    def flush(self):
        pass

    def __getattr__(self, name):
        return getattr(self.stream, name)


def make_handler(base_url, tracker_state=None, tracker_settings=None, verbose=False):
    settings = tracker_settings if tracker_settings is not None else TrackerSettings()

    settings.refresh_usage()

    class FlightTrackerHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            if verbose:
                super().log_message(format, *args)

        def send_bytes(self, status_code, body, content_type, no_store=False):
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if no_store:
                self.send_header("Cache-Control", "no-store")
            self.finish_response(body)

        def finish_response(self, body=b""):
            try:
                self.end_headers()
                if body:
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                # The browser left before the response finished.
                self.close_connection = True

        def send_json(self, status_code, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_bytes(
                status_code, body, "application/json; charset=utf-8", no_store=True
            )

        def read_body(self):
            length_header = self.headers.get("Content-Length")
            try:
                length = int(length_header)
            except (TypeError, ValueError):
                self.send_bytes(400, b"Invalid Content-Length", "text/plain; charset=utf-8")
                return None

            if length < 0 or length > MAX_POST_BYTES:
                self.send_bytes(413, b"Payload too large", "text/plain; charset=utf-8")
                return None

            return self.rfile.read(length)

        def proxy(self, method, target_path, body=None, content_type=None, timeout=5):
            parsed = urllib.parse.urlsplit(self.path)
            current_url = base_url or connections.board_url(settings.get())
            if not current_url:
                self.send_json(409, {"error": "Configure the matrix first"})
                return
            target_url = current_url + target_path
            if parsed.query:
                target_url += "?" + parsed.query
            headers = {}
            if content_type:
                headers["Content-Type"] = content_type
            req = urllib.request.Request(
                target_url, data=body, headers=headers, method=method
            )

            pause_reason = pause_reason_for_request(method, target_path, parsed.query)
            if pause_reason and tracker_state is not None:
                with tracker_state.board_lock:
                    previous = tracker_state.pause(pause_reason)
                    ok, status_code, resp_body, resp_type = self._send_upstream(
                        req, timeout
                    )
                    if not ok:
                        tracker_state.restore(previous)
                self.send_bytes(status_code, resp_body, resp_type)
                return

            ok, status_code, resp_body, resp_type = self._send_upstream(req, timeout)
            if ok and target_path == "/config" and tracker_state is not None:
                try:
                    tracker_state.scroll_speed = int(json.loads(resp_body)["scrollSpeed"])
                except (TypeError, ValueError, KeyError, OverflowError):
                    pass
            self.send_bytes(status_code, resp_body, resp_type)

        def _send_upstream(self, req, timeout):
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return (
                        200 <= resp.status < 300,
                        resp.status,
                        resp.read(),
                        resp.headers.get("Content-Type", "text/plain"),
                    )
            except urllib.error.HTTPError as e:
                return (
                    False,
                    e.code,
                    e.read(),
                    e.headers.get("Content-Type", "text/plain"),
                )
            except (urllib.error.URLError, OSError) as e:
                msg = f"Board unreachable: {e}".encode("utf-8", errors="replace")
                return False, 502, msg, "text/plain; charset=utf-8"

        def tracker_response(self):
            if tracker_state is None:
                snapshot = {"paused": False, "reason": None, "standalone": True}
            else:
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                snapshot = tracker_state.snapshot(query.get("marquee", [None])[0])
            values = settings.get()
            snapshot["trackingActive"] = values["trackingActive"]
            snapshot["configured"] = connections.ready(values)
            return snapshot

        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            if path == "/" and not connections.ready(settings.get()):
                self.send_response(302)
                self.send_header("Location", "/connections")
                self.finish_response()
                return
            if path in PAGE_ROUTES:
                page, content_type = PAGE_ROUTES[path]
                try:
                    body = page.read_bytes()
                except OSError as e:
                    self.send_bytes(500, str(e).encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self.send_bytes(200, body, content_type, no_store=True)
                return

            if path == "/preview.png":
                image = tracker_state.preview_png() if tracker_state and settings.get()["trackingActive"] else None
                self.send_bytes(200 if image else 204, image or b"", "image/png", no_store=True)
                return

            if path == "/tracker":
                self.send_json(200, self.tracker_response())
                return

            if path == "/settings":
                self.send_json(200, settings.payload())
                return

            if path == "/log":
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                try:
                    offset = int(query.get("offset", ["0"])[0])
                except ValueError:
                    self.send_json(400, {"error": "Invalid log offset"})
                    return
                self.send_json(200, log_sink.snapshot(offset, query.get("stream", [None])[0]))
                return

            if path in GET_PROXY_PATHS:
                self.proxy("GET", path, timeout=5)
                return

            self.send_bytes(404, b"Not found", "text/plain; charset=utf-8")

        def do_POST(self):
            origin = self.headers.get("Origin")
            if origin and origin != "http://" + self.headers.get("Host", ""):
                self.send_json(403, {"error": "Use the tracker page to change settings"})
                return
            path = urllib.parse.urlsplit(self.path).path
            if path.startswith("/connections/test/"):
                try:
                    message = connections.probe(path.split("/")[-1], settings.get())
                except (ValueError, TypeError, KeyError, OSError, OverflowError):
                    self.send_json(400, {"error": "Connection failed. Check the saved settings and device."})
                    return
                self.send_json(200, {"message": message})
                return
            if path == "/tracker/flight":
                body = self.read_body()
                if body is None:
                    return
                try:
                    data = json.loads(body)
                    value = data.get("callsign") if isinstance(data, dict) else None
                    ident = value.strip() if isinstance(value, str) else ""
                except ValueError:
                    ident = ""
                if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,7}", ident):
                    self.send_json(400, {"error": "Enter a callsign of up to 8 letters, digits or hyphens."})
                elif tracker_state is None or not connections.ready(settings.get()):
                    self.send_json(409, {"error": "Run the tracker and configure the feeder and matrix first."})
                else:
                    tracker_state.request_lookup(ident.upper())
                    self.send_json(202, {"message": f"Looking for {ident.upper()}..."})
                return
            if path in ("/tracker/start", "/tracker/resume"):
                try:
                    payload = settings.update({"trackingActive": True})
                except ValueError as exc:
                    self.send_json(409, {"error": str(exc)})
                    return
                if tracker_state is not None:
                    tracker_state.resume()
                    tracker_state.wake()
                response = dict(payload)
                response["tracker"] = self.tracker_response()
                self.send_json(200, response)
                return

            if path == "/tracker/stop":
                payload = settings.update({"trackingActive": False})
                if tracker_state is not None:
                    tracker_state.stop()
                response = dict(payload)
                response["tracker"] = self.tracker_response()
                self.send_json(200, response)
                return

            if path == "/shutdown":
                self.send_json(200, {"ok": True})
                if tracker_state is None:
                    self.server.shutdown()
                else:
                    tracker_state.request_shutdown()
                return
            if path == "/settings":
                body = self.read_body()
                if body is None:
                    return
                try:
                    updates = json.loads(body.decode("utf-8"))
                    payload = settings.update(updates)
                except (TypeError, ValueError, OverflowError) as e:
                    self.send_json(400, {"error": str(e)})
                    return
                if tracker_state is not None:
                    tracker_state.wake()
                self.send_json(200, payload)
                return

            if path == "/settings/reset":
                payload = settings.reset()
                if tracker_state is not None:
                    tracker_state.wake()
                self.send_json(200, payload)
                return

            if path not in POST_PROXY_PATHS:
                self.send_bytes(404, b"Not found", "text/plain; charset=utf-8")
                return

            body = self.read_body()
            if body is None:
                return
            content_type = self.headers.get("Content-Type", "text/plain")
            self.proxy("POST", path, body=body, content_type=content_type, timeout=10)

    return FlightTrackerHandler


def start_in_background(
    board_url="",
    host="0.0.0.0",
    port=DEFAULT_PORT,
    tracker_state=None,
    tracker_settings=None,
):
    base_url = board_base_url(board_url)
    server = ThreadingHTTPServer(
        (host, port),
        make_handler(
            base_url,
            tracker_state=tracker_state,
            tracker_settings=tracker_settings,
            verbose=False,
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"Web UI serving on http://{host}:{server.server_port}")
    return server


def main():
    parser = argparse.ArgumentParser(description="Serve Flight Tracker web UI")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--board-url", default=None)
    args = parser.parse_args()

    url = args.board_url or ""
    base_url = board_base_url(url)
    sys.stdout = Tee(log_sink, sys.stdout)
    server = ThreadingHTTPServer(
        (args.host, args.port),
        make_handler(
            base_url,
            tracker_state=None,
            tracker_settings=TrackerSettings(),
            verbose=True,
        ),
    )
    print(f"Web UI serving on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
