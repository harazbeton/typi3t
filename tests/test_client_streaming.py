import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.streaming import (  # noqa: E402
    SegmenterConfig,
    SpeechSegmenter,
    agc_pcm16,
    frame_rms,
    normalize_pcm16,
    pad_pcm16,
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
        segmenter = SpeechSegmenter(config(min_seconds=0.05, keep_short=False))
        self.assertEqual(segmenter.feed(VOICE + SILENCE * 5), [])
        self.assertFalse(segmenter.active)

    def test_short_speech_is_kept_for_the_next_segment(self):
        segmenter = SpeechSegmenter(config(min_seconds=0.05))
        self.assertEqual(segmenter.feed(VOICE + SILENCE * 5), [])
        self.assertTrue(segmenter.active)

        segments = segmenter.feed(VOICE * 5 + SILENCE * 5)
        self.assertEqual(segments, [VOICE + SILENCE + VOICE * 5])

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


class AudioHelpersTests(unittest.TestCase):
    def test_normalize_boosts_quiet_audio(self):
        quiet = frame(8000, samples=4)
        boosted = normalize_pcm16(quiet)
        values = memoryview(boosted).cast("h")
        self.assertEqual(max(abs(v) for v in values), 19660)

    def test_normalize_respects_max_gain(self):
        quiet = frame(100, samples=4)
        values = memoryview(normalize_pcm16(quiet, max_gain=4.0)).cast("h")
        self.assertEqual(max(abs(v) for v in values), 400)

    def test_normalize_keeps_loud_audio(self):
        loud = frame(30000, samples=4)
        self.assertEqual(normalize_pcm16(loud), loud)

    def test_normalize_ignores_silence(self):
        self.assertEqual(normalize_pcm16(SILENCE), SILENCE)

    def test_pad_adds_silence_on_both_sides(self):
        padded = pad_pcm16(VOICE, 0.1, SAMPLE_RATE)
        margin = int(SAMPLE_RATE * 0.1) * 2
        self.assertEqual(len(padded), len(VOICE) + 2 * margin)
        self.assertEqual(padded[margin:-margin], VOICE)
        self.assertEqual(padded[:margin], b"\x00" * margin)
        self.assertEqual(padded[-margin:], b"\x00" * margin)

    def test_pad_without_seconds_is_a_noop(self):
        self.assertEqual(pad_pcm16(VOICE, 0), VOICE)
        self.assertEqual(pad_pcm16(b"", 0.2, SAMPLE_RATE), b"")


class AgcTests(unittest.TestCase):
    def test_quiet_audio_is_lifted(self):
        quiet = frame(1200, samples=40)
        boosted = agc_pcm16(quiet, SAMPLE_RATE)
        peak = max(abs(v) for v in memoryview(boosted).cast("h"))
        self.assertGreater(peak, 2400)
        self.assertLessEqual(peak, 32000)

    def test_loud_audio_is_untouched(self):
        loud = frame(6000, samples=40)
        self.assertEqual(agc_pcm16(loud, SAMPLE_RATE), loud)

    def test_silence_is_untouched(self):
        silence = frame(0, samples=40)
        self.assertEqual(agc_pcm16(silence, SAMPLE_RATE), silence)

    def test_clip_shorter_than_a_frame_is_untouched(self):
        tiny = frame(1000, samples=4)
        self.assertEqual(agc_pcm16(tiny, SAMPLE_RATE), tiny)

    def test_odd_length_payload_is_returned_as_is(self):
        odd = b"\x01\x02\x03"
        self.assertEqual(agc_pcm16(odd, SAMPLE_RATE), odd)


if __name__ == "__main__":
    unittest.main()
