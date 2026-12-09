import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.streaming import (  # noqa: E402
    SegmenterConfig,
    SpeechSegmenter,
    frame_rms,
)

SAMPLE_RATE = 1000  # keeps frames tiny and deterministic in tests


def frame(value: int, samples: int = 10) -> bytes:
    return int(value).to_bytes(2, "little", signed=True) * samples


SILENCE = frame(0)
VOICE = frame(8000)


def config(**overrides) -> SegmenterConfig:
    defaults = dict(
        sample_rate=SAMPLE_RATE,
        frame_ms=10,
        threshold=0.1,
        silence_seconds=0.04,
        min_seconds=0.02,
        max_seconds=1.0,
    )
    defaults.update(overrides)
    return SegmenterConfig(**defaults)


class FrameRmsTests(unittest.TestCase):
    def test_silence_is_zero(self):
        self.assertEqual(frame_rms(SILENCE), 0.0)

    def test_loud_frame(self):
        self.assertAlmostEqual(frame_rms(VOICE), 8000 / 32768)

    def test_empty_and_odd_payload(self):
        self.assertEqual(frame_rms(b""), 0.0)
        self.assertEqual(frame_rms(b"\x01"), 0.0)


class SegmenterTests(unittest.TestCase):
    def test_silence_ends_a_segment(self):
        segmenter = SpeechSegmenter(config())
        audio = VOICE * 5 + SILENCE * 5

        segments = segmenter.feed(audio)
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0], VOICE * 5)
        self.assertFalse(segmenter.active)

    def test_leading_silence_is_dropped(self):
        segmenter = SpeechSegmenter(config())
        segments = segmenter.feed(SILENCE * 10 + VOICE * 3 + SILENCE * 5)

        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0], VOICE * 3)

    def test_short_noise_is_ignored(self):
        segmenter = SpeechSegmenter(config(min_seconds=0.05))
        self.assertEqual(segmenter.feed(VOICE + SILENCE * 5), [])
        self.assertFalse(segmenter.active)

    def test_max_length_forces_a_segment(self):
        segmenter = SpeechSegmenter(config(max_seconds=0.05))
        first = segmenter.feed(VOICE * 4)

        self.assertEqual(first, [])
        second = segmenter.feed(VOICE)
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0], VOICE * 5)

    def test_flush_returns_pending_speech(self):
        segmenter = SpeechSegmenter(config())
        segmenter.feed(SILENCE + VOICE * 3)

        self.assertTrue(segmenter.active)
        self.assertEqual(segmenter.flush(), VOICE * 3)
        self.assertIsNone(segmenter.flush())

    def test_flush_ignores_silence_only(self):
        segmenter = SpeechSegmenter(config())
        segmenter.feed(SILENCE * 5)
        self.assertIsNone(segmenter.flush())

    def test_partial_frames_are_buffered_until_complete(self):
        segmenter = SpeechSegmenter(config())
        payload = VOICE * 3 + SILENCE * 5

        segments = []
        for index in range(0, len(payload), 7):
            segments.extend(segmenter.feed(payload[index : index + 7]))

        self.assertEqual(segments, [VOICE * 3])

    def test_multiple_segments_in_one_feed(self):
        segmenter = SpeechSegmenter(config())
        first = VOICE * 3 + SILENCE * 5
        second = VOICE * 2 + SILENCE * 5

        segments = segmenter.feed(first + second)
        self.assertEqual(segments, [VOICE * 3, VOICE * 2])

    def test_reset_discards_buffered_audio(self):
        segmenter = SpeechSegmenter(config())
        segmenter.feed(VOICE * 3)
        segmenter.reset()

        self.assertFalse(segmenter.active)
        self.assertIsNone(segmenter.flush())

    def test_preview_returns_current_utterance(self):
        segmenter = SpeechSegmenter(config())
        segmenter.feed(VOICE * 3)

        self.assertTrue(segmenter.active)
        self.assertEqual(segmenter.preview_pcm(), VOICE * 3)
        # Preview does not consume the buffer.
        self.assertEqual(segmenter.flush(), VOICE * 3)

    def test_preview_window_keeps_the_tail(self):
        segmenter = SpeechSegmenter(config())
        segmenter.feed(VOICE * 5)

        self.assertEqual(segmenter.preview_pcm(0.02), VOICE * 2)

    def test_preview_is_empty_without_speech(self):
        segmenter = SpeechSegmenter(config())
        segmenter.feed(SILENCE * 5)
        self.assertEqual(segmenter.preview_pcm(), b"")


if __name__ == "__main__":
    unittest.main()
