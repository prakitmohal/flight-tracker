import runpy
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import aeroapi
import web_server


class AeroApiTests(unittest.TestCase):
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
    def test_alert_before_lookup_and_local_fallback_on_timeout(self, get):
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

        def request(url, **kwargs):
            board.set_alert_border.assert_called_once_with(True, True, False)
            self.assertEqual(kwargs["timeout"], 3)
            if url.endswith("/account/usage"):
                response = Mock()
                response.json.return_value = {"total_cost": 1}
                return response
            raise requests.Timeout()

        get.side_effect = request
        show = Mock()
        with (patch.dict(track.__globals__, is_display_scheduled=lambda *args: True,
                         is_chime_scheduled=lambda *args: True, show_message=show),
              patch("connections.location", return_value=(40, -70)),
              patch("renderer.init_font"), patch("renderer.display_signature"),
              patch("routes.init"), patch("routes.lookup_route", return_value=("ORD", "EWR")),
              patch("board.BoardClient", return_value=board), ExitStack() as cleanup):
            track(state, settings, feeder, cleanup)
        settings.record_usage.assert_called_once_with("key", 1)
        self.assertEqual(get.call_count, 2)
        message = show.call_args.args[1]
        self.assertEqual((message.origin, message.destination), ("ORD", "EWR"))
