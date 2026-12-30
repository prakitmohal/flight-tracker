import json
from pathlib import Path
import tempfile
import unittest

from unittest.mock import Mock

from web_server import TrackerSettings, LogSink, SETTING_VALIDATORS, make_handler


class WebControlsTests(unittest.TestCase):
    def test_client_disconnect_during_response(self):
        handler = make_handler("http://localhost", tracker_settings=Mock())
        for failure in (BrokenPipeError, ConnectionResetError):
            for write in (1, 2):  # headers, then body
                with self.subTest(failure=failure, write=write):
                    request = handler.__new__(handler)
                    request.requestline = "GET / HTTP/1.1"
                    request.request_version = "HTTP/1.1"
                    request.close_connection = False
                    request.wfile = Mock()
                    request.wfile.write.side_effect = [None] * (write - 1) + [failure()]
                    request.send_bytes(200, b"ok", "text/plain")
                    self.assertTrue(request.close_connection)
                    self.assertEqual(request.wfile.write.call_count, write)

    def test_unexpected_write_error_propagates(self):
        handler = make_handler("http://localhost", tracker_settings=Mock())
        request = handler.__new__(handler)
        request.requestline = "GET / HTTP/1.1"
        request.request_version = "HTTP/1.1"
        request.wfile = Mock()
        request.wfile.write.side_effect = [None, OSError("unexpected")]
        with self.assertRaisesRegex(OSError, "unexpected"):
            request.send_bytes(200, b"ok", "text/plain")

    def test_clear_schedule(self):
        for field in ("dispStart", "dispEnd", "chimeQuietStart", "chimeQuietEnd"):
            self.assertEqual(SETTING_VALIDATORS[field + "_1"](""), "")

    def test_log_cursor(self):
        log = LogSink(max_chars=5)
        log.write("abc")
        first = log.snapshot()
        log.write("def")
        cursor = first["offset"], first["stream"]
        self.assertEqual(log.snapshot(*cursor)["text"], "def")
        self.assertEqual(log.snapshot()["text"], "bcdef")
        log.write("123456789")
        self.assertTrue(log.snapshot(*cursor)["reset"])
        self.assertEqual(log.snapshot(*cursor)["text"], "56789")
        self.assertEqual(log.snapshot(15, first["stream"])["text"], "")
        self.assertTrue(log.snapshot(15, "previous-run")["reset"])

    def test_old_layout_is_ignored_without_losing_other_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(json.dumps({"feederHost": "", "layout": {"flight": [37, 7]},
                                        "ignoreSchedule": True}), encoding="utf-8")
            settings = TrackerSettings(path)
            self.assertNotIn("layout", settings.get())
            self.assertTrue(settings.get()["ignoreSchedule"])
            with self.assertRaises(ValueError):
                settings.update({"layout": {}})
