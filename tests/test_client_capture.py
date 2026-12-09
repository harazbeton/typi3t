import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.capture import PcmBuffer, peak_level  # noqa: E402


def pcm16(*values: int) -> bytes:
    return b"".join(int(value).to_bytes(2, "little", signed=True) for value in values)


class PeakLevelTests(unittest.TestCase):
    def test_silence(self):
        self.assertEqual(peak_level(pcm16(0, 0, 0)), 0.0)

    def test_full_scale(self):
        self.assertAlmostEqual(peak_level(pcm16(32767)), 32767 / 32768)
        self.assertEqual(peak_level(pcm16(-32768)), 1.0)

    def test_uses_peak_not_average(self):
        self.assertAlmostEqual(peak_level(pcm16(100, -20000, 50)), 20000 / 32768)

    def test_empty_and_odd_payloads(self):
        self.assertEqual(peak_level(b""), 0.0)
        self.assertEqual(peak_level(b"\x01"), 0.0)

    def test_float_input_is_never_negative(self):
        for value in range(-32768, 32768, 4096):
            level = peak_level(pcm16(value))
            self.assertGreaterEqual(level, 0.0)
            self.assertLessEqual(level, 1.0)


class PcmBufferTests(unittest.TestCase):
    def test_pending_and_discard(self):
        buffer = PcmBuffer()
        buffer.extend(b"abcd")
        self.assertEqual(buffer.pending(), b"abcd")
        self.assertEqual(buffer.pending(), b"abcd")  # read is not destructive

        buffer.discard()
        self.assertEqual(buffer.pending(), b"")
        self.assertEqual(len(buffer), 0)

        buffer.extend(b"ef")
        self.assertEqual(buffer.pending(), b"ef")

    def test_take_returns_remaining_and_clears(self):
        buffer = PcmBuffer()
        buffer.extend(b"abcd")
        buffer.discard()
        buffer.extend(b"efgh")

        self.assertEqual(buffer.take(), b"efgh")
        self.assertEqual(buffer.pending(), b"")
        self.assertEqual(buffer.take(), b"")

    def test_clear_drops_everything(self):
        buffer = PcmBuffer()
        buffer.extend(b"abcd")
        buffer.clear()
        self.assertEqual(len(buffer), 0)

    def test_compact_reclaims_discarded_bytes(self):
        buffer = PcmBuffer(compact_bytes=4096)
        buffer.extend(b"x" * 4096)
        buffer.discard()
        self.assertEqual(len(buffer), 0)
        buffer.extend(b"y" * 10)
        self.assertEqual(buffer.pending(), b"y" * 10)


if __name__ == "__main__":
    unittest.main()
