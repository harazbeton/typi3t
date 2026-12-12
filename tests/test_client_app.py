import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.app import DictationApp  # noqa: E402
from typi3t_client.config import ClientConfig  # noqa: E402
from typi3t_client.inject import InjectionError  # noqa: E402
from typi3t_client.ipc import CoreError  # noqa: E402


class FakeRecorder:
    def __init__(self, pcm=b"\x00\x00" * 1600):
        self.pcm = pcm
        self.started = False
        self.stopped = False
        self.cancelled = False

    def start(self):
        self.started = True
        return self

    def stop(self):
        self.stopped = True
        return self.pcm

    def cancel(self):
        self.cancelled = True


class FakeClient:
    def __init__(self, text="  سلام دنیا  ", error=None):
        self.text = text
        self.error = error
        self.calls = []

    def deliver_sync(self, pcm, **kwargs):
        if self.error is not None:
            raise self.error
        self.calls.append((pcm, kwargs))
        return {"type": "final", "text": self.text}


class AppTests(unittest.TestCase):
    def _app(self, recorder=None, client=None, injector=None, log=None, config=None):
        recorder = recorder or FakeRecorder()
        client = client or FakeClient()
        injected = []

        def default_injector(text, method="sendinput"):
            injected.append((text, method))
            return len(text)

        app = DictationApp(
            config or ClientConfig(port=9000, streaming=False),
            client=client,
            recorder_factory=lambda: recorder,
            injector=injector or default_injector,
            log=log or (lambda _message: None),
        )
        return app, recorder, client, injected

    def test_start_and_stop_are_explicit(self):
        app, recorder, client, injected = self._app()

        self.assertEqual(app.start(), "recording")
        self.assertEqual(app.start(), "recording")  # already recording
        self.assertTrue(app.recording)

        self.assertEqual(app.stop(), "done")
        self.assertFalse(app.recording)
        self.assertEqual(injected, [("سلام دنیا", "sendinput")])
        self.assertEqual(len(client.calls), 1)

    def test_stop_without_start_is_idle(self):
        app, _recorder, client, injected = self._app()
        self.assertEqual(app.stop(), "idle")
        self.assertEqual(client.calls, [])
        self.assertEqual(injected, [])

    def test_replacements_are_applied_before_injection(self):
        config = ClientConfig(
            port=9000,
            streaming=False,
            replacements={"چت جی پی تی": "ChatGPT"},
        )
        app, _recorder, _client, injected = self._app(
            client=FakeClient(text="من چت جی پی تی را دوست دارم"), config=config
        )
        self.assertEqual(app.start(), "recording")
        self.assertEqual(app.stop(), "done")
        self.assertEqual(injected, [("من ChatGPT را دوست دارم", "sendinput")])
        self.assertEqual(app.last_text, "من ChatGPT را دوست دارم")

    def test_system_source_uses_the_loopback_recorder(self):
        from typi3t_client.systemaudio import SystemAudioRecorder

        app = DictationApp(
            ClientConfig(port=9000, capture_source="system", system_device="Speakers"),
            client=FakeClient(),
            recorder_factory=lambda: FakeRecorder(),
            injector=lambda text, method="sendinput": len(text),
            log=lambda _message: None,
        )
        recorder = app._default_recorder()
        self.assertIsInstance(recorder, SystemAudioRecorder)
        self.assertEqual(recorder.device, "Speakers")

    def test_toggle_matches_start_stop(self):
        app, _recorder, _client, injected = self._app()
        self.assertEqual(app.toggle(), "recording")
        self.assertEqual(app.toggle(), "done")
        self.assertEqual(injected, [("سلام دنیا", "sendinput")])

    def test_toggle_start_and_stop(self):
        app, recorder, client, injected = self._app()

        self.assertEqual(app.toggle(), "recording")
        self.assertTrue(app.recording)
        self.assertTrue(recorder.started)

        self.assertEqual(app.toggle(), "done")
        self.assertFalse(app.recording)
        self.assertTrue(recorder.stopped)
        self.assertEqual(injected, [("سلام دنیا", "sendinput")])
        self.assertEqual(client.calls[0][0], recorder.pcm)

    def test_empty_audio_does_not_call_core(self):
        app, _recorder, client, injected = self._app(recorder=FakeRecorder(pcm=b""))

        app.toggle()
        self.assertEqual(app.toggle(), "empty")
        self.assertEqual(client.calls, [])
        self.assertEqual(injected, [])

    def test_core_error_is_reported(self):
        client = FakeClient(error=CoreError("NETWORK_ERROR", "down"))
        app, _recorder, _client, injected = self._app(client=client)

        app.toggle()
        self.assertEqual(app.toggle(), "core_failed")
        self.assertEqual(injected, [])

    def test_empty_transcript_is_not_injected(self):
        client = FakeClient(text="   ")
        app, _recorder, _client, injected = self._app(client=client)

        app.toggle()
        self.assertEqual(app.toggle(), "empty_transcript")
        self.assertEqual(injected, [])

    def test_injection_error_is_reported(self):
        def broken_injector(text, method="sendinput"):
            raise InjectionError("no", code="TARGET_SENSITIVE")

        app, _recorder, _client, _injected = self._app(injector=broken_injector)

        app.toggle()
        self.assertEqual(app.toggle(), "inject_failed")

    def test_cancel_releases_recorder(self):
        app, recorder, _client, _injected = self._app()

        app.toggle()
        app.cancel()

        self.assertTrue(recorder.cancelled)
        self.assertFalse(app.recording)
        self.assertEqual(app.toggle(), "recording")


if __name__ == "__main__":
    unittest.main()
