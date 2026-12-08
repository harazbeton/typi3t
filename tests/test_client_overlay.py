import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.overlay import (  # noqa: E402
    format_elapsed,
    state_color,
    state_label,
    truncate,
)


class OverlayHelperTests(unittest.TestCase):
    def test_format_elapsed(self):
        self.assertEqual(format_elapsed(0), "0:00")
        self.assertEqual(format_elapsed(9.9), "0:09")
        self.assertEqual(format_elapsed(61), "1:01")
        self.assertEqual(format_elapsed(-5), "0:00")

    def test_state_labels_are_persian(self):
        self.assertEqual(state_label("recording"), "در حال ضبط")
        self.assertEqual(state_label("processing"), "در حال تبدیل به متن")
        self.assertEqual(state_label("done"), "متن تایپ شد")

    def test_unknown_state_falls_back_to_idle(self):
        self.assertEqual(state_label("nope"), state_label("idle"))
        self.assertEqual(state_color("nope"), state_color("idle"))

    def test_truncate_collapses_whitespace(self):
        self.assertEqual(truncate("  سلام   دنیا "), "سلام دنیا")
        self.assertEqual(truncate("abcdef", limit=5), "abcd…")

    def test_colors_are_distinct(self):
        colors = {state_color(state) for state in ("idle", "recording", "processing", "done", "error")}
        self.assertEqual(len(colors), 5)


if __name__ == "__main__":
    unittest.main()
