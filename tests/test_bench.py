import sys
import tempfile
import unittest
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from voicecore.asr import FakeTranscriber  # noqa: E402
from voicecore.audio import load_wav, write_wav  # noqa: E402
from voicecore.bench import run_benchmark  # noqa: E402


class BenchTests(unittest.TestCase):
    def test_fake_benchmark(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bench.wav"
            write_wav(path, (array("h", [0]) * 8000).tobytes())
            clip = load_wav(path)

        result = run_benchmark(
            clip,
            FakeTranscriber("سلام"),
            iterations=3,
            warmup=1,
        )

        self.assertEqual(result.backend, "fake")
        self.assertEqual(result.audio_ms, 500)
        self.assertEqual(result.iterations, 3)
        self.assertEqual(result.text, "سلام")
        self.assertGreaterEqual(result.p50_ms, 0)
        self.assertGreaterEqual(result.p95_ms, result.p50_ms)
        self.assertLess(result.p95_ms, 2000)


if __name__ == "__main__":
    unittest.main()
