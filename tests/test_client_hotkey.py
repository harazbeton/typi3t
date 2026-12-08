import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.hotkey import (  # noqa: E402
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    MOD_WIN,
    HotkeyError,
    parse_hotkey,
)


class HotkeyParseTests(unittest.TestCase):
    def test_ctrl_alt_space(self):
        modifiers, key = parse_hotkey("ctrl+alt+space")
        self.assertEqual(modifiers, MOD_CONTROL | MOD_ALT)
        self.assertEqual(key, 0x20)

    def test_case_and_whitespace(self):
        modifiers, key = parse_hotkey("  Ctrl + Shift + F9 ")
        self.assertEqual(modifiers, MOD_CONTROL | MOD_SHIFT)
        self.assertEqual(key, 0x78)

    def test_win_letter(self):
        modifiers, key = parse_hotkey("win+d")
        self.assertEqual(modifiers, MOD_WIN)
        self.assertEqual(key, ord("D"))

    def test_digit(self):
        modifiers, key = parse_hotkey("ctrl+7")
        self.assertEqual(key, ord("7"))

    def test_named_keys(self):
        self.assertEqual(parse_hotkey("alt+enter")[1], 0x0D)
        self.assertEqual(parse_hotkey("ctrl+esc")[1], 0x1B)
        self.assertEqual(parse_hotkey("alt+pageup")[1], 0x21)

    def test_rejects_missing_modifier(self):
        with self.assertRaises(HotkeyError):
            parse_hotkey("space")

    def test_rejects_missing_key(self):
        with self.assertRaises(HotkeyError):
            parse_hotkey("ctrl+alt")

    def test_rejects_multiple_keys(self):
        with self.assertRaises(HotkeyError):
            parse_hotkey("ctrl+a+b")

    def test_rejects_unknown_key(self):
        with self.assertRaises(HotkeyError):
            parse_hotkey("ctrl+nope")

    def test_rejects_empty(self):
        with self.assertRaises(HotkeyError):
            parse_hotkey("   ")


if __name__ == "__main__":
    unittest.main()
