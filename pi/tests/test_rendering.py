import runpy
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import renderer

tracker = runpy.run_path(str(Path(__file__).resolve().parents[1] / "flight-tracker.py"))


class RenderingTests(unittest.TestCase):
    def test_name_changes_replace_scrolling_text(self):
        short = tracker["Message"]("ZZZ1", 3000, "Test", "B738", "ORD", "EWR",
                                   90, None, 1.2, 250)
        long = short._replace(aircraft="A long aircraft description")
        other = long._replace(aircraft="A different long description")
        for before, after in [(short, long), (long, other), (other, short)]:
            board = Mock()
            with patch("airlines.display_airline", return_value="Test"):
                tracker["push_incremental_update"](
                    board, after, renderer.display_signature(after),
                    renderer.display_signature(before), {})
                expected = renderer.build_marquee_payload(after)
            board.send_frame.assert_called_once()
            self.assertFalse(board.send_frame.call_args.kwargs.get("preserve_marquee"))
            if after == short:
                board.send_marquee.assert_not_called()
            else:
                board.send_marquee.assert_called_once()
                self.assertEqual(board.send_marquee.call_args.args, expected)
