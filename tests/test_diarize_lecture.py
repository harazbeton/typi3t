import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from voicecore.diarize import (  # noqa: E402
    DiarizeError,
    Diarizer,
    SpeakerTurn,
    cosine,
    main_speaker,
    merge_turns,
    model_paths,
    pcm_to_float,
    speaker_totals,
)
from voicecore.lecture import (  # noqa: E402
    LectureLine,
    best_match,
    format_lines,
    format_timestamp,
    longest_turns,
    slice_pcm,
    speaker_embeddings,
    speaker_order,
)

SECOND = 16000 * 2  # one second of 16 kHz mono PCM16


def pcm_of(seconds: float) -> bytes:
    return b"\x00\x00" * int(16000 * seconds)


class MergeTurnTests(unittest.TestCase):
    def test_joins_same_speaker_across_a_breath(self):
        turns = [SpeakerTurn(1, 0.0, 1.0), SpeakerTurn(1, 1.4, 2.0)]
        merged = merge_turns(turns)
        self.assertEqual(len(merged), 1)
        self.assertAlmostEqual(merged[0].start, 0.0)
        self.assertAlmostEqual(merged[0].end, 2.0)

    def test_keeps_a_real_speaker_change(self):
        turns = [SpeakerTurn(1, 0.0, 1.0), SpeakerTurn(2, 1.1, 2.0)]
        self.assertEqual(len(merge_turns(turns)), 2)

    def test_drops_a_tiny_interjection(self):
        turns = [
            SpeakerTurn(1, 0.0, 3.0),
            SpeakerTurn(2, 3.2, 3.5),
            SpeakerTurn(1, 3.7, 6.0),
        ]
        merged = merge_turns(turns)
        self.assertEqual([turn.speaker for turn in merged], [1])
        self.assertAlmostEqual(merged[0].end, 6.0)

    def test_keeps_short_turn_at_the_edge(self):
        turns = [SpeakerTurn(2, 0.0, 0.2), SpeakerTurn(1, 0.3, 3.0)]
        self.assertEqual(len(merge_turns(turns)), 2)

    def test_empty(self):
        self.assertEqual(merge_turns([]), [])


class SpeakerStatsTests(unittest.TestCase):
    def test_totals_and_main_speaker(self):
        turns = [
            SpeakerTurn(1, 0.0, 5.0),
            SpeakerTurn(2, 5.0, 6.0),
            SpeakerTurn(1, 6.0, 8.0),
        ]
        totals = speaker_totals(turns)
        self.assertAlmostEqual(totals[1], 7.0)
        self.assertAlmostEqual(totals[2], 1.0)
        self.assertEqual(main_speaker(turns), 1)
        self.assertIsNone(main_speaker([]))

    def test_order_of_first_appearance(self):
        turns = [SpeakerTurn(7, 0.0, 1.0), SpeakerTurn(3, 1.0, 2.0)]
        self.assertEqual(speaker_order(turns), [7, 3])

    def test_longest_turn_per_speaker(self):
        turns = [SpeakerTurn(1, 0.0, 1.0), SpeakerTurn(1, 2.0, 5.0), SpeakerTurn(2, 6.0, 6.5)]
        longest = longest_turns(turns)
        self.assertAlmostEqual(longest[1].duration, 3.0)
        self.assertAlmostEqual(longest[2].duration, 0.5)


class SliceTests(unittest.TestCase):
    def test_pads_both_sides(self):
        pcm = pcm_of(2.0)
        audio = slice_pcm(pcm, 1.0, 1.0, pad_seconds=0.25)
        self.assertEqual(len(audio), int(0.5 * 16000) * 2)

    def test_clamps_to_the_file(self):
        pcm = pcm_of(1.0)
        audio = slice_pcm(pcm, 0.0, 1.0, pad_seconds=0.5)
        self.assertEqual(len(audio), len(pcm))

    def test_empty_when_outside(self):
        self.assertEqual(slice_pcm(pcm_of(1.0), 5.0, 6.0), b"")

    def test_rejects_zero_rate(self):
        with self.assertRaises(ValueError):
            slice_pcm(b"", 0.0, 1.0, sample_rate=0)


class FormatTests(unittest.TestCase):
    def test_timestamp(self):
        self.assertEqual(format_timestamp(0), "00:00")
        self.assertEqual(format_timestamp(65.9), "01:05")
        self.assertEqual(format_timestamp(-3), "00:00")

    def test_lines_are_numbered_by_appearance(self):
        lines = [
            LectureLine(5, 0.0, 12.0, "سلام"),
            LectureLine(2, 12.0, 20.0, "بله"),
        ]
        text = format_lines(lines)
        self.assertIn("گوینده 1: سلام", text)
        self.assertIn("گوینده 2: بله", text)
        self.assertTrue(text.startswith("[00:00–00:12]"))

    def test_empty_text_is_skipped(self):
        lines = [LectureLine(1, 0.0, 1.0, "")]
        self.assertEqual(format_lines(lines), "")


class EmbeddingTests(unittest.TestCase):
    def test_cosine(self):
        self.assertAlmostEqual(cosine([1, 0], [1, 0]), 1.0)
        self.assertAlmostEqual(cosine([1, 0], [0, 1]), 0.0)
        self.assertEqual(cosine([], []), 0.0)
        self.assertEqual(cosine([1, 0], [1, 0, 0]), 0.0)

    def test_best_match(self):
        speaker, score = best_match([1.0, 0.0], {1: [0.0, 1.0], 2: [1.0, 0.1]})
        self.assertEqual(speaker, 2)
        self.assertGreater(score, 0.9)
        self.assertEqual(best_match([1.0], {}), (None, 0.0))

    def test_voice_prints_use_the_longest_turn(self):
        pcm = pcm_of(6.0)
        turns = [SpeakerTurn(1, 0.0, 2.0), SpeakerTurn(1, 3.0, 5.0), SpeakerTurn(9, 5.0, 6.0)]
        seen = []

        def embed(audio):
            seen.append(len(audio))
            return [float(len(audio))]

        result = speaker_embeddings(turns, pcm, embed)
        self.assertEqual(set(result), {1, 9})
        # 2.25s padded slice for speaker 1 (the pad is clipped at the start),
        # 1.25s (clamped at the end) for speaker 9.
        self.assertEqual(set(seen), {72000, 40000})

    def test_one_bad_turn_does_not_stop_the_rest(self):
        pcm = pcm_of(3.0)
        turns = [SpeakerTurn(1, 0.0, 2.0), SpeakerTurn(2, 2.0, 3.0)]

        def embed(audio):
            if len(audio) < 60000:
                raise RuntimeError("too quiet")
            return [1.0]

        result = speaker_embeddings(turns, pcm, embed)
        self.assertIn(1, result)


class ModelTests(unittest.TestCase):
    def test_missing_models_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(DiarizeError):
                model_paths(tmp)
            with self.assertRaises(DiarizeError):
                Diarizer(tmp)

    def test_float_conversion(self):
        pcm = b"\x00\x40\x00\xc0"  # 16384, -16384
        samples = pcm_to_float(pcm)
        self.assertAlmostEqual(float(samples[0]), 0.5, places=3)
        self.assertAlmostEqual(float(samples[1]), -0.5, places=3)


if __name__ == "__main__":
    unittest.main()
