import unittest
from datetime import datetime
from unittest.mock import Mock, patch

from PIL import Image
from board import BoardClient
from tests.test_rendering import tracker


class FlightProtocolTests(unittest.TestCase):
    def setUp(self):
        self.board = BoardClient("http://matrix-driver.local")
        self.post = self.board.session.post = Mock(return_value=Mock(status_code=200))
        self.flight = tracker["Message"]("UAL1234", 24000, "United Airlines", "B789",
                                         "ORD", "ZRH", 240, None, 4.8, 420)
        self.logo = Image.new("RGB", (34, 34), "red")

    def test_flap_quiet_hours_follow_pi_time_for_live_and_one_off_flights(self):
        settings = {"chimeQuietStart_1": "10:00", "chimeQuietEnd_1": "12:00"}
        self.board.session.get = Mock()
        for hour, expected in [(9, True), (10, False), (11, False), (12, True)]:
            allowed = tracker["is_chime_scheduled"](datetime(2026, 12, 28, hour), settings)
            for method in ("show_message", "display_flight_once"):
                with self.subTest(hour=hour, method=method):
                    tracker[method](self.board, self.flight, chime_allowed=allowed)
                    self.assertIs(self.post.call_args.kwargs["json"]["chimeAllowed"], expected)

    def test_text_and_cached_logo(self):
        with patch("renderer.load_logo", return_value=self.logo):
            tracker["show_message"](self.board, self.flight)
            first = self.post.call_args.kwargs["json"]
            self.assertEqual(first["logoData"], "f800" * (34 * 34))
            self.assertTrue(first["newFlight"])
            self.assertEqual(first["flight"], "UA1234")
            self.assertEqual(first["heading"], "SW↙")
            self.assertEqual(first["destination"], "ZRH")
            updated = self.flight._replace(speed=410, altitude=23000, baro_rate=-600)
            tracker["show_message"](self.board, updated, new_flight=False)
            payload = self.post.call_args.kwargs["json"]
            self.assertEqual(payload["altitude"], "23000ft↓")
            self.assertEqual(payload["speed"], "410kt")
            self.assertFalse(payload["newFlight"])
            self.assertNotIn("logoData", payload)
            self.assertEqual(self.post.call_count, 2)
            for call in self.post.call_args_list:
                self.assertTrue(call.args[0].endswith("/flight"))

    def test_logo_recovery_after_restart(self):
        self.post.side_effect = [Mock(status_code=status) for status in (200,409,200)]
        self.board.send_flight({}, self.logo)
        self.board.send_flight({}, self.logo)
        self.assertNotIn("logoData", self.post.call_args_list[1].kwargs["json"])
        self.assertIn("logoData", self.post.call_args_list[2].kwargs["json"])

    def test_clear_invalidates_logo_without_uploading_pixels(self):
        self.board.send_flight({}, self.logo)
        self.board.session.get = Mock()
        self.assertTrue(self.board.blank_screen())
        self.board.session.get.assert_called_once_with(
            "http://matrix-driver.local/do", params={"c": "clear"}, timeout=5)
        self.assertEqual(self.post.call_count, 1)
        self.board.send_flight({}, self.logo)
        self.assertIn("logoData", self.post.call_args.kwargs["json"])

    def test_registration_and_missing_logo(self):
        flight = self.flight._replace(flightNum="N123AB", registration="N123AB",
                                      origin=None, destination=None)
        with patch("renderer.load_logo", return_value=None):
            tracker["show_message"](self.board, flight)
        payload = self.post.call_args.kwargs["json"]
        self.assertEqual(payload["flight"], "N123AB")
        self.assertEqual(payload["logo"], "")
        self.assertEqual(payload["origin"], "")
        self.assertNotIn("logoData", payload)
