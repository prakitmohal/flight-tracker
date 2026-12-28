import argparse
import configparser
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

DEFAULT_BOARD_URL = "http://matrix-driver.local"
DEFAULT_PORT = 8090
MAX_POST_BYTES = 64 * 1024

DEFAULT_SETTINGS = {
    "alertDistanceNm": 1.5,
    "highAltitudeFt": 20000,
    "aeroapiEnabled": False,
    "trackingActive": False,
    "trackingAutostart": True,
    "refreshIntervalSeconds": 2,
    "showAllFlights": True,
}

DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
DEFAULT_DAY_TIMES = {}
for _i in range(7):
    DEFAULT_DAY_TIMES[f"dispStart_{_i}"] = "09:00"
    DEFAULT_DAY_TIMES[f"dispEnd_{_i}"] = "21:00"
    if 1 <= _i <= 5:
        DEFAULT_DAY_TIMES[f"chimeQuietStart_{_i}"] = "09:00"
        DEFAULT_DAY_TIMES[f"chimeQuietEnd_{_i}"] = "17:00"
    else:
        DEFAULT_DAY_TIMES[f"chimeQuietStart_{_i}"] = ""
        DEFAULT_DAY_TIMES[f"chimeQuietEnd_{_i}"] = ""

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
    return int(round(min(60.0, max(1.0, num))))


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
    "alertDistanceNm": _validate_alert_distance,
    "highAltitudeFt": _validate_high_altitude,
    "aeroapiEnabled": _validate_aeroapi_enabled,
    "trackingActive": _validate_tracking_active,
    "trackingAutostart": _validate_tracking_autostart,
    "showAllFlights": _validate_show_all_flights,
    "refreshIntervalSeconds": _validate_refresh_interval,
}
for _i in range(7):
    SETTING_VALIDATORS[f"dispStart_{_i}"] = _validate_day_time
    SETTING_VALIDATORS[f"dispEnd_{_i}"] = _validate_day_time
    SETTING_VALIDATORS[f"chimeQuietStart_{_i}"] = _validate_day_time
    SETTING_VALIDATORS[f"chimeQuietEnd_{_i}"] = _validate_day_time


class TrackerSettings:
    def __init__(self, path=None):
        self._lock = threading.Lock()
        self.path = Path(path) if path is not None else SETTINGS_PATH
        self._values = dict(DEFAULT_SETTINGS)
        self._load()

    def _load(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        for key, validator in SETTING_VALIDATORS.items():
            if key in raw:
                try:
                    self._values[key] = validator(raw[key])
                except (TypeError, ValueError):
                    pass

    def _save(self):
        tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(self._values, indent=2) + "\n", encoding="utf-8")
        tmp_path.replace(self.path)

    def get(self):
        with self._lock:
            return dict(self._values)

    def payload(self):
        with self._lock:
            return {
                "values": dict(self._values),
                "defaults": dict(DEFAULT_SETTINGS),
            }

    def update(self, updates):
        if not isinstance(updates, dict):
            raise ValueError("Expected a JSON object")
        with self._lock:
            next_values = dict(self._values)
            for key, value in updates.items():
                if key not in SETTING_VALIDATORS:
                    raise ValueError(f"Unknown setting: {key}")
                next_values[key] = SETTING_VALIDATORS[key](value)
            self._values = next_values
            self._save()
            return {
                "values": dict(self._values),
                "defaults": dict(DEFAULT_SETTINGS),
            }

    def reset(self):
        with self._lock:
            self._values = dict(DEFAULT_SETTINGS)
            self._save()
            return {
                "values": dict(self._values),
                "defaults": dict(DEFAULT_SETTINGS),
            }


class TrackerState:
    def __init__(self):
        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self.board_lock = threading.Lock()
        self._paused = False
        self._reason = None
        self._resume_pending = False

    def is_paused(self):
        with self._lock:
            return self._paused

    def snapshot(self):
        with self._lock:
            return {"paused": self._paused, "reason": self._reason}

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


def load_board_url(keys_path=None):
    config = configparser.ConfigParser()
    path = Path(keys_path) if keys_path else Path(__file__).resolve().parent / "keys.ini"
    config.read(path)
    if config.has_section("settings"):
        configured = config["settings"].get("boardUrl", "").strip()
        if configured:
            return configured
    return DEFAULT_BOARD_URL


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
    def __init__(self):
        self._lock = threading.Lock()
        self._buffer = io.StringIO()
        self._offset = 0
        self._max_chars = 1_000_000
        self._terminal = None

    def write(self, text):
        if not text:
            return
        with self._lock:
            self._buffer.write(text)
            self._offset += len(text)
            if self._offset > self._max_chars:
                overflow = self._offset - self._max_chars
                removed = self._buffer.read(overflow)
                self._offset -= len(removed)

    def flush(self):
        if self._terminal is not None:
            self._terminal.flush()

    def snapshot(self):
        with self._lock:
            return self._buffer.getvalue()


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
            self.end_headers()
            self.wfile.write(body)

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
            target_url = base_url + target_path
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

            _, status_code, resp_body, resp_type = self._send_upstream(req, timeout)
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
                snapshot = tracker_state.snapshot()
            snapshot["trackingActive"] = settings.get()["trackingActive"]
            return snapshot

        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            if path in PAGE_ROUTES:
                page, content_type = PAGE_ROUTES[path]
                try:
                    body = page.read_bytes()
                except OSError as e:
                    self.send_bytes(500, str(e).encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self.send_bytes(200, body, content_type, no_store=True)
                return

            if path == "/tracker":
                self.send_json(200, self.tracker_response())
                return

            if path == "/settings":
                self.send_json(200, settings.payload())
                return

            if path == "/log":
                self.send_json(200, {"text": log_sink.snapshot()})
                return

            if path in GET_PROXY_PATHS:
                self.proxy("GET", path, timeout=5)
                return

            self.send_bytes(404, b"Not found", "text/plain; charset=utf-8")

        def do_POST(self):
            path = urllib.parse.urlsplit(self.path).path
            if path == "/tracker/start":
                payload = settings.update({"trackingActive": True})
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
                    tracker_state.wake()
                response = dict(payload)
                response["tracker"] = self.tracker_response()
                self.send_json(200, response)
                return

            if path == "/shutdown":
                self.send_json(200, {"ok": True})
                threading.Timer(0.1, lambda: os._exit(0)).start()
                return
                settings.update({"trackingActive": True})
                if tracker_state is not None:
                    tracker_state.resume()
                self.send_json(200, self.tracker_response())
                return

            if path == "/settings":
                body = self.read_body()
                if body is None:
                    return
                try:
                    updates = json.loads(body.decode("utf-8"))
                    payload = settings.update(updates)
                except (UnicodeDecodeError, ValueError) as e:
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
    board_url,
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
    print(f"Web UI serving on http://{host}:{server.server_port} (board: {base_url})")
    return server


def main():
    parser = argparse.ArgumentParser(description="Serve Flight Tracker web UI")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--board-url", default=None)
    args = parser.parse_args()

    url = args.board_url or load_board_url()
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
    print(f"Web UI serving on http://{args.host}:{args.port} (board: {base_url})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
