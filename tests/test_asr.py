import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from voicecore.asr import ShenavaTranscriber  # noqa: E402
from voicecore.asr.base import AsrUnavailable  # noqa: E402


class ShenavaTests(unittest.TestCase):
    def test_missing_model_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(AsrUnavailable) as ctx:
                ShenavaTranscriber(tmp)
        self.assertIn("missing", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
