import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from voicecore.text import normalize_persian  # noqa: E402


class NormalizeTests(unittest.TestCase):
    def test_arabic_letters(self):
        self.assertEqual(normalize_persian("سلام علي"), "سلام علی")
        self.assertEqual(normalize_persian("كتاب"), "کتاب")

    def test_digits(self):
        self.assertEqual(normalize_persian("۱۲۳ و ٤٥٦"), "123 و 456")

    def test_whitespace_and_punctuation(self):
        self.assertEqual(normalize_persian("  سلام   دنیا  "), "سلام دنیا")
        self.assertEqual(normalize_persian("سلام ، دنیا"), "سلام، دنیا")
        self.assertEqual(normalize_persian("خوبی ؟"), "خوبی؟")

    def test_empty(self):
        self.assertEqual(normalize_persian(None), "")
        self.assertEqual(normalize_persian(""), "")

    def test_keeps_zwnj(self):
        value = "می\u200cخواهم"
        self.assertEqual(normalize_persian(value), value)


if __name__ == "__main__":
    unittest.main()
