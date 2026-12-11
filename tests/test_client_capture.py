import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.capture import (  # noqa: E402
    InputDevice,
    PcmBuffer,
    device_chain,
    downmix_to_mono,
    find_device,
    peak_level,
)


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


class DownmixTests(unittest.TestCase):
    def test_mono_is_returned_unchanged(self):
        payload = pcm16(1, -2, 3)
        self.assertEqual(downmix_to_mono(payload, 1), payload)

    def test_stereo_is_averaged(self):
        interleaved = pcm16(100, 200, -100, -200)
        self.assertEqual(downmix_to_mono(interleaved, 2), pcm16(150, -150))

    def test_identical_channels_are_preserved(self):
        payload = pcm16(1234, 1234, -1234, -1234)
        self.assertEqual(downmix_to_mono(payload, 2), pcm16(1234, -1234))

    def test_trailing_partial_frame_is_dropped(self):
        payload = pcm16(10, 20, 30) + b"\x01"
        self.assertEqual(downmix_to_mono(payload, 2), pcm16(15))

    def test_four_channels_are_averaged(self):
        payload = pcm16(10, 20, 30, 40, -10, -20, -30, -40)
        self.assertEqual(downmix_to_mono(payload, 4), pcm16(25, -25))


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


class DeviceTests(unittest.TestCase):
    def devices(self):
        return [
            InputDevice(0, "Mic", 1, 48000.0, "MME"),
            InputDevice(1, "Mic", 1, 48000.0, "Windows WASAPI"),
            InputDevice(2, "Webcam", 1, 44100.0, "MME"),
        ]

    def test_key_includes_host_api(self):
        first, second = self.devices()[:2]
        self.assertNotEqual(first.key, second.key)

    def test_find_by_key_survives_index_changes(self):
        devices = self.devices()
        moved = [InputDevice(7, "Mic", 1, 48000.0, "Windows WASAPI")]
        found = find_device(None, devices[1].key, moved)
        self.assertIsNotNone(found)
        self.assertEqual(found.index, 7)

    def test_find_by_index_when_key_is_missing(self):
        found = find_device(2, None, self.devices())
        self.assertEqual(found.name, "Webcam")

    def test_chain_prefers_pinned_then_siblings(self):
        chain = device_chain(None, self.devices()[0].key, self.devices())
        self.assertEqual(chain, [0, 1, None])

    def test_chain_ends_with_default(self):
        chain = device_chain(None, None, self.devices())
        self.assertEqual(chain, [None])

    def test_chain_deduplicates(self):
        chain = device_chain(2, self.devices()[2].key, self.devices())
        self.assertEqual(chain, [2, None])


if __name__ == "__main__":
    unittest.main()
