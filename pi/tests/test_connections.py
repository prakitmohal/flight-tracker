import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import connections
import web_server


class ConnectionTests(unittest.TestCase):
    @patch("connections.location", return_value=(40, -70))
    @patch("connections.requests.get")
    def test_optional_site_altitude(self, get, location):
        values = {"feederHost": "receiver.local", "feederPort": "8080"}
        get.return_value.json.side_effect = [{"alt": "125"}, {}, {"alt": "nan"}, requests.Timeout()]
        self.assertEqual(connections.receiver_site(values), ((40, -70), 125))
        self.assertEqual(get.call_args.args[0], "http://receiver.local/api/base_info")
        for _ in range(3):
            self.assertEqual(connections.receiver_site(values), ((40, -70), None))

    def setUp(self):
        usage = patch("aeroapi.get_usage", return_value=1.25)
        self.usage = usage.start()
        self.addCleanup(usage.stop)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "settings.json"

    def launch(self):
        self.settings = web_server.TrackerSettings(self.path)
        self.settings.startup()
        self.state = web_server.TrackerState()
        server = web_server.start_in_background(
            host="127.0.0.1", port=0, tracker_settings=self.settings,
            tracker_state=self.state)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"

    def post(self, path, **data):
        return requests.post(self.url + path, json=data, timeout=3)

    def test_flap_sound_test_does_not_pause_tracking(self):
        self.launch()
        self.settings.update({"matrixHost": "matrix.local"})
        with patch("web_server.urllib.request.urlopen") as upstream:
            response = upstream.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b"ok"
            response.headers.get.return_value = "text/plain"
            result = requests.get(self.url + "/do?c=flapTest", timeout=3)
        self.assertEqual(result.text, "ok")
        self.assertEqual(upstream.call_args.args[0].full_url, "http://matrix.local/do?c=flapTest")
        self.assertFalse(self.state.is_paused())

    def test_setup(self):
        self.launch()
        self.assertTrue(requests.get(self.url, timeout=3).url.endswith("/connections"))
        self.assertEqual(self.post("/tracker/start").status_code, 409)
        self.assertEqual(self.post("/settings", trackingActive=True).status_code, 400)
        for port in ("0", "65536", "xyz"):
            self.assertEqual(self.post("/settings", feederPort=port).status_code, 400)
        result = self.post("/settings", feederHost="localhost", feederPort=8080,
                           aeroApiKey="dummy-secret", aeroApiQuota=5)
        self.assertNotIn("dummy-secret", result.text)
        self.assertTrue(result.json()["configured"])
        fresh = web_server.TrackerSettings(self.path)
        fresh.startup()
        self.assertFalse(fresh.get()["trackingActive"])
        self.assertTrue(self.post("/tracker/start").ok)
        fresh = web_server.TrackerSettings(self.path)
        fresh.startup()
        self.assertTrue(fresh.get()["trackingActive"])
        self.assertNotIn("dummy-secret", requests.get(self.url + "/settings", timeout=3).text)
        for key in ("feederHost", "feederPort", "matrixHost"):
            value = self.settings.get()[key]
            self.assertFalse(self.post("/settings", **{key: " "}).json()["values"]["trackingActive"])
            self.assertEqual(self.post("/tracker/start").status_code, 409)
            self.post("/settings", **{key: value})
        self.assertEqual(self.settings.get()["aeroApiKey"], "dummy-secret")

    def test_preview_tracks_frame_border_and_stop(self):
        from io import BytesIO
        from PIL import Image

        self.launch()
        url = self.url + "/preview.png"
        self.assertEqual(requests.get(url, timeout=3).status_code, 204)
        self.post("/settings", feederHost="localhost", feederPort=8080)
        self.post("/tracker/start")
        frame = Image.new("RGB", (128, 64), "navy")
        self.state.set_preview(frame)
        for alert, color in [("normal", "red"), ("high_altitude", "yellow"), ("off", "navy")]:
            version = self.state.snapshot()["preview"]
            self.state.set_border(alert)
            self.assertGreater(self.state.snapshot()["preview"], version)
            response = requests.get(url, timeout=3)
            image = Image.open(BytesIO(response.content))
            self.assertEqual(image.size, frame.size)
            self.assertEqual(image.getpixel((0, 0)), Image.new("RGB", (1, 1), color).getpixel((0, 0)))
            self.assertEqual(image.getpixel((1, 1)), frame.getpixel((1, 1)))
        self.state.pause()
        self.assertEqual(requests.get(url, timeout=3).status_code, 204)
        self.state.resume()
        self.post("/tracker/stop")
        self.assertEqual(requests.get(url, timeout=3).status_code, 204)

    def test_marquee_only_sent_on_change(self):
        from PIL import Image
        self.launch()
        frame = Image.new("RGB", (128, 64))
        marquee = ({"aw": 8, "ah": 1, "at": 45, "cw": 0}, "ff")
        self.state.set_preview(frame, marquee)
        url = self.url + "/tracker?marquee="
        first = requests.get(url + "-1", timeout=3).json()
        self.assertEqual(first["marquee"], list(marquee))
        self.state.set_preview(frame, marquee)
        current = url + str(first["marqueeVersion"])
        self.assertNotIn("marquee", requests.get(current, timeout=3).json())
        self.state.set_preview(frame)
        self.assertIsNone(requests.get(current, timeout=3).json()["marquee"])

    def test_usage_is_cached_and_cleared_on_key_change(self):
        self.launch()
        self.usage.assert_not_called()
        saved = self.post("/settings", aeroApiKey="test-key").json()
        self.assertEqual(saved["usage"]["cost"], 1.25)
        self.settings.record_usage("test-key", 2.50)
        self.settings.record_usage("test-key", None)
        for _ in range(2):
            usage = requests.get(self.url + "/settings", timeout=3).json()["usage"]
            self.assertTrue(usage["failed"])
            self.assertEqual(usage["cost"], 2.50)
        self.usage.assert_called_once_with("test-key")
        self.post("/settings", aeroApiKey="")
        self.settings.record_usage("test-key", 3.00)
        self.assertEqual(self.settings.payload()["usage"], {})

    def test_migration(self):
        ini = self.path.with_name("keys.ini")
        ini.write_text("[settings]\nlocalIp=foo.local:8080\nboardUrl=http://matrix.local/frame\naeroApiKey=sample\n")
        self.path.write_text(json.dumps({"trackingAutostart": False, "alertDistanceNm": 3}))
        self.launch()
        self.usage.assert_called_once_with("sample")
        values = self.settings.get()
        self.assertEqual(values["feederHost"], "foo.local")
        self.assertEqual(values["matrixHost"], "matrix.local")
        self.assertEqual(values["alertDistanceNm"], 3)
        self.assertFalse(values["trackingActive"])
        self.assertTrue(self.post("/settings", feederHost="new.local").ok)
        self.assertEqual(web_server.TrackerSettings(self.path).get()["feederHost"], "new.local")

    def test_devices(self):
        self.launch()
        self.post("/settings", feederHost="feed.local", feederPort=80, matrixHost="matrix.local")
        with patch("connections.read_json", side_effect=[
                {"lat": 40, "lon": -70}, {"aircraft": []}, {"on": False}, OSError()]):
            self.assertEqual(self.post("/connections/test/feeder").json(),
                             {"message": "Feeder connected"})
            self.assertTrue(self.post("/connections/test/matrix").ok)
            self.assertFalse(self.post("/connections/test/matrix").ok)
        self.assertTrue(self.post("/tracker/start").ok)

    def test_tracker_waits_then_retries(self):
        import runpy
        import sys
        import connections

        main = runpy.run_path(str(Path(__file__).resolve().parents[1] / "flight-tracker.py"))["main"]
        settings = web_server.TrackerSettings(self.path)
        state = web_server.TrackerState()
        steps = []

        def wait(seconds):
            steps.append(seconds)
            if len(steps) == 1:
                settings.update(dict(feederHost="localhost", feederPort=80))
            elif len(steps) == 2:
                settings.update(dict(trackingActive=True))
            elif len(steps) == 4:
                raise KeyboardInterrupt

        state.wait = wait
        with (patch.object(sys, "argv", ["flight-tracker.py"]),
              patch.object(sys, "stdout", sys.stdout),
              patch.object(web_server, "TrackerSettings", return_value=settings),
              patch.object(web_server, "TrackerState", return_value=state),
              patch.object(web_server, "start_in_background") as start,
              patch.dict(main.__globals__, is_display_scheduled=lambda *args: True),
              patch.object(connections, "receiver_site", side_effect=[OSError(), ((40, -70), None)]) as location,
              patch("renderer.init_font"), patch("routes.init"),
              patch("board.BoardClient") as client,
              patch("requests.Session") as session):
            client.return_value.base_url = "http://matrix-driver.local"
            session.return_value.get.return_value.json.return_value = {"aircraft": [], "now": time.time()}
            self.assertEqual(main(), 0)
            client.return_value.set_display_power.assert_called_with(False)
            client.return_value.set_alert_border.assert_called_with(False, False)
            client.return_value.session.close.assert_called_once()
            start.return_value.shutdown.assert_called_once()
            start.assert_called_once()
            self.assertEqual(location.call_count, 2)
            client.return_value.send_heartbeat.assert_called_once()
            session.return_value.get.assert_called_once_with(
                "http://localhost:80/data/aircraft.json", timeout=10)

    def test_stop_clears_diagnostic_pause(self):
        self.launch()
        self.post("/settings", feederHost="localhost", feederPort=80)
        self.post("/tracker/start")
        self.state.pause("image")
        status = self.post("/tracker/stop").json()["tracker"]
        self.assertFalse(status["trackingActive"])
        self.assertFalse(status["paused"])
        self.assertIsNone(status["reason"])
        self.assertFalse(self.state.consume_resume())

    def test_stop_and_schedule_clear_active_alert_before_power_off(self):
        import runpy
        from contextlib import ExitStack
        from unittest.mock import call

        track = runpy.run_path(str(Path(__file__).resolve().parents[1] / "flight-tracker.py"))["track"]
        for stop in (True, False):
            with self.subTest(manual_stop=stop), ExitStack() as cleanup:
                settings = web_server.TrackerSettings(self.path)
                settings.update(dict(feederHost="localhost", feederPort=80, trackingActive=True))
                state = web_server.TrackerState()
                board = Mock(base_url="http://matrix-driver.local")
                feed = Mock()
                feed.get.return_value.json.return_value = {
                    "now": time.time(), "aircraft": [
                        dict(flight="UAL123", lat=40, lon=-70, alt_baro=3000)]}
                scheduled = Mock(return_value=True)

                def wait(seconds):
                    if board.set_display_power.call_args == call(False):
                        state.request_shutdown()
                    else:
                        board.set_alert_border.assert_called_once_with(True, True, False)
                        board.reset_mock()
                        if stop:
                            settings.update({"trackingActive": False})
                        else:
                            scheduled.return_value = False

                state.wait = wait
                with (patch.dict(track.__globals__, is_display_scheduled=scheduled,
                                 is_chime_scheduled=lambda *args: True, show_message=Mock()),
                      patch("connections.receiver_site", return_value=((40, -70), None)),
                      patch("renderer.init_font"), patch("renderer.display_signature"),
                      patch("routes.init"), patch("routes.lookup_route", return_value=("", "")),
                      patch("board.BoardClient", return_value=board)):
                    track(state, settings, feed, cleanup)
                board.assert_has_calls([call.set_alert_border(False, False),
                                        call.blank_screen(), call.set_display_power(False)])
                self.assertEqual(state.snapshot()["border"], "off")

    def test_refresh_limit_and_shutdown(self):
        self.launch()
        result = self.post("/settings", refreshIntervalSeconds=60)
        self.assertEqual(result.json()["values"]["refreshIntervalSeconds"], 30)
        self.assertTrue(self.post("/shutdown").ok)
        self.assertTrue(self.state.shutdown_requested.wait(1))

    def test_feed_outage_and_recovery(self):
        import runpy
        from contextlib import ExitStack

        track = runpy.run_path(str(Path(__file__).resolve().parents[1] / "flight-tracker.py"))["track"]
        settings = web_server.TrackerSettings(self.path)
        settings.update(dict(feederHost="localhost", feederPort=80, trackingActive=True))
        state = web_server.TrackerState()
        board = Mock(base_url="http://matrix-driver.local")
        session = Mock()
        fresh = {"now": time.time(), "aircraft": []}
        session.get.return_value.json.side_effect = [
            fresh, requests.Timeout(), {"now": 1, "aircraft": []}, fresh,
        ]
        clock = [0]
        observations = []

        def wait(seconds):
            observations.append((state.snapshot()["feederError"], board.blank_screen.call_count))
            clock[0] += 10
            if len(observations) == 4:
                state.request_shutdown()

        state.wait = wait
        with (patch.dict(track.__globals__, is_display_scheduled=lambda *args: True),
              patch("connections.receiver_site", return_value=((40, -70), None)),
              patch("renderer.init_font"), patch("routes.init"),
              patch("time.monotonic", side_effect=lambda: clock[0]),
              patch("board.BoardClient", return_value=board), ExitStack() as cleanup):
            track(state, settings, session, cleanup)
            self.assertEqual([bool(error) for error, _ in observations], [False, True, True, False])
            self.assertEqual([count for _, count in observations], [1, 1, 1, 2])
            self.assertEqual(board.send_heartbeat.call_count, 4)
        board.set_display_power.assert_called_with(False)
