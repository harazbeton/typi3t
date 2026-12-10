import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.app import SEGMENT_PADDING_SECONDS, DictationApp  # noqa: E402
from typi3t_client.config import ClientConfig  # noqa: E402
from typi3t_client.inject import InjectionError  # noqa: E402
from typi3t_client.ipc import CoreError  # noqa: E402


def wait_until(predicate, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def audio(seconds: float = 0.2) -> bytes:
    """PCM16 payload of the given length (content is irrelevant for doubles)."""
    return b"\x01\x00" * int(16000 * seconds)


class FakeStreamRecorder:
    """Recorder double with explicit pending/discard/halt semantics."""

    def __init__(self, chunks=None):
        self.chunks = list(chunks or [])
        self.started = False
        self.halted = False
        self.stopped = False
        self.cancelled = False
        self._lock = threading.Lock()

    def start(self):
        self.started = True
        return self

    def push(self, pcm: bytes) -> None:
        with self._lock:
            self.chunks.append(pcm)

    def pending(self) -> bytes:
        with self._lock:
            return self.chunks[0] if self.chunks else b""

    def discard(self) -> None:
        with self._lock:
            if self.chunks:
                self.chunks.pop(0)

    def halt(self) -> None:
        self.halted = True

    def stop(self) -> bytes:
        self.stopped = True
        return b""

    def cancel(self) -> None:
        self.cancelled = True

    @property
    def level(self) -> float:
        return 0.0


class FakeStreamClient:
    def __init__(self, texts=None, error=None):
        self.texts = list(texts or ["سلام", "دنیا"])
        self.error = error
        self.segments = []

    def deliver_sync(self, pcm, **kwargs):
        self.segments.append((pcm, kwargs))
        if self.error is not None:
            raise self.error
        text = self.texts.pop(0) if self.texts else ""
        return {"type": "final", "text": text}


class PassthroughSegmenter:
    active = False
    buffered_seconds = 0.0

    def __init__(self):
        self.flushed = 0

    def feed(self, pcm):
        return [pcm] if pcm else []

    def flush(self):
        self.flushed += 1
        return None

    def preview_pcm(self, max_seconds=None):
        return b""


class StreamingAppTests(unittest.TestCase):
    def _app(self, recorder=None, client=None, injector=None, segmenter=None, real_segmenter=False, **config):
        recorder = recorder or FakeStreamRecorder()
        client = client or FakeStreamClient()
        injected = []
        partials = []

        def default_injector(text, method="sendinput"):
            injected.append((text, method))
            return len(text)

        settings = dict(port=9000, streaming=True, stream_min_seconds=0.01)
        settings.update(config)
        factory = None if real_segmenter else (lambda: segmenter or PassthroughSegmenter())
        app = DictationApp(
            ClientConfig(**settings),
            client=client,
            recorder_factory=lambda: recorder,
            injector=injector or default_injector,
            log=lambda _message: None,
            on_state=None,
            on_partial=partials.append,
            segmenter_factory=factory,
            poll_interval=0.01,
        )
        return app, recorder, client, injected, partials

    def test_types_segments_before_release(self):
        app, recorder, client, injected, _partials = self._app()

        self.assertEqual(app.start(), "recording")
        recorder.push(audio())
        self.assertTrue(wait_until(lambda: len(injected) == 1))
        self.assertEqual(injected, [("سلام ", "sendinput")])

        recorder.push(audio(0.3))
        self.assertTrue(wait_until(lambda: len(injected) == 2))
        self.assertEqual(injected, [("سلام ", "sendinput"), ("دنیا ", "sendinput")])

        self.assertEqual(app.stop(), "done")
        self.assertEqual(app.last_text, "سلام دنیا")

    def test_stop_uses_halt_and_flushes_tail(self):
        app, recorder, client, injected, _partials = self._app()

        app.start()
        recorder.push(audio())
        self.assertEqual(app.stop(), "done")

        self.assertTrue(recorder.halted)
        self.assertFalse(recorder.stopped)
        self.assertEqual(injected[0], ("سلام ", "sendinput"))
        self.assertEqual(app.last_text, "سلام")

    def test_no_speech_reports_empty_transcript(self):
        app, _recorder, client, injected, _partials = self._app()

        app.start()
        self.assertEqual(app.stop(), "empty_transcript")
        self.assertEqual(client.segments, [])
        self.assertEqual(injected, [])

    def test_short_audio_waits_for_more_speech(self):
        app, recorder, client, injected, _partials = self._app(
            stream_min_seconds=0.5
        )

        app.start()
        recorder.push(audio(0.2))
        self.assertTrue(wait_until(lambda: bytes(app._stream_buffer) == audio(0.2)))
        self.assertEqual(client.segments, [])

        recorder.push(audio(0.4))
        self.assertTrue(wait_until(lambda: len(injected) == 1))
        payload = client.segments[0][0]
        margin = int(16000 * SEGMENT_PADDING_SECONDS) * 2
        self.assertEqual(len(payload), len(audio(0.6)) + 2 * margin)
        self.assertEqual(payload[:margin], b"\x00" * margin)
        self.assertEqual(injected, [("سلام ", "sendinput")])
        self.assertEqual(app.stop(), "done")

    def test_empty_segment_is_merged_into_the_next_one(self):
        client = FakeStreamClient(texts=["", "سلام"])
        app, recorder, client, injected, _partials = self._app(client=client)

        app.start()
        recorder.push(audio())
        self.assertTrue(wait_until(lambda: len(client.segments) == 1))
        self.assertEqual(injected, [])
        self.assertEqual(bytes(app._stream_buffer), audio())

        recorder.push(audio(0.3))
        self.assertTrue(wait_until(lambda: len(injected) == 1))
        self.assertEqual(injected[0], ("سلام ", "sendinput"))
        self.assertEqual(bytes(app._stream_buffer), b"")
        self.assertEqual(app.stop(), "done")
        self.assertEqual(app.last_text, "سلام")

    def test_carry_is_sent_once_more_on_stop(self):
        client = FakeStreamClient(texts=["", ""])
        app, recorder, client, injected, _partials = self._app(client=client)

        app.start()
        recorder.push(audio())
        self.assertTrue(wait_until(lambda: len(client.segments) == 1))
        self.assertEqual(app.stop(), "empty_transcript")
        self.assertEqual(len(client.segments), 2)
        self.assertEqual(injected, [])

    def test_core_error_is_reported(self):
        client = FakeStreamClient(error=CoreError("NETWORK_ERROR", "down"))
        app, recorder, _client, injected, _partials = self._app(client=client)

        app.start()
        recorder.push(audio())
        self.assertTrue(wait_until(lambda: app._stream_error != ""))
        self.assertEqual(app.stop(), "core_failed")
        self.assertEqual(injected, [])

    def test_injection_error_is_reported(self):
        def broken(text, method="sendinput"):
            raise InjectionError("no", code="TARGET_SENSITIVE")

        app, recorder, _client, _injected, _partials = self._app(injector=broken)

        app.start()
        recorder.push(audio())
        self.assertTrue(wait_until(lambda: app._stream_error != ""))
        self.assertEqual(app.stop(), "inject_failed")

    def test_real_segmenter_emits_on_silence(self):
        def voice(samples=320):
            return (4000).to_bytes(2, "little", signed=True) * samples

        def silence(samples=320):
            return (0).to_bytes(2, "little", signed=True) * samples

        recorder = FakeStreamRecorder()
        client = FakeStreamClient(texts=["یک", "دو"])
        app, _recorder, _client, injected, _partials = self._app(
            recorder=recorder,
            client=client,
            real_segmenter=True,
            stream_silence_seconds=0.04,
            stream_min_seconds=0.01,
            stream_threshold=0.05,
        )

        app.start()
        pushed = voice() + silence() * 4
        recorder.push(pushed)
        self.assertTrue(wait_until(lambda: len(client.segments) == 1))
        payload = client.segments[0][0]
        margin = int(16000 * SEGMENT_PADDING_SECONDS) * 2
        self.assertEqual(len(payload), len(pushed) + 2 * margin)
        self.assertTrue(payload.startswith(b"\x00" * margin))

        recorder.push(voice())
        self.assertEqual(app.stop(), "done")
        self.assertEqual(app.last_text, "یک دو")
        self.assertEqual(injected, [("یک ", "sendinput"), ("دو ", "sendinput")])

    def test_cancel_does_not_type_remaining_audio(self):
        app, recorder, _client, injected, _partials = self._app()

        app.start()
        recorder.push(b"one")
        app.cancel()

        self.assertTrue(recorder.cancelled)
        self.assertEqual(injected, [])

    def test_preview_shows_text_without_typing(self):
        def voice(samples=320):
            return (4000).to_bytes(2, "little", signed=True) * samples

        recorder = FakeStreamRecorder()
        client = FakeStreamClient(texts=["پیش‌نمایش"])
        app, _recorder, _client, injected, partials = self._app(
            recorder=recorder,
            client=client,
            real_segmenter=True,
            preview=True,
            preview_interval_seconds=0.01,
            preview_window_seconds=4.0,
            stream_silence_seconds=0.5,
            stream_min_seconds=0.01,
            stream_threshold=0.05,
            stream_max_seconds=10.0,
        )

        app.start()
        recorder.push(voice() * 60)  # 1.2s of continuous speech
        self.assertTrue(wait_until(lambda: "پیش‌نمایش" in partials))
        self.assertEqual(injected, [])
        app.stop()

    def test_preview_can_be_disabled(self):
        def voice(samples=320):
            return (4000).to_bytes(2, "little", signed=True) * samples

        recorder = FakeStreamRecorder()
        app, _recorder, client, _injected, partials = self._app(
            recorder=recorder,
            real_segmenter=True,
            preview=False,
            preview_interval_seconds=0.01,
            stream_threshold=0.05,
        )

        app.start()
        recorder.push(voice() * 60)
        self.assertFalse(wait_until(lambda: bool(partials), 0.2))
        self.assertEqual(client.segments, [])
        app.stop()


if __name__ == "__main__":
    unittest.main()
