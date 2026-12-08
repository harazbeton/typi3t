import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from voicecore.protocol import ProtocolError, validate_schema  # noqa: E402


class SchemaTests(unittest.TestCase):
    def test_accepts_valid_final(self):
        message = {
            "v": 1,
            "type": "final",
            "session_id": "s-1",
            "segment": 0,
            "text": "سلام",
        }
        self.assertEqual(validate_schema(message), message)

    def test_rejects_missing_field(self):
        with self.assertRaises(ProtocolError):
            validate_schema(
                {
                    "v": 1,
                    "type": "partial",
                    "session_id": "s-1",
                    "segment": 0,
                    "revision": 0,
                }
            )

    def test_rejects_bad_enum(self):
        with self.assertRaises(ProtocolError):
            validate_schema(
                {
                    "v": 1,
                    "type": "session.start",
                    "session_id": "s-1",
                    "mode": "unknown",
                }
            )

    def test_rejects_extra_wrong_type(self):
        with self.assertRaises(ProtocolError):
            validate_schema(
                {
                    "v": 1,
                    "type": "inject.report",
                    "session_id": "s-1",
                    "ok": "yes",
                    "method": "sendinput",
                    "chars": 1,
                }
            )


if __name__ == "__main__":
    unittest.main()
