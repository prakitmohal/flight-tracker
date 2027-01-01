import runpy
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import renderer

tracker = runpy.run_path(str(Path(__file__).resolve().parents[1] / "flight-tracker.py"))


class RenderingTests(unittest.TestCase):
    def test_altitude_arrows_match_map_cutoffs(self):
        for rate in (-245, -64, 0, 64, 245, None):
            self.assertEqual(renderer.fmt_alt(40000, rate), "40000ft")
        self.assertEqual(renderer.fmt_alt(40000, 246), "40000ft" + renderer.UP_ARROW)
        self.assertEqual(renderer.fmt_alt(40000, -246), "40000ft" + renderer.DOWN_ARROW)

    def test_elevation_log(self):
        label = tracker["elevation_label"]
        self.assertEqual(label(10000, 1, 1196), "45.00 deg")
        self.assertEqual(label(1000, 0, 0), "90.00 deg")
        self.assertEqual(label("ground", 1, 0), "n/a")
        self.assertEqual(label(1000, 1, None), "n/a")

    def test_preview_tracks_long_and_short_names(self):
        short = tracker["Message"]("ZZZ1", 3000, "Test", "B738", "ORD", "EWR",
                                   90, None, 1.2, 250)
        long = short._replace(aircraft="A long aircraft description")
        board, preview = Mock(), Mock()
        with patch("airlines.display_airline", return_value="Test"):
            for message in (short, long, short):
                tracker["show_message"](board, message, preview=preview)
                frame, marquee = preview.set_preview.call_args.args
                self.assertEqual(frame.tobytes(), renderer.render(message).tobytes())
                self.assertEqual(marquee is not None, message == long)
                self.assertEqual(marquee, renderer.build_marquee_payload(message))
        self.assertEqual(board.send_flight.call_count, 3)

    def test_one_off_flight_skips_browser_rendering(self):
        message = tracker["Message"]("ZZZ1", 3000, "Test", "B738", "ORD", "EWR",
                                     90, None, 1.2, 250)
        with patch("renderer.render") as render:
            tracker["show_message"](Mock(), message)
        render.assert_not_called()

    def test_board_and_preview_use_renderer_positions(self):
        message = tracker["Message"]("ZZZ1", 3000, "Test", "A long aircraft description",
                                     "ORD", "EWR", 90, None, 1.2, 250)
        board, preview = Mock(), Mock()
        old_frame = renderer.render(message)
        old_mask = renderer.build_marquee_payload(message)[0]
        x, y = renderer.BOARD_LAYOUT["aircraft"]
        delta = 1 if y < 58 else -1
        positions = dict(renderer.BOARD_LAYOUT, aircraft=[x, y + delta])
        with patch.object(renderer, "BOARD_LAYOUT", positions):
            tracker["show_message"](board, message, preview=preview)
            frame, marquee = preview.set_preview.call_args.args
            self.assertEqual(board.send_flight.call_args.args[0]["layout"], positions)
            self.assertNotEqual(frame.tobytes(), old_frame.tobytes())
            self.assertEqual(frame.tobytes(), renderer.render(message).tobytes())
            self.assertEqual(marquee[0]["ct"], old_mask["ct"] + delta)
