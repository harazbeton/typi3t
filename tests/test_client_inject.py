import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client import inject  # noqa: E402
from typi3t_client.inject import InjectionError, inject_text, keyboard_events  # noqa: E402

WINDOWS = os.name == "nt"


class KeyboardEventTests(unittest.TestCase):
    def test_ascii_pair(self):
        events = keyboard_events("ab")
        self.assertEqual(len(events), 4)
        self.assertEqual(events[0], (0, ord("a"), inject.KEYEVENTF_UNICODE))
        self.assertEqual(events[1], (0, ord("a"), inject.KEYEVENTF_UNICODE | inject.KEYEVENTF_KEYUP))
        self.assertEqual(events[2], (0, ord("b"), inject.KEYEVENTF_UNICODE))

    def test_persian_uses_utf16_units(self):
        events = keyboard_events("س")
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0][1], ord("س"))

    def test_astral_character_uses_surrogate_pair(self):
        events = keyboard_events("\U0001F600")  # 😀
        self.assertEqual(len(events), 4)
        units = [event[1] for event in events[0::2]]
        self.assertEqual(units, [0xD83D, 0xDE00])

    def test_newline_and_tab(self):
        events = keyboard_events("a\nb\tc")
        self.assertEqual(len(events), 4 + 2 + 4)
        self.assertEqual(events[2], (inject.VK_RETURN, 0, 0))
        self.assertEqual(events[6], (inject.VK_TAB, 0, 0))

    def test_crlf_is_normalized(self):
        self.assertEqual(keyboard_events("a\r\nb"), keyboard_events("a\nb"))


@unittest.skipUnless(WINDOWS, "injection is Windows only")
class InjectTextTests(unittest.TestCase):
    def test_empty_text_is_noop(self):
        with mock.patch.object(inject, "is_foreground_sensitive") as sensitive:
            self.assertEqual(inject_text(""), 0)
        sensitive.assert_not_called()

    def test_refuses_sensitive_target(self):
        with mock.patch.object(inject, "is_foreground_sensitive", return_value=True):
            with self.assertRaises(InjectionError) as ctx:
                inject_text("secret")
        self.assertEqual(ctx.exception.code, "TARGET_SENSITIVE")

    def test_sendinput_path(self):
        with mock.patch.object(inject, "is_foreground_sensitive", return_value=False):
            with mock.patch.object(
                inject, "send_text_sendinput", return_value=5
            ) as sender:
                count = inject_text("سلام", method="sendinput")
        self.assertEqual(count, 5)
        sender.assert_called_once_with("سلام")

    def test_clipboard_path(self):
        with mock.patch.object(inject, "is_foreground_sensitive", return_value=False):
            with mock.patch.object(inject, "clipboard_text_preserved", return_value=True):
                with mock.patch.object(inject, "paste_text") as paste:
                    count = inject_text("سلام دنیا", method="clipboard")
        self.assertEqual(count, 9)
        paste.assert_called_once_with("سلام دنیا")

    def test_clipboard_falls_back_when_nontext_data_is_present(self):
        with mock.patch.object(inject, "is_foreground_sensitive", return_value=False):
            with mock.patch.object(inject, "clipboard_text_preserved", return_value=False):
                with mock.patch.object(
                    inject, "send_text_sendinput", return_value=9
                ) as sender:
                    with mock.patch.object(inject, "paste_text") as paste:
                        count = inject_text("سلام دنیا", method="clipboard")
        self.assertEqual(count, 9)
        paste.assert_not_called()
        sender.assert_called_once_with("سلام دنیا")

    def test_unknown_method(self):
        with mock.patch.object(inject, "is_foreground_sensitive", return_value=False):
            with self.assertRaises(InjectionError):
                inject_text("hello", method="telepathy")


if __name__ == "__main__":
    unittest.main()
