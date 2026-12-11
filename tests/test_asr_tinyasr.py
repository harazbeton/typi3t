import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from voicecore.asr import TinyAsrTranscriber  # noqa: E402
from voicecore.asr.base import AsrUnavailable  # noqa: E402
from voicecore.asr.tinyasr import (  # noqa: E402
    TranscriptState,
    join_words,
    parse_events,
)

MODEL_DIR = ROOT / "models" / "tinyasr"


class JoinWordsTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(join_words(None), "")
        self.assertEqual(join_words([]), "")

    def test_joins_with_a_single_space(self):
        self.assertEqual(
            join_words([{"text": "این"}, {"text": "یک"}, {"text": "آزمایش"}]),
            "این یک آزمایش",
        )

    def test_keeps_existing_spacing(self):
        self.assertEqual(
            join_words([{"text": "سلام،"}, {"text": " حال"}]),
            "سلام، حال",
        )

    def test_accepts_plain_strings(self):
        self.assertEqual(join_words(["a", "b"]), "a b")


class ParseEventsTests(unittest.TestCase):
    def test_decodes_a_json_array(self):
        events = parse_events('[{"type":"commit","words":[{"text":"سلام"}]}]')
        self.assertEqual(events[0]["type"], "commit")

    def test_accepts_bytes(self):
        events = parse_events(b'[{"type":"partial","open":[],"tail":[]}]')
        self.assertEqual(events[0]["type"], "partial")

    def test_empty_and_garbage_are_ignored(self):
        for value in (None, b"", "", "not json", "{}", "[1, 2]"):
            self.assertEqual(parse_events(value), [])


class TranscriptStateTests(unittest.TestCase):
    def test_commit_replaces_partials(self):
        state = TranscriptState()
        state.apply([{"type": "partial", "open": [{"text": "این"}], "tail": [{"text": "یک"}]}])
        self.assertEqual(state.text, "این یک")
        state.apply([{"type": "commit", "words": [{"text": "این یک"}]}])
        self.assertEqual(state.text, "این یک")

    def test_replace_resets_committed(self):
        state = TranscriptState()
        state.apply([{"type": "commit", "words": [{"text": "old"}]}])
        state.apply([{"type": "replace", "words": [{"text": "new"}, {"text": "text"}]}])
        self.assertEqual(state.text, "new text")

    def test_partial_after_commit_is_appended(self):
        state = TranscriptState()
        state.apply([{"type": "commit", "words": [{"text": "سلام"}]}])
        state.apply([{"type": "partial", "open": [{"text": "دنیا"}]}])
        self.assertEqual(state.text, "سلام دنیا")


class MissingFilesTests(unittest.TestCase):
    def test_missing_files_raise_asr_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(AsrUnavailable) as ctx:
                TinyAsrTranscriber(tmp)
        self.assertIn("tinyasr.dll", str(ctx.exception))


@unittest.skipUnless(
    all((MODEL_DIR / name).is_file() for name in ("tinyasr.dll", "en-fa.tzf", "silero_vad.onnx")),
    "tinyasr files are not downloaded (run scripts/get-tinyasr.ps1)",
)
class IntegrationTests(unittest.TestCase):
    def test_silence_gives_no_text(self):
        from voicecore.audio import AudioClip

        transcriber = TinyAsrTranscriber(MODEL_DIR, num_threads=2, beam=1)
        try:
            clip = AudioClip(pcm=b"\x00\x00" * 16000, sample_rate=16000)
            self.assertEqual(transcriber.transcribe(clip), "")
        finally:
            transcriber.close()

    def test_rejects_wrong_sample_rate(self):
        from voicecore.audio import AudioClip
        from voicecore.asr.base import AsrError

        transcriber = TinyAsrTranscriber(MODEL_DIR, num_threads=1, beam=1)
        try:
            clip = AudioClip(pcm=b"\x00\x00" * 8000, sample_rate=8000)
            with self.assertRaises(AsrError):
                transcriber.transcribe(clip)
        finally:
            transcriber.close()


if __name__ == "__main__":
    unittest.main()
