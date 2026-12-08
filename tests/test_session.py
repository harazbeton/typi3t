import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from voicecore.asr import FakeTranscriber  # noqa: E402
from voicecore.session import DictationSession, SessionConfig, SessionError  # noqa: E402


class SessionTests(unittest.TestCase):
    def _session(self, max_seconds=120.0, text="سلام علي"):
        return DictationSession(
            SessionConfig(session_id="s-1", max_seconds=max_seconds),
            FakeTranscriber(text),
        )

    def test_stop_returns_normalized_final(self):
        session = self._session()
        session.push_audio(b"\x00\x00" * 16000)  # 1 second
        event = session.stop()

        self.assertEqual(event["type"], "final")
        self.assertEqual(event["session_id"], "s-1")
        self.assertEqual(event["text"], "سلام علی")
        self.assertEqual(event["duration_ms"], 1000)

    def test_empty_audio(self):
        event = self._session(text="").stop()
        self.assertEqual(event["text"], "")
        self.assertEqual(event["duration_ms"], 0)

    def test_rejects_after_close(self):
        session = self._session()
        session.stop()
        with self.assertRaises(SessionError):
            session.push_audio(b"\x00\x00")

    def test_rejects_audio_over_limit(self):
        session = self._session(max_seconds=0.1)
        with self.assertRaises(SessionError):
            session.push_audio(b"\x00\x00" * 4000)

    def test_cancel(self):
        session = self._session()
        session.push_audio(b"\x00\x00" * 100)
        session.cancel()
        self.assertTrue(session.closed)
        with self.assertRaises(SessionError):
            session.stop()

    def test_rejects_odd_pcm_length(self):
        with self.assertRaises(SessionError):
            self._session().push_audio(b"\x00")


if __name__ == "__main__":
    unittest.main()
