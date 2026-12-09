"""Toggle-to-dictate orchestration: capture -> core -> inject."""

from __future__ import annotations

import threading
import time

from .capture import CaptureError, MicRecorder
from .config import ClientConfig
from .inject import InjectionError, inject_text
from .ipc import CoreError, VoiceClient


class DictationApp:
    """Glue the microphone, the core client and text injection together."""

    def __init__(
        self,
        config: ClientConfig,
        client: VoiceClient | None = None,
        recorder_factory=None,
        injector=inject_text,
        log=print,
        on_state=None,
    ) -> None:
        self.config = config
        self.client = client or VoiceClient(
            host=config.host,
            port=config.port,
            token=config.token,
        )
        self._recorder_factory = recorder_factory or self._default_recorder
        self._injector = injector
        self._log = log
        self._on_state = on_state
        self._lock = threading.Lock()
        self._recorder: MicRecorder | None = None
        self.last_status = "idle"
        self.last_text = ""

    def _default_recorder(self) -> MicRecorder:
        return MicRecorder(
            sample_rate=self.config.sample_rate,
            device=self.config.device,
            max_seconds=self.config.max_seconds,
        )

    @property
    def recording(self) -> bool:
        with self._lock:
            return self._recorder is not None

    def _state(self, value: str) -> None:
        if self._on_state is not None:
            try:
                self._on_state(value)
            except Exception:  # noqa: BLE001 - state callbacks must not break dictation
                pass

    def _finish(self, status: str, text: str = "") -> str:
        self.last_status = status
        self.last_text = text
        if status in ("capture_failed", "core_failed", "inject_failed"):
            self._state("error")
        elif status == "done":
            self._state("done")
        else:
            self._state("idle")
        return status

    @property
    def level(self) -> float:
        with self._lock:
            recorder = self._recorder
        return recorder.level if recorder is not None else 0.0

    def toggle(self) -> str:
        """Start recording, or stop and transcribe. Returns a short status code."""
        return self.stop() if self.recording else self.start()

    def start(self) -> str:
        """Start recording. Returns ``recording`` or a failure status."""
        with self._lock:
            if self._recorder is not None:
                return "recording"

        try:
            recorder = self._recorder_factory()
            recorder.start()
        except CaptureError as exc:
            self._log("[mic] %s" % exc)
            return self._finish("capture_failed")
        except Exception as exc:  # noqa: BLE001 - keep the hotkey loop alive
            self._log("[mic] %s" % exc)
            return self._finish("capture_failed")

        with self._lock:
            if self._recorder is not None:
                # A stop request raced with the start; drop this recorder.
                try:
                    recorder.cancel()
                except Exception:  # noqa: BLE001
                    pass
                return "idle"
            self._recorder = recorder

        self._state("recording")
        self._log("[rec] recording... release the key (or press it again) to stop")
        return "recording"

    def stop(self) -> str:
        """Stop recording and transcribe. Returns a terminal status code."""
        with self._lock:
            recorder = self._recorder
            self._recorder = None

        if recorder is None:
            return "idle"

        self._state("processing")
        started = time.perf_counter()
        try:
            pcm = recorder.stop()
        except CaptureError as exc:
            self._log("[mic] %s" % exc)
            return self._finish("capture_failed")

        seconds = len(pcm) / (2 * self.config.sample_rate) if pcm else 0.0
        if not pcm:
            self._log("[warn] no audio was captured")
            return self._finish("empty")

        self._log("[asr] %.1fs of audio, waiting for the core..." % seconds)
        try:
            event = self.client.deliver_sync(
                pcm,
                sample_rate=self.config.sample_rate,
                language=self.config.language,
                on_partial=self._on_partial if self.config.show_partial else None,
            )
        except CoreError as exc:
            self._log("[core] %s" % exc)
            return self._finish("core_failed")
        except Exception as exc:  # noqa: BLE001 - keep the hotkey loop alive
            self._log("[core] %s" % exc)
            return self._finish("core_failed")

        text = str(event.get("text") or "").strip()
        elapsed = time.perf_counter() - started
        if not text:
            self._log("[asr] empty transcript (%.1fs)" % elapsed)
            return self._finish("empty_transcript")

        try:
            injected = self._injector(text, method=self.config.inject_method)
        except InjectionError as exc:
            self._log("[inject] %s" % exc)
            return self._finish("inject_failed", text)
        except Exception as exc:  # noqa: BLE001 - keep the hotkey loop alive
            self._log("[inject] %s" % exc)
            return self._finish("inject_failed", text)

        self._log("[ok] %d chars in %.1fs: %s" % (injected, elapsed, text))
        return self._finish("done", text)

    def _on_partial(self, message: dict) -> None:
        self._log("[partial] %s" % message.get("text", ""))

    def cancel(self) -> None:
        with self._lock:
            recorder = self._recorder
            self._recorder = None
        if recorder is not None:
            recorder.cancel()
        self._state("idle")
