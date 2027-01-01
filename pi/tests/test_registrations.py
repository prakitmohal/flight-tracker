import time
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, patch

import aeroapi
import airlines
import web_server
from tests.test_rendering import tracker


ENTRY = dict(hex="c01442", flight="CFHRL   ", r="C-FHRL", t="CL60",
             desc="BOMBARDIER CL-600 Challenger", ownOp="Hamilton Jetport Limited (Jetport)",
             alt_baro=38000, gs=422.0, track=180.54, lat=40, lon=-70)


class RegistrationTests(unittest.TestCase):
    def test_feeder_to_board(self):
        track = tracker["track"]
        settings = Mock()
        settings.get.return_value = dict(
            web_server.DEFAULT_SETTINGS, feederHost="localhost", feederPort="80",
            trackingActive=True, aeroapiEnabled=True, aeroApiKey="key", aeroApiQuota="5",
            highAltitudeFt=45000)
        state = web_server.TrackerState()
        state.wait = lambda seconds: state.request_shutdown()
        board = Mock(base_url="http://matrix-driver.local")
        feed = Mock()
        feed.get.return_value.json.return_value = {"now": time.time(), "aircraft": [ENTRY]}
        with (patch.dict(track.__globals__, is_display_scheduled=lambda *args: True),
              patch("connections.receiver_site", return_value=((40, -70), None)),
              patch("routes.init"), patch("routes.lookup_route") as local,
              patch("aeroapi.lookup_route_if_allowed") as remote,
              patch("board.BoardClient", return_value=board), ExitStack() as cleanup):
            track(state, settings, feed, cleanup)
        local.assert_not_called()
        remote.assert_not_called()
        fields = board.send_flight.call_args.args[0]
        self.assertEqual(fields["flight"], "C-FHRL")
        self.assertEqual(fields["airline"], ENTRY["ownOp"].upper())
        self.assertEqual(fields["aircraft"], "CL-600 CHALLENGER")
        self.assertEqual((fields["origin"], fields["destination"]), ("", ""))
        self.assertEqual(airlines.logo_code("CFHRL", "C-FHRL"), "")

    def test_registration_comparison_and_one_off_selection(self):
        for ident in ("CFHRL", "C-FHRL", " c fhrl ", ""):
            self.assertFalse(aeroapi.is_flight_number(ident, ENTRY["r"]))
            for query in ("CFHRL", "C-FHRL"):
                plane, = tracker["parse_planes"](
                    {"aircraft": [dict(ENTRY, flight=ident)]}, (40, -70), query)
                self.assertEqual(plane.flightNum, ENTRY["r"])
        self.assertTrue(aeroapi.is_flight_number("UAL123", "C-FHRL"))
        self.assertEqual(airlines.display_flight("UAL123", "C-FHRL"), "UA123")
        self.assertEqual(airlines.logo_code("UAL123", "C-FHRL"), "UAL")

    def test_custom_registration_overrides(self):
        record = dict(name="Custom operator", logo="custom")
        with patch.dict(airlines.REGISTRATIONS, CFHRL=record):
            self.assertEqual(airlines.display_airline("CFHRL", "Owner", "C-FHRL"),
                             "Custom operator")
            self.assertEqual(airlines.logo_code("CFHRL", "C-FHRL"), "custom")
