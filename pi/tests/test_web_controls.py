import io
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image
import renderer
from web_server import TrackerSettings, TrackerState
from unittest.mock import Mock

from web_server import LogSink, SETTING_VALIDATORS, make_handler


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

    def test_layout_save_reload_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            settings = TrackerSettings(path)
            layout = dict(renderer.DEFAULT_LAYOUT, airline=[64, 54])
            result = settings.update({"layout": layout})
            self.assertEqual(result["defaults"]["layout"]["airline"], [64, 56])
            with self.assertRaises(ValueError):
                settings.update({"layout": dict(layout, airline=[64, 59])})
            self.assertEqual(TrackerSettings(path).get()["layout"], layout)

    def test_layout_preview_uses_current_frame_without_applying(self):
        state = TrackerState()
        handler = make_handler("http://localhost", state, Mock())
        request = handler.__new__(handler)
        request.path = "/layout-preview"
        request.headers = {}
        request.send_bytes = Mock()
        layout = dict(renderer.DEFAULT_LAYOUT, flight=[40, 8])
        request.read_body = Mock(return_value=json.dumps(layout).encode())
        request.do_POST()
        sample = Image.open(io.BytesIO(request.send_bytes.call_args.args[1]))
        self.assertEqual(sample.size, (128, 64))
        fields = dict(flight="AB123", distance="", origin="", destination="",
                      altitude="", heading="", speed="", aircraft="", airline="",
                      layout=renderer.DEFAULT_LAYOUT)
        original = renderer.render_fields(fields, None)
        state.set_preview(original, source=(fields, None))
        request.do_POST()
        preview = Image.open(io.BytesIO(request.send_bytes.call_args.args[1]))
        expected = renderer.render_fields(dict(fields, layout=layout), None)
        self.assertEqual(preview.tobytes(), expected.tobytes())
        self.assertNotEqual(preview.tobytes(), original.tobytes())
        self.assertEqual(state.layout_source()[0]["layout"]["flight"], [37, 8])
