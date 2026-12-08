import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

WINDOWS = os.name == "nt"
LIVE = os.environ.get("TYPI3T_LIVE_INJECT") == "1"


@unittest.skipUnless(WINDOWS, "SendInput is Windows only")
@unittest.skipUnless(LIVE, "set TYPI3T_LIVE_INJECT=1 to send real keystrokes")
class LiveInjectionTests(unittest.TestCase):
    """Send real keystrokes into a window owned by the test."""

    def test_sendinput_into_focused_entry(self):
        import ctypes
        import tkinter as tk
        from ctypes import wintypes

        from typi3t_client.inject import send_text_sendinput

        root = tk.Tk()
        root.title("typi3t live injection test")
        entry = tk.Entry(root, width=40)
        entry.pack()
        entry.focus_force()
        root.update()

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetForegroundWindow.restype = wintypes.HWND

        try:
            window = user32.GetAncestor(wintypes.HWND(root.winfo_id()), 2)  # GA_ROOT
            if not window or window != user32.GetForegroundWindow():
                self.skipTest("test window is not in the foreground")

            expected = "typi3t سلام"
            send_text_sendinput(expected)
            root.update()
            self.assertEqual(entry.get(), expected)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
