import argparse
import configparser
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_BOARD_URL = "http://matrix-driver.local/frame"
DEFAULT_PORT = 8090
MAX_POST_BYTES = 64 * 1024

WEB_DIR = Path(__file__).resolve().parent / "web"
PAGE_ROUTES = {
    "/": (WEB_DIR / "index.html", "text/html; charset=utf-8"),
    "/index.html": (WEB_DIR / "index.html", "text/html; charset=utf-8"),
    "/test": (WEB_DIR / "test.html", "text/html; charset=utf-8"),
    "/test.html": (WEB_DIR / "test.html", "text/html; charset=utf-8"),
    "/advanced": (WEB_DIR / "advanced.html", "text/html; charset=utf-8"),
    "/advanced.html": (WEB_DIR / "advanced.html", "text/html; charset=utf-8"),
    "/style.css": (WEB_DIR / "style.css", "text/css; charset=utf-8"),
}
GET_PROXY_PATHS = {"/status", "/do", "/color", "/b", "/vol", "/config"}
POST_PROXY_PATHS = {"/img"}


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

    def consume_resume(self):
        with self._lock:
            pending = self._resume_pending
            self._resume_pending = False
            return pending

    def wait(self, timeout):
        if timeout <= 0:
            self._wake_event.clear()
            return
        self._wake_event.wait(timeout)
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


def make_handler(base_url, tracker_state=None, verbose=False):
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
                if tracker_state is None:
                    self.send_json(200, {"paused": False, "reason": None, "standalone": True})
                else:
                    self.send_json(200, tracker_state.snapshot())
                return

            if path in GET_PROXY_PATHS:
                self.proxy("GET", path, timeout=5)
                return

            self.send_bytes(404, b"Not found", "text/plain; charset=utf-8")

        def do_POST(self):
            path = urllib.parse.urlsplit(self.path).path
            if path == "/tracker/resume":
                if tracker_state is None:
                    self.send_json(200, {"paused": False, "reason": None, "standalone": True})
                else:
                    tracker_state.resume()
                    self.send_json(200, tracker_state.snapshot())
                return

            if path not in POST_PROXY_PATHS:
                self.send_bytes(404, b"Not found", "text/plain; charset=utf-8")
                return

            length_header = self.headers.get("Content-Length")
            try:
                length = int(length_header)
            except (TypeError, ValueError):
                self.send_bytes(400, b"Invalid Content-Length", "text/plain; charset=utf-8")
                return

            if length < 0 or length > MAX_POST_BYTES:
                self.send_bytes(413, b"Payload too large", "text/plain; charset=utf-8")
                return

            body = self.rfile.read(length)
            content_type = self.headers.get("Content-Type", "text/plain")
            self.proxy("POST", path, body=body, content_type=content_type, timeout=10)

    return FlightTrackerHandler


def start_in_background(board_url, host="0.0.0.0", port=DEFAULT_PORT, tracker_state=None):
    base_url = board_base_url(board_url)
    server = ThreadingHTTPServer(
        (host, port),
        make_handler(base_url, tracker_state=tracker_state, verbose=False),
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
    server = ThreadingHTTPServer(
        (args.host, args.port),
        make_handler(base_url, tracker_state=None, verbose=True),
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
