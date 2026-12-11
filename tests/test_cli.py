import contextlib
import io
import json
import sys
import tempfile
import unittest
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from voicecore.audio import write_wav  # noqa: E402
from voicecore.cli import main  # noqa: E402


class CliTests(unittest.TestCase):
    def test_transcribe_fake_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.wav"
            write_wav(path, (array("h", [0]) * 16000).tobytes())

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(
                    [
                        "transcribe",
                        str(path),
                        "--backend",
                        "fake",
                        "--text",
                        "سلام علي",
                        "--json",
                    ]
                )

        self.assertEqual(code, 0)
        event = json.loads(output.getvalue())
        self.assertEqual(event["type"], "final")
        self.assertEqual(event["text"], "سلام علی")
        self.assertEqual(event["duration_ms"], 1000)

    def test_transcribe_plain_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.wav"
            write_wav(path, b"\x00\x00" * 160)

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(
                    ["transcribe", str(path), "--backend", "fake", "--text", "تست"]
                )

        self.assertEqual(code, 0)
        self.assertEqual(output.getvalue().strip(), "تست")

    def test_tinyasr_requires_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.wav"
            write_wav(path, b"\x00\x00" * 160)
            with self.assertRaises(SystemExit) as ctx:
                main(["transcribe", str(path), "--backend", "tinyasr"])
        self.assertIn("tinyasr-dir", str(ctx.exception.code))

    def test_tinyasr_missing_files_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.wav"
            empty = Path(tmp) / "models"
            empty.mkdir()
            write_wav(path, b"\x00\x00" * 160)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = main(
                    [
                        "transcribe",
                        str(path),
                        "--backend",
                        "tinyasr",
                        "--tinyasr-dir",
                        str(empty),
                    ]
                )
        self.assertEqual(code, 2)
        self.assertIn("tinyasr files are missing", err.getvalue())


if __name__ == "__main__":
    unittest.main()
