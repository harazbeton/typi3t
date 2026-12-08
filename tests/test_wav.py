import sys
import tempfile
import unittest
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from voicecore.audio import WavError, load_wav, write_wav  # noqa: E402


class WavTests(unittest.TestCase):
    def test_round_trip_mono(self):
        samples = array("h", [100, -100, 200, -200]) * 4000
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mono.wav"
            write_wav(path, samples.tobytes(), rate=16000, channels=1)
            clip = load_wav(path)

        self.assertEqual(clip.sample_rate, 16000)
        self.assertEqual(clip.channels, 1)
        self.assertEqual(len(clip.pcm), len(samples.tobytes()))
        self.assertEqual(clip.duration_ms, 1000)

    def test_stereo_is_downmixed(self):
        frames = array("h", [1000, 3000]) * 16000
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stereo.wav"
            write_wav(path, frames.tobytes(), rate=16000, channels=2)
            clip = load_wav(path)

        values = array("h")
        values.frombytes(clip.pcm)
        self.assertEqual(values[0], 2000)
        self.assertEqual(clip.duration_ms, 1000)

    def test_resample_to_16k(self):
        samples = array("h", [0]) * 8000
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "8k.wav"
            write_wav(path, samples.tobytes(), rate=8000, channels=1)
            clip = load_wav(path)

        self.assertEqual(clip.sample_rate, 16000)
        self.assertAlmostEqual(clip.duration_ms, 1000, delta=10)
        self.assertGreater(len(clip.pcm), 30000)

    def test_rejects_non_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "not-wav.txt"
            path.write_text("hello", encoding="utf-8")
            with self.assertRaises(WavError):
                load_wav(path)


if __name__ == "__main__":
    unittest.main()
