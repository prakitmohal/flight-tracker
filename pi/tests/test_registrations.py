import time
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, patch

import aeroapi
import airlines
import renderer
import routes
from io import StringIO
import web_server
from tests.test_rendering import tracker


ENTRY = dict(hex="c01442", flight="CFHRL   ", r="C-FHRL", t="CL60",
             desc="BOMBARDIER CL-600 Challenger", ownOp="Hamilton Jetport Limited (Jetport)",
             alt_baro=38000, gs=422.0, track=180.54, lat=40, lon=-70)


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        from identifiers import _registration_formats

        data = "DecodeNoHyphenRegex\nC(?<code>[A-Z]{4})\nG(?<code>[A-Z]{4})\n"
        _registration_formats.cache_clear()
        self.addCleanup(_registration_formats.cache_clear)
        with patch("identifiers.Path.open", return_value=StringIO(data)):
            _registration_formats()

    @patch("routes.has_callsign", return_value=False)
    def test_conflicting_tail_suppresses_branding_only(self, known):
        message = tracker["Message"]("CGGMH", 3000, "Cirrus Design Corp", "SR22",
                                     "", "", 90, "N1004A", 2, 120, None, "SR22", "A00799")
        with patch.dict(airlines.AIRLINES, CGG=("Walmart Aviation", "")):
            fields = renderer.display_signature(message)[0]
            self.assertEqual(fields["flight"], "CGGMH")
            self.assertEqual(fields["airline"], "")
            with patch("aircraft_icons.fallback") as fallback:
                self.assertIs(renderer.load_logo(message), fallback.return_value)
                fallback.assert_called_once_with("SR22", "A00799")
        for ident in ("C-FABC", " cigmh ", "G-ABCD"):
            self.assertEqual(airlines.display_airline(ident, "Owner", "N1004A"), "")
            self.assertEqual(airlines.logo_code(ident, "N1004A"), "")

    def test_similar_airline_callsigns_keep_branding(self):
        with patch.dict(airlines.AIRLINES, CGG=("Walmart Aviation", "")):
            with patch.dict(routes._routes, CGG={"CGGAB": ["AAA-BBB"]}):
                self.assertEqual(airlines.display_airline("CGGAB", "Owner", "N1004A"),
                                 "Walmart Aviation")
                self.assertEqual(airlines.logo_code("CGGAB", "N1004A"), "CGG")
            for ident in ("CGG12", "CGG1A", "CGGA1", "CGG1234"):
                self.assertEqual(airlines.display_airline(ident, "Owner", "N1004A"),
                                 "Walmart Aviation")
                self.assertEqual(airlines.logo_code(ident, "N1004A"), "CGG")
            with patch.dict(airlines.FLIGHT_OVERRIDES, CGGMH="Custom"):
                self.assertEqual(airlines.display_flight("CGGMH", "N1004A"), "Custom")
                self.assertEqual(airlines.logo_code("CGGMH", "N1004A"), "CGG")

    def test_unpadded_flight_display(self):
        with patch.dict(airlines.AIRLINES, KAL=("Korean Air", "KE"), XYZ=("Example", "")):
            self.assertEqual(airlines.display_flight("KAL094"), "KE94")
            self.assertEqual(airlines.display_flight("KAL009A"), "KE9A")
            self.assertEqual(airlines.display_flight("XYZ000"), "XYZ0")
            self.assertEqual(airlines.display_flight("KAL101"), "KE101")
            self.assertEqual(airlines.display_flight("ABC001", "ABC001"), "ABC001")
            self.assertEqual(airlines.display_flight("N12001"), "N12001")
            with patch.dict(airlines.FLIGHT_OVERRIDES, KAL094="KE007"):
                self.assertEqual(airlines.display_flight("KAL094"), "KE007")

    def test_local_route_prefers_exact_before_unpadded(self):
        table = {"KAL94": ["KIAD-RKSI"]}
        airports = {"KIAD": ("IAD", 39, -77), "RKSI": ("ICN", 37, 126)}
        with patch.multiple(routes, _last_pull=time.time(), _airports=airports,
                            _routes={"KAL": table}):
            self.assertEqual(routes.lookup_route("KAL094", 39, -77), ("IAD", "ICN"))
            table["KAL094"] = ["RKSI-KIAD"]
            self.assertEqual(routes.lookup_route("KAL094", 39, -77), ("ICN", "IAD"))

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
