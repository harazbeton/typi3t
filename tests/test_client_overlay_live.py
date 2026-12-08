import os
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

LIVE = os.environ.get("TYPI3T_LIVE_UI") == "1"


@unittest.skipUnless(os.name == "nt", "the overlay is Windows-only in CI")
@unittest.skipUnless(LIVE, "set TYPI3T_LIVE_UI=1 to open the real overlay")
class OverlayLiveTests(unittest.TestCase):
    def test_overlay_applies_states(self):
        import tkinter as tk

        from typi3t_client.overlay import Overlay

        root = tk.Tk()
        overlay = Overlay(root=root, autohide_ms=60000, level_source=lambda: 0.4)

        def pump(seconds: float = 0.6) -> None:
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                try:
                    root.update()
                except tk.TclError:
                    return
                time.sleep(0.02)

        try:
            overlay.show("recording")
            pump()
            self.assertEqual(overlay.state, "recording")

            overlay.show("processing")
            pump(0.2)
            self.assertEqual(overlay.state, "processing")

            overlay.show("done", "سلام دنیا")
            pump(0.2)
            self.assertEqual(overlay.state, "done")
            self.assertEqual(overlay.detail, "سلام دنیا")
        finally:
            overlay.close()
            pump(0.2)


if __name__ == "__main__":
    unittest.main()
