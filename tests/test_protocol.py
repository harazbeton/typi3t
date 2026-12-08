import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from voicecore.protocol import (  # noqa: E402
    ProtocolError,
    cancelled,
    error,
    final,
    hello_ok,
    inject_report,
    partial,
    pong,
    session_started,
    validate_message,
)


class ProtocolTests(unittest.TestCase):
    def test_valid_messages(self):
        messages = [
            hello_ok(),
            session_started("s-1"),
            partial("s-1", 0, 1, "سلام"),
            final("s-1", 0, "سلام", 1200),
            cancelled("s-1"),
            error("ASR_UNAVAILABLE"),
            inject_report("s-1", True, "sendinput", 12),
            pong(),
        ]
        for message in messages:
            self.assertEqual(validate_message(message), message)

    def test_rejects_wrong_version(self):
        with self.assertRaises(ProtocolError) as ctx:
            validate_message({"v": 2, "type": "ping"})
        self.assertEqual(ctx.exception.code, "PROTOCOL_MISMATCH")

    def test_rejects_unknown_type(self):
        with self.assertRaises(ProtocolError):
            validate_message({"v": 1, "type": "nope"})

    def test_rejects_missing_field(self):
        with self.assertRaises(ProtocolError):
            validate_message({"v": 1, "type": "final", "session_id": "s-1"})

    def test_error_retryable_flags(self):
        self.assertTrue(error("ASR_UNAVAILABLE")["retryable"])
        self.assertFalse(error("CANCELLED")["retryable"])

    def test_schema_and_examples_are_valid_json(self):
        schema = json.loads(
            (ROOT / "protocol" / "v1" / "control.schema.json").read_text(encoding="utf-8")
        )
        self.assertEqual(schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        errors = json.loads(
            (ROOT / "protocol" / "v1" / "errors.json").read_text(encoding="utf-8")
        )
        self.assertIn("ASR_UNAVAILABLE", errors)

        examples = ROOT / "protocol" / "v1" / "examples" / "dictation.jsonl"
        for line in examples.read_text(encoding="utf-8").splitlines():
            if line.strip():
                validate_message(json.loads(line))


if __name__ == "__main__":
    unittest.main()
