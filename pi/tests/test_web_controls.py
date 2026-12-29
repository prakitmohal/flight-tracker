import unittest

from web_server import LogSink, SETTING_VALIDATORS


class WebControlsTests(unittest.TestCase):
    def test_clear_schedule(self):
        for field in ("dispStart", "dispEnd", "chimeQuietStart", "chimeQuietEnd"):
            self.assertEqual(SETTING_VALIDATORS[field + "_1"](""), "")

    def test_log_cursor(self):
        log = LogSink(max_chars=5)
        log.write("abc")
        first = log.snapshot()
        log.write("def")
        cursor = first["offset"], first["stream"]
        self.assertEqual(log.snapshot(*cursor)["text"], "def")
        self.assertEqual(log.snapshot()["text"], "bcdef")
        log.write("123456789")
        self.assertTrue(log.snapshot(*cursor)["reset"])
        self.assertEqual(log.snapshot(*cursor)["text"], "56789")
        self.assertEqual(log.snapshot(15, first["stream"])["text"], "")
        self.assertTrue(log.snapshot(15, "previous-run")["reset"])
