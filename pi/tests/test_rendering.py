import runpy
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import renderer

tracker = runpy.run_path(str(Path(__file__).resolve().parents[1] / "flight-tracker.py"))


class RenderingTests(unittest.TestCase):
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

    def test_layout_moves_preview_and_marquee_without_changing_flight(self):
        message = tracker["Message"]("ZZZ1", 3000, "Test", "A long aircraft description",
                                     "ORD", "EWR", 90, None, 1.2, 250)
        layout = dict(renderer.DEFAULT_LAYOUT, aircraft=[64, 45], flight=[39, 8])
        before = renderer.display_signature(message)
        after = renderer.display_signature(message, layout)
        self.assertNotEqual(before, after)
        self.assertEqual(after[0]["layout"], layout)
        self.assertNotEqual(renderer.render(message).tobytes(),
                            renderer.render(message, layout=layout).tobytes())
        old = renderer.build_marquee_payload(message)[0]
        new = renderer.build_marquee_payload(message, layout)[0]
        self.assertEqual(new["ct"], old["ct"] + 1)

    def test_layout_rejects_invalid_coordinates(self):
        for pair in ([0, 5], [0, 59], [122, 7], [-1, 7], [True, 7], [1.5, 7], [0]):
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                renderer.validate_layout(dict(renderer.DEFAULT_LAYOUT, flight=pair))
        with self.assertRaises(ValueError):
            renderer.validate_layout({})
