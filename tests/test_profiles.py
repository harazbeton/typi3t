import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.config import ClientConfig  # noqa: E402
from typi3t_client.profiles import tunings_for  # noqa: E402


class NormalProfileTests(unittest.TestCase):
    def test_uses_config_values(self):
        config = ClientConfig(
            stream_threshold=0.03,
            stream_silence_seconds=0.9,
            stream_min_seconds=1.0,
            preview_window_seconds=3.0,
        )
        tunings = tunings_for(config)
        self.assertEqual(tunings.threshold, 0.03)
        self.assertEqual(tunings.silence_seconds, 0.9)
        self.assertEqual(tunings.min_seconds, 1.0)
        self.assertEqual(tunings.preview_window_seconds, 3.0)
        self.assertEqual(tunings.agc_target_rms, 0.09)
        self.assertEqual(tunings.agc_max_gain, 6.0)


class ClassroomProfileTests(unittest.TestCase):
    def test_sensitises_and_waits_longer(self):
        tunings = tunings_for(ClientConfig(profile="classroom"))
        self.assertAlmostEqual(tunings.threshold, 0.012)
        self.assertAlmostEqual(tunings.silence_seconds, 1.8)
        self.assertAlmostEqual(tunings.min_seconds, 2.0)
        self.assertAlmostEqual(tunings.preview_window_seconds, 6.0)
        self.assertGreater(tunings.agc_max_gain, 6.0)

    def test_never_weakens_explicit_values(self):
        config = ClientConfig(
            profile="classroom",
            stream_threshold=0.005,
            stream_silence_seconds=3.0,
            stream_min_seconds=4.0,
            preview_window_seconds=8.0,
        )
        tunings = tunings_for(config)
        self.assertAlmostEqual(tunings.threshold, 0.005)
        self.assertAlmostEqual(tunings.silence_seconds, 3.0)
        self.assertAlmostEqual(tunings.min_seconds, 4.0)
        self.assertAlmostEqual(tunings.preview_window_seconds, 8.0)


if __name__ == "__main__":
    unittest.main()
