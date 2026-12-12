"""Dictation orchestration: capture -> core -> inject."""

from __future__ import annotations

import inspect
import threading
import time

from .capture import CaptureError, MicRecorder, device_chain, list_input_devices
from .profiles import tunings_for
from .systemaudio import SystemAudioRecorder
from .config import ClientConfig
from .inject import InjectionError, inject_text, release_modifiers
from .ipc import CoreError, VoiceClient
from .replacements import apply_replacements
from .streaming import (
    SegmenterConfig,
    SpeechSegmenter,
    agc_pcm16,
    pad_pcm16,
)

SEGMENT_PADDING_SECONDS = 0.2
SEGMENT_CARRY_LIMIT_SECONDS = 15.0
SEGMENTER_MIN_SECONDS = 0.2


def _accepts_device(factory) -> bool:
    """Whether a recorder factory takes a device index argument."""
    try:
        signature = inspect.signature(factory)
    except (TypeError, ValueError):
        return False
    for parameter in signature.parameters.values():
        if parameter.kind in (
            parameter.POSITIONAL_ONLY,
            parameter.POSITIONAL_OR_KEYWORD,
            parameter.VAR_POSITIONAL,
        ):
            return True
    return False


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
        on_partial=None,
        segmenter_factory=None,
        poll_interval: float = 0.1,
    ) -> None:
        self.config = config
        self.client = client or VoiceClient(
            host=config.host,
            port=config.port,
            token=config.token,
        )
        self._recorder_factory = recorder_factory or self._default_recorder
        self._factory_takes_device = _accepts_device(self._recorder_factory)
        self._injector = injector
        self._log = log
        self._on_state = on_state
        self._on_partial = on_partial
        self._segmenter_factory = segmenter_factory or self._default_segmenter
        self._poll_interval = max(0.01, float(poll_interval))
        self._lock = threading.Lock()
        self._recorder: MicRecorder | None = None
        self.last_status = "idle"
        self.last_text = ""
        self._stream_thread: threading.Thread | None = None
        self._stream_stop: threading.Event | None = None
        self._stream_cancel = threading.Event()
        self._stream_parts: list[str] = []
        self._stream_buffer = bytearray()
        self._stream_error = ""
        self._stream_error_code = ""
        self._preview_error = ""

    def _default_recorder(self, index: int | None = None):
        if self.config.capture_source == "system":
            return SystemAudioRecorder(
                sample_rate=self.config.sample_rate,
                device=self.config.system_device,
                max_seconds=self.config.max_seconds,
            )
        return MicRecorder(
            sample_rate=self.config.sample_rate,
            device=index,
            max_seconds=self.config.max_seconds,
            prefer_wasapi=self.config.prefer_wasapi,
        )

    def _new_recorder(self, index: int | None) -> MicRecorder:
        if self._factory_takes_device:
            return self._recorder_factory(index)
        return self._recorder_factory()

    def _default_segmenter(self) -> SpeechSegmenter:
        tunings = tunings_for(self.config)
        return SpeechSegmenter(
            SegmenterConfig(
                sample_rate=self.config.sample_rate,
                threshold=tunings.threshold,
                silence_seconds=tunings.silence_seconds,
                # Only filter blips here; the app decides when enough audio
                # has accumulated to be worth a transcription.
                min_seconds=min(SEGMENTER_MIN_SECONDS, tunings.min_seconds),
                max_seconds=self.config.stream_max_seconds,
            )
        )

    @property
    def streaming(self) -> bool:
        return bool(self.config.streaming)

    def _open_recorder(self) -> tuple[MicRecorder | None, str]:
        """Open the pinned microphone, falling back to siblings/default."""
        if self.config.capture_source == "system":
            return self._open_system_recorder()

        try:
            devices = list_input_devices()
        except CaptureError as exc:
            devices = []
            self._log("[mic] %s" % exc)

        last_error = ""
        if self._factory_takes_device:
            chain = device_chain(self.config.device, self.config.device_key, devices)
        else:
            chain = [self.config.device]
        for index in chain:
            try:
                recorder = self._new_recorder(index)
                recorder.start()
            except CaptureError as exc:
                last_error = str(exc)
                self._log("[mic] device %s: %s" % (index, exc))
                continue
            except Exception as exc:  # noqa: BLE001 - keep the hotkey loop alive
                last_error = str(exc)
                self._log("[mic] device %s: %s" % (index, exc))
                continue

            if index is not None and index != self.config.device:
                match = next((item for item in devices if item.index == index), None)
                if match is not None:
                    self.config.device = match.index
                    self.config.device_key = match.key
                    self._log("[mic] using %s" % match.key)
            return recorder, ""

        return None, last_error

    def _open_system_recorder(self):
        """Open the speaker loopback; there is no device chain to walk."""
        try:
            recorder = self._new_recorder(None)
            recorder.start()
        except CaptureError as exc:
            self._log("[system] %s" % exc)
            return None, str(exc)
        except Exception as exc:  # noqa: BLE001 - keep the hotkey loop alive
            self._log("[system] %s" % exc)
            return None, str(exc)
        self._log("[system] recording %s" % (recorder.device_name or "the speakers"))
        return recorder, ""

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

    def _emit_partial(self, text: str) -> None:
        if self._on_partial is None:
            return
        try:
            self._on_partial(text)
        except Exception:  # noqa: BLE001 - preview must never break dictation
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
        if self.streaming:
            return self._start_stream()

        with self._lock:
            if self._recorder is not None:
                return "recording"

        recorder, error = self._open_recorder()
        if recorder is None:
            if error:
                self._log("[mic] %s" % error)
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
        if self.streaming:
            return self._stop_stream()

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
        text = apply_replacements(text, self.config.replacements)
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

    # -- streaming mode (type while speaking) ---------------------------

    def _start_stream(self) -> str:
        with self._lock:
            if self._recorder is not None:
                return "recording"

        recorder, error = self._open_recorder()
        if recorder is None:
            if error:
                self._log("[mic] %s" % error)
            return self._finish("capture_failed")

        with self._lock:
            if self._recorder is not None:
                try:
                    recorder.cancel()
                except Exception:  # noqa: BLE001
                    pass
                return "idle"
            self._recorder = recorder
            self._stream_parts = []
            self._stream_buffer = bytearray()
            self._stream_error = ""
            self._stream_error_code = ""
            self._preview_error = ""
            stop_event = threading.Event()
            self._stream_stop = stop_event
            self._stream_cancel = threading.Event()
            self._stream_thread = threading.Thread(
                target=self._stream_loop,
                args=(recorder, stop_event),
                name="typi3t-stream",
                daemon=True,
            )
            self._stream_thread.start()

        self._state("recording")
        self._log("[rec] recording... text is typed at short pauses; release to finish")
        return "recording"

    def _stop_stream(self) -> str:
        with self._lock:
            recorder = self._recorder
            self._recorder = None
            thread = self._stream_thread
            stop_event = self._stream_stop
            self._stream_thread = None
            self._stream_stop = None

        if recorder is None:
            return "idle"

        self._state("processing")
        capture_error = ""
        try:
            recorder.halt()
        except CaptureError as exc:
            capture_error = str(exc)
            self._log("[mic] %s" % exc)
        except Exception as exc:  # noqa: BLE001
            capture_error = str(exc)
            self._log("[mic] %s" % exc)

        if stop_event is not None:
            stop_event.set()
        if thread is not None:
            thread.join(timeout=max(30.0, float(self.config.max_seconds)))

        text = " ".join(part for part in self._stream_parts if part).strip()
        if self._stream_error:
            self._log("[stream] %s" % self._stream_error)
            return self._finish(self._stream_error_code or "core_failed", text)
        if capture_error:
            return self._finish("capture_failed", text)
        if not text:
            return self._finish("empty_transcript", text)

        self._log("[ok] %d chars typed while speaking" % len(text))
        return self._finish("done", text)

    def _stream_loop(self, recorder, stop_event: threading.Event) -> None:
        segmenter = self._segmenter_factory()
        interval = max(0.1, float(self.config.preview_interval_seconds))
        preview_due = time.monotonic() + interval
        try:
            while not stop_event.wait(self._poll_interval):
                emitted = self._stream_drain(recorder, segmenter)
                if emitted:
                    preview_due = time.monotonic() + interval
                elif self._maybe_preview(segmenter, preview_due):
                    preview_due = time.monotonic() + interval
            self._stream_drain(recorder, segmenter)
            tail = segmenter.flush()
            if tail:
                self._transcribe_buffer()
            if self._stream_buffer and not self._stream_cancel.is_set():
                # Nothing recognised the buffered audio yet; try once more.
                self._transcribe_buffer(final=True)
        except CoreError as exc:
            self._stream_error = str(exc)
            self._stream_error_code = "core_failed"
            self._log("[core] %s" % exc)
        except InjectionError as exc:
            self._stream_error = str(exc)
            self._stream_error_code = "inject_failed"
            self._log("[inject] %s" % exc)
        except Exception as exc:  # noqa: BLE001 - keep the app alive
            self._stream_error = str(exc)
            self._stream_error_code = "core_failed"
            self._log("[stream] %s" % exc)

    def _stream_drain(self, recorder, segmenter: SpeechSegmenter) -> int:
        pcm = recorder.pending()
        if not pcm:
            return 0
        recorder.discard()
        self._stream_buffer.extend(pcm)
        limit = int(self.config.sample_rate * 2 * SEGMENT_CARRY_LIMIT_SECONDS)
        overflow = len(self._stream_buffer) - limit
        if overflow > 0:
            del self._stream_buffer[:overflow]
        segments = segmenter.feed(pcm)
        for _segment in segments:
            self._transcribe_buffer()
        if segments:
            # The typed text supersedes any preview of the same audio.
            self._emit_partial("")
        return len(segments)

    def _maybe_preview(self, segmenter: SpeechSegmenter, due_at: float) -> bool:
        """Transcribe the unfinished utterance and show it in the overlay.

        Preview is display-only: nothing is typed. It runs after segments were
        drained, so typing keeps priority; each call costs one model inference
        (about 0.5s for a 4s window on the reference machine).
        """
        if not self.config.preview:
            return False
        if time.monotonic() < due_at:
            return False

        active = bool(getattr(segmenter, "active", False))
        buffered = float(getattr(segmenter, "buffered_seconds", 0.0))
        if not active or buffered < 0.8:
            return False

        preview_pcm = getattr(segmenter, "preview_pcm", None)
        if preview_pcm is None:
            return False
        pcm = preview_pcm(tunings_for(self.config).preview_window_seconds)
        if not pcm:
            return False

        try:
            event = self.client.deliver_sync(
                pcm,
                sample_rate=self.config.sample_rate,
                language=self.config.language,
            )
        except Exception as exc:  # noqa: BLE001 - preview is optional
            if not self._preview_error:
                self._preview_error = str(exc)
                self._log("[preview] %s" % exc)
            return True

        text = str(event.get("text") or "").strip()
        text = apply_replacements(text, self.config.replacements)
        if text and not self._stream_cancel.is_set():
            self._emit_partial(text)
        return True

    def _transcribe_buffer(self, final: bool = False) -> None:
        """Send the buffered raw audio to the core and type the transcript.

        The buffer holds contiguous PCM from the current utterance, including
        the silence that ended the last segment. Keeping it contiguous matters:
        splicing trimmed fragments together confuses the CTC model.
        """
        audio = bytes(self._stream_buffer)
        if not audio:
            return
        started = time.perf_counter()
        tunings = tunings_for(self.config)
        min_bytes = int(self.config.sample_rate * 2 * tunings.min_seconds)
        if not final and len(audio) < min_bytes:
            # The CTC model returns empty or garbled text for short clips;
            # keep collecting until more speech has arrived (or the key is
            # released, which forces a final attempt).
            self._log(
                "[asr] %.1fs collected; waiting for more speech"
                % (len(audio) / (2 * self.config.sample_rate))
            )
            return

        payload = pad_pcm16(
            agc_pcm16(
                audio,
                self.config.sample_rate,
                target_rms=tunings.agc_target_rms,
                max_gain=tunings.agc_max_gain,
                loud_enough_peak=tunings.agc_loud_peak,
            ),
            SEGMENT_PADDING_SECONDS,
            self.config.sample_rate,
        )
        event = self.client.deliver_sync(
            payload,
            sample_rate=self.config.sample_rate,
            language=self.config.language,
        )
        text = str(event.get("text") or "").strip()
        text = apply_replacements(text, self.config.replacements)
        if not text or self._stream_cancel.is_set():
            if final:
                self._stream_buffer.clear()
            else:
                self._log(
                    "[asr] %.1fs without text; waiting for the next words"
                    % (len(audio) / (2 * self.config.sample_rate))
                )
            return

        self._stream_buffer.clear()
        release_modifiers()
        injected = self._injector(text + " ", method=self.config.inject_method)
        self._stream_parts.append(text)
        elapsed = time.perf_counter() - started
        self._log("[stream] +%d chars in %.1fs: %s" % (injected, elapsed, text))

    def cancel(self) -> None:
        with self._lock:
            recorder = self._recorder
            self._recorder = None
            thread = self._stream_thread
            stop_event = self._stream_stop
            self._stream_thread = None
            self._stream_stop = None
            cancel_event = self._stream_cancel

        cancel_event.set()
        self._stream_buffer = bytearray()
        if stop_event is not None:
            stop_event.set()
        if thread is not None and thread.is_alive():
            thread.join(timeout=10.0)
        if recorder is not None:
            recorder.cancel()
        self._state("idle")
