import runpy
import time
import unittest

from concurrent.futures import Future
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

import requests

import aeroapi
import web_server


class AeroApiTests(unittest.TestCase):
    @patch.object(aeroapi.SESSION, "get")
    def test_diagnostics_logs_each_request_without_credentials(self, get):
        usage = Mock(status_code=200)
        usage.json.return_value = {"total_cost": 1.25}
        flight = Mock(status_code=200)
        flight.json.return_value = {"flights": []}
        get.side_effect = [usage, usage, flight]
        sink = web_server.LogSink()
        with redirect_stdout(web_server.Tee(sink, None)):
            aeroapi.get_usage("private-key")
            aeroapi.lookup_route_if_allowed("private-key", 5, "UAL123", "N123")
            aeroapi.lookup_route_if_allowed("private-key", 5, "CFHRL", "C-FHRL")
        log = sink.snapshot()["text"]
        self.assertEqual(get.call_count, 3)
        self.assertEqual(log.count(" started"), 3)
        self.assertEqual(log.count("HTTP 200 in "), 3)
        self.assertIn("GET /account/usage (usage refresh) started", log)
        self.assertIn("GET /account/usage (quota check) started", log)
        self.assertIn("GET /flights/UAL123 (flight lookup) started", log)
        self.assertRegex(log, r"\[\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d.*?\] AeroAPI #\d+")
        self.assertNotIn("private-key", log)

    @patch.object(aeroapi.SESSION, "get")
    def test_diagnostics_logs_http_and_network_errors(self, get):
        rejected = Mock(status_code=429)
        rejected.raise_for_status.side_effect = requests.HTTPError()
        get.side_effect = [rejected, requests.Timeout()]
        sink = web_server.LogSink()
        with redirect_stdout(web_server.Tee(sink, None)):
            with self.assertRaises(requests.HTTPError):
                aeroapi.get_usage("key")
            with self.assertRaises(requests.Timeout):
                aeroapi.lookup_enroute_route("key", "DAL582")
        log = sink.snapshot()["text"]
        self.assertIn("HTTP 429 in ", log)
        self.assertRegex(log, r"GET /flights/DAL582 .*Timeout after \d+ ms")

    @patch.object(aeroapi.SESSION, "get")
    def test_ineligible_identifiers_skip_all_requests(self, get):
        for ident in ("", " n123 "):
            self.assertIsNone(aeroapi.lookup_route_if_allowed("key", 5, ident, "N123"))
        get.assert_not_called()

    @patch.object(aeroapi.SESSION, "get")
    def test_threshold_blocks_flight_request(self, get):
        get.return_value.json.return_value = {"total_cost": 5}
        self.assertIsNone(aeroapi.lookup_route_if_allowed("key", 5, "UAL123", "N123"))
        get.assert_called_once()
        self.assertTrue(get.call_args.args[0].endswith("/account/usage"))

    @patch.object(aeroapi.SESSION, "get")
    def test_local_display_does_not_wait_for_quota_check(self, get):
        track = runpy.run_path(str(Path(__file__).resolve().parents[1] / "flight-tracker.py"))["track"]
        settings = Mock()
        settings.get.return_value = dict(
            web_server.DEFAULT_SETTINGS, feederHost="localhost", feederPort="80",
            trackingActive=True, aeroapiEnabled=True, aeroApiKey="key", aeroApiQuota="5")
        state = web_server.TrackerState()
        state.wait = lambda seconds: state.request_shutdown()
        board = Mock(base_url="http://matrix-driver.local")
        feeder = Mock()
        feeder.get.return_value.json.return_value = {
            "now": time.time(), "aircraft": [
                dict(flight="UAL123", lat=40, lon=-70, alt_baro=3000)]}

        displayed = Event()

        def request(url, **kwargs):
            board.set_alert_border.assert_called_once_with(True, True, False)
            self.assertEqual(kwargs["timeout"], 3)
            self.assertTrue(displayed.wait(2))
            if url.endswith("/account/usage"):
                response = Mock()
                response.json.return_value = {"total_cost": 1}
                return response
            raise requests.Timeout()

        get.side_effect = request
        show = Mock(side_effect=lambda *args, **kwargs: displayed.set())
        with (patch.dict(track.__globals__, is_display_scheduled=lambda *args: True,
                         is_chime_scheduled=lambda *args: True, show_message=show),
              patch("connections.receiver_site", return_value=((40, -70), None)),
              patch("renderer.init_font"), patch("renderer.display_signature"),
              patch("routes.init"), patch("routes.lookup_route", return_value=("ORD", "EWR")),
              patch("board.BoardClient", return_value=board), ExitStack() as cleanup):
            track(state, settings, feeder, cleanup)
        settings.record_usage.assert_called_once_with("key", 1)
        self.assertEqual(get.call_count, 2)
        message = show.call_args.args[1]
        self.assertEqual((message.origin, message.destination), ("ORD", "EWR"))

    def test_background_result_updates_only_the_matching_flight(self):
        track = runpy.run_path(str(Path(__file__).resolve().parents[1] / "flight-tracker.py"))["track"]
        for change_plane in (False, True):
            with self.subTest(change_plane=change_plane), ExitStack() as cleanup:
                settings = Mock()
                settings.get.return_value = dict(
                    web_server.DEFAULT_SETTINGS, feederHost="localhost", feederPort="80",
                    trackingActive=True, aeroapiEnabled=True, aeroApiKey="key", aeroApiQuota="5")
                state = web_server.TrackerState()
                board = Mock(base_url="http://matrix-driver.local")
                feeder = Mock()
                plane = dict(flight="UAL123", lat=40, lon=-70, alt_baro=3000, r="N123")
                feeder.get.return_value.json.return_value = {"now": time.time(), "aircraft": [plane]}
                result = Future()
                worker = Mock()
                worker.submit.return_value = result
                show = Mock()
                ticks = []

                def refresh(seconds):
                    ticks.append(seconds)
                    if len(ticks) == 2:
                        if change_plane:
                            plane["flight"] = "UAL456"
                        result.set_result(("DEN", "LAX"))
                    elif len(ticks) == 3:
                        state.request_shutdown()

                state.wait = refresh
                cleanup.enter_context(patch.dict(
                    track.__globals__, is_display_scheduled=lambda *args: True,
                    ThreadPoolExecutor=Mock(return_value=worker), show_message=show))
                cleanup.enter_context(patch("connections.receiver_site", return_value=((40, -70), None)))
                cleanup.enter_context(patch("routes.init"))
                cleanup.enter_context(patch("routes.lookup_route", return_value=("ORD", "EWR")))
                cleanup.enter_context(patch("board.BoardClient", return_value=board))
                track(state, settings, feeder, cleanup)
                worker.submit.assert_called_once()
                messages = [call.args[1] for call in show.call_args_list]
                self.assertEqual([(m.flightNum, m.origin, m.destination) for m in messages], [
                    ("UAL123", "ORD", "EWR"),
                    ("UAL456", "ORD", "EWR") if change_plane else ("UAL123", "DEN", "LAX"),
                ])
