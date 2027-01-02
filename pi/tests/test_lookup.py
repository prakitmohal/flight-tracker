import json
import time
from contextlib import ExitStack
import unittest
from unittest.mock import Mock, patch

import web_server
from tests.test_rendering import tracker


class FlightLookupTests(unittest.TestCase):
    def setUp(self):
        self.state = web_server.TrackerState()
        self.board = Mock()
        self.feed = Mock()
        self.settings = Mock()
        self.settings.get.return_value = dict(ignoreSchedule=True, trackingActive=False)
        self.feed.get.return_value.json.return_value = {"aircraft": [
            dict(flight="UAL123  ", lat=40, lon=-70, alt_baro=5000, gs=200, track=45)
        ]}

    def test_post_validates_normalizes_and_keeps_latest_request(self):
        handler = web_server.make_handler(None, self.state, self.settings)
        request = handler.__new__(handler)
        request.path = "/tracker/flight"
        request.headers = {}
        request.send_json = Mock()
        with patch("connections.ready", return_value=True):
            for value, status in [("", 400), ("a/b", 400), (" ual123 ", 202), ("abc", 202)]:
                request.read_body = Mock(return_value=json.dumps({"callsign": value}).encode())
                request.do_POST()
                self.assertEqual(request.send_json.call_args.args[0], status)
        self.assertEqual(self.state.take_lookup(), "ABC")

    def test_single_snapshot_and_restore(self):
        run = tracker["run_single_flight"]
        for active in (False, True):
            self.settings.get.return_value["trackingActive"] = active
            self.board.reset_mock()
            self.feed.reset_mock()
            clock = Mock()
            clock.monotonic.return_value = 0

            def wait(seconds):
                clock.monotonic.return_value += seconds

            self.state.wait = wait
            with (patch.dict(run.__globals__, time=clock),
                  patch("routes.lookup_route", return_value=("ORD", "EWR")) as local,
                  patch("aeroapi.lookup_route_if_allowed") as remote):
                shown, _, handoff = run("UAL123", self.board, self.feed, "feed", (40, -70),
                               self.state, self.settings)
            self.assertTrue(shown)
            self.assertEqual(clock.monotonic(), 30)
            self.feed.get.assert_called_once()
            self.board.send_flight.assert_called_once()
            local.assert_called_once()
            remote.assert_not_called()
            self.board.set_display_power.assert_called_with(active)
            self.assertEqual(handoff, active)
            self.assertEqual(self.state.snapshot()["preview"] is not None, active)
            self.assertEqual(self.board.blank_screen.call_count, 0 if active else 1)

    def test_replace_snapshot_then_miss_keeps_new_deadline(self):
        run = tracker["run_single_flight"]
        clock = Mock()
        clock.monotonic.return_value = 0
        aircraft = self.feed.get.return_value.json.return_value["aircraft"]
        aircraft.append(dict(aircraft[0], flight="AAL456"))
        requests = {5: "AAL456", 12: "MISS"}

        def wait(seconds):
            clock.monotonic.return_value += seconds
            if clock.monotonic() in requests:
                self.state.request_lookup(requests[clock.monotonic()])

        self.state.wait = wait
        with (patch.dict(run.__globals__, time=clock),
              patch("routes.lookup_route", return_value=("", ""))):
            shown, status, _ = run("UAL123", self.board, self.feed, "feed", (40, -70),
                                self.state, self.settings)
        self.assertTrue(shown)
        self.assertIn("AAL456", status)
        self.assertEqual(clock.monotonic(), 35)
        self.assertEqual(self.feed.get.call_count, 3)
        self.assertEqual(self.board.send_flight.call_count, 2)
        self.board.blank_screen.assert_called_once()  # Only at final power-off.

    def test_live_handoff_clears_only_when_no_next_flight(self):
        track = tracker["track"]
        self.settings.get.return_value = dict(
            web_server.DEFAULT_SETTINGS, feederHost="localhost", feederPort="80",
            trackingActive=True, ignoreSchedule=True, showAllFlights=True, aeroapiEnabled=False)
        self.board.base_url = "http://matrix-driver.local"
        for next_id in ("AAL456", None):
            state = web_server.TrackerState()
            state.request_lookup("UAL123")
            self.board.reset_mock()
            plane = dict(flight="UAL123", lat=40, lon=-70, alt_baro=5000, gs=200, track=45)
            live = [dict(plane, flight=next_id)] if next_id else []
            self.feed.get.return_value.json.side_effect = [
                {"aircraft": [plane]}, {"now": time.time(), "aircraft": live}]
            state.wait = lambda seconds: state.request_shutdown()
            clock = Mock()
            clock.monotonic.side_effect = [0, 0, 31] + [31] * 50
            clock.time.return_value = time.time()
            with (patch.dict(track.__globals__, time=clock),
                  patch("connections.receiver_site", return_value=((40, -70), 0)),
                  patch("routes.init"), patch("routes.lookup_route", return_value=("ORD", "EWR")),
                  patch("board.BoardClient", return_value=self.board), ExitStack() as cleanup):
                track(state, self.settings, self.feed, cleanup)
                self.assertEqual(self.board.blank_screen.call_count, 0 if next_id else 1)
                self.assertEqual(self.board.send_flight.call_count, 2 if next_id else 1)
                self.assertTrue(self.board.send_flight.call_args.args[0]["newFlight"])

    def test_miss_leaves_board_untouched(self):
        shown, message, _ = tracker["run_single_flight"](
            "UAL999", self.board, self.feed, "feed", (40, -70), self.state, self.settings)
        self.assertFalse(shown)
        self.assertIn("UAL999", message)
        self.assertFalse(self.board.method_calls)
