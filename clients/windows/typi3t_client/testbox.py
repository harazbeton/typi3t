"""Interactive test dialog: see the microphone level, the transcript and typing.

The window is deliberately self-contained so a dictation problem can be split
into its parts: the level bar shows whether audio arrives, the preview line
shows what the recogniser hears, and the text box shows what would be typed.
Typing into the box is done directly by default; enable "real typing" to send
the text through SendInput exactly like a normal dictation.

It also keeps the raw audio of the last recording. "Save WAV" writes it next
to client.json so it can be inspected, and "Re-transcribe" sends the whole
recording to the core at once (the most accurate path) for comparison with
the live streaming result.
"""

from __future__ import annotations

import threading
import time
import tkinter as tk
import wave
from pathlib import Path
from tkinter import ttk

from .app import DictationApp
from .capture import CaptureError, InputDevice, MicRecorder, list_input_devices, peak_level
from .config import ClientConfig, ConfigError, config_dir, save_config
from .controller import DictationController
from .inject import inject_text
from .ipc import CoreError, VoiceClient
from .streaming import frame_rms


def _client(config: ClientConfig) -> VoiceClient:
    return VoiceClient(
        host=config.host,
        port=config.port,
        token=config.token,
        client_version="testbox",
    )


class _TeeRecorder:
    """Wrap a recorder and keep a copy of every sample it hands out."""

    def __init__(self, inner: MicRecorder) -> None:
        self._inner = inner
        self.captured = bytearray()

    def start(self) -> "_TeeRecorder":
        self._inner.start()
        return self

    def pending(self) -> bytes:
        pcm = self._inner.pending()
        if pcm:
            self.captured.extend(pcm)
        return pcm

    def discard(self) -> None:
        self._inner.discard()

    def halt(self) -> None:
        self._inner.halt()

    def stop(self) -> bytes:
        pcm = self._inner.stop()
        if pcm:
            self.captured.extend(pcm)
        return pcm

    def cancel(self) -> None:
        self._inner.cancel()

    @property
    def level(self) -> float:
        return self._inner.level

    @property
    def status(self) -> str:
        return getattr(self._inner, "status", "")

    @property
    def device(self) -> int | None:
        return getattr(self._inner, "device", None)

    @property
    def host_api(self) -> str:
        return getattr(self._inner, "host_api", "")

    @property
    def device_name(self) -> str:
        return getattr(self._inner, "device_name", "")


class TestBox:
    def __init__(self, config: ClientConfig, mode: str) -> None:
        self.config = config
        self.mode = mode
        self._closed = False
        self._real_typing = False
        self._recorder: _TeeRecorder | None = None
        self._record_started = 0.0
        self._last_seconds = 0.0
        self._listeners: list = []
        self._devices: list[InputDevice] = []
        self._device_labels: dict[str, InputDevice | None] = {}

        self.root = tk.Tk()
        self.root.title("typi3t — تست دیکته")
        self.root.geometry("680x500")
        self.root.attributes("-topmost", True)

        self.client = _client(config)
        self.app = DictationApp(
            config,
            client=self.client,
            recorder_factory=self._recorder_factory,
            injector=self._inject,
            on_state=self._on_state,
            on_partial=self._on_partial,
            log=self._log,
        )
        self.controller = DictationController(
            self.app, on_result=self._on_result, log=self._log
        )

        self._build()

    # -- ui ------------------------------------------------------------
    def _build(self) -> None:
        frame = ttk.Frame(self.root, padding=10)
        frame.pack(fill="both", expand=True)

        self.status = tk.StringVar(value="آماده")
        ttk.Label(frame, textvariable=self.status, font=("Segoe UI", 11)).pack(anchor="e")

        level_frame = ttk.Frame(frame)
        level_frame.pack(fill="x", pady=(6, 2))
        ttk.Label(level_frame, text="سطح صدا").pack(side="right")
        self.level = tk.Canvas(level_frame, height=14, bg="#e8e8e8", highlightthickness=0)
        self.level.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.level_bar = self.level.create_rectangle(0, 0, 0, 14, fill="#4caf50", width=0)

        self.info = tk.StringVar(value="—")
        ttk.Label(frame, textvariable=self.info, anchor="e", foreground="#555555").pack(
            fill="x"
        )

        self.device_info = tk.StringVar(value="میکروفن: —")
        ttk.Label(
            frame,
            textvariable=self.device_info,
            anchor="e",
            foreground="#777777",
            wraplength=640,
        ).pack(fill="x")

        mic_frame = ttk.Frame(frame)
        mic_frame.pack(fill="x", pady=(6, 0))
        ttk.Label(mic_frame, text="میکروفن").pack(side="right")
        self.device_choice = tk.StringVar(value="")
        self.device_box = ttk.Combobox(
            mic_frame,
            textvariable=self.device_choice,
            state="readonly",
            width=52,
        )
        self.device_box.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.device_box.bind("<<ComboboxSelected>>", self._on_device_selected)
        ttk.Button(mic_frame, text="به‌روزرسانی", command=self._refresh_devices).pack(
            side="left", padx=(6, 0)
        )
        ttk.Button(mic_frame, text="ذخیره", command=self._save_mic).pack(
            side="left", padx=(6, 0)
        )
        self._refresh_devices()

        self.preview = tk.StringVar(value="پیش‌نمایش: —")
        ttk.Label(
            frame,
            textvariable=self.preview,
            anchor="e",
            foreground="#555555",
            wraplength=640,
        ).pack(fill="x", pady=(2, 6))

        self.box = tk.Text(frame, height=12, wrap="word", font=("Segoe UI", 13))
        self.box.pack(fill="both", expand=True)
        self.box.focus_set()

        controls = ttk.Frame(frame)
        controls.pack(fill="x", pady=(8, 0))

        self.streaming = tk.BooleanVar(value=bool(self.config.streaming))
        ttk.Checkbutton(
            controls,
            text="تایپ حین صحبت",
            variable=self.streaming,
            command=self._apply_streaming,
        ).pack(side="right")

        self.real_typing = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            controls,
            text="تایپ واقعی (SendInput)",
            variable=self.real_typing,
            command=self._apply_real_typing,
        ).pack(side="right", padx=(0, 12))

        ttk.Button(controls, text="شروع/توقف", command=self._toggle).pack(side="left")
        ttk.Button(controls, text="پاک کردن", command=self._clear).pack(side="left", padx=(6, 0))
        ttk.Button(controls, text="رونویسی کامل دوباره", command=self._retranscribe).pack(
            side="left", padx=(6, 0)
        )
        ttk.Button(controls, text="ذخیرهٔ WAV", command=self._save_wav).pack(
            side="left", padx=(6, 0)
        )
        ttk.Button(controls, text="خروج", command=self.close).pack(side="left", padx=(6, 0))

        self.log_line = tk.StringVar(value="")
        ttk.Label(frame, textvariable=self.log_line, foreground="#777777").pack(
            fill="x", pady=(6, 0)
        )

        hint = "هات‌کی: %s  |  حالت: %s  |  برای شروع روی «شروع/توقف» بزنید" % (
            self.config.hotkey,
            self.mode,
        )
        self.status.set(hint)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(50, self._tick)

    def _apply_streaming(self) -> None:
        self.config.streaming = bool(self.streaming.get())

    def _apply_real_typing(self) -> None:
        # The injector runs on the worker thread; keep a plain flag there
        # instead of touching the Tk variable outside the main loop.
        self._real_typing = bool(self.real_typing.get())

    # -- microphone selection ------------------------------------------
    def _refresh_devices(self) -> None:
        try:
            devices = list_input_devices()
        except CaptureError as exc:
            self._log("error: %s" % exc)
            return

        self._devices = devices
        labels = ["پیش‌فرض سیستم (خودکار)"]
        mapping: dict[str, InputDevice | None] = {labels[0]: None}
        for device in devices:
            label = "[%d] %s (%s)" % (device.index, device.name, device.host_api or "?")
            labels.append(label)
            mapping[label] = device
        self._device_labels = mapping
        self.device_box["values"] = labels

        current = labels[0]
        if self.config.device is not None:
            for label, device in mapping.items():
                if device is not None and device.index == self.config.device:
                    current = label
                    break
        self.device_choice.set(current)
        self._update_mic_label()

    def _on_device_selected(self, _event=None) -> None:
        device = self._device_labels.get(self.device_choice.get())
        if device is None:
            self.config.device = None
            self.config.device_key = None
            self._log("میکروفن: پیش‌فرض سیستم")
        else:
            self.config.device = device.index
            self.config.device_key = device.key
            self._log("میکروفن: %s" % device.key)
        self._update_mic_label()

    def _update_mic_label(self) -> None:
        if self.config.device is None:
            self.device_info.set("میکروفن: پیش‌فرض سیستم (خودکار)")
            return
        match = next(
            (device for device in self._devices if device.index == self.config.device),
            None,
        )
        if match is None:
            self.device_info.set("میکروفن: #%s" % self.config.device)
            return
        self.device_info.set(
            "میکروفن: %s [%s] #%d"
            % (match.name, match.host_api or "?", match.index)
        )

    def _save_mic(self) -> None:
        try:
            path = save_config(self.config)
        except ConfigError as exc:
            self._log("error: %s" % exc)
            return
        self._log("تنظیمات ذخیره شد: %s" % path)

    # -- recording ------------------------------------------------------
    def _recorder_factory(self, index: int | None = None) -> _TeeRecorder:
        inner = MicRecorder(
            sample_rate=self.config.sample_rate,
            device=index,
            max_seconds=self.config.max_seconds,
            prefer_wasapi=self.config.prefer_wasapi,
        )
        self._recorder = _TeeRecorder(inner)
        return self._recorder

    # -- callbacks ------------------------------------------------------
    def _ui(self, fn) -> None:
        if self._closed:
            return
        try:
            self.root.after(0, fn)
        except RuntimeError:
            pass

    def _log(self, message: str) -> None:
        print(message, flush=True)

        def update() -> None:
            self.log_line.set(message)

        self._ui(update)

    def _on_state(self, state: str) -> None:
        names = {
            "idle": "آماده",
            "recording": "در حال ضبط",
            "processing": "در حال رونویسی",
        }

        def update() -> None:
            self.status.set(names.get(state, state))
            if state == "recording":
                self._record_started = time.monotonic()
                if self._recorder is not None:
                    self._recorder.captured.clear()
                recorder = self._recorder
                if recorder is not None:
                    self.device_info.set(
                        "میکروفن: %s [%s] #%s"
                        % (
                            recorder.device_name or "?",
                            recorder.host_api or "?",
                            recorder.device,
                        )
                    )

        self._ui(update)

    def _on_partial(self, text: str) -> None:
        value = text or "—"

        def update() -> None:
            self.preview.set("پیش‌نمایش: %s" % value)

        self._ui(update)

    def _on_result(self, status: str, text: str) -> None:
        def update() -> None:
            if text:
                self.preview.set("آخرین رونویسی: %s" % text)
            self._last_seconds = (
                len(self._recorder.captured) / (2 * self.config.sample_rate)
                if self._recorder is not None
                else 0.0
            )

        self._ui(update)

        # Keep the take for diagnosis: level statistics in the log and the
        # audio on disk are the only way to tell a microphone problem from a
        # recognition problem.
        pcm = self._captured_pcm()
        if not pcm:
            return
        target = self._save_pcm(pcm)
        if target is not None:
            peak, floor, speech = self._stats(pcm)
            self._log(
                "[rec] saved %.1fs -> %s (peak %.3f, floor %.4f, speech rms %.4f)"
                % (len(pcm) / (2 * self.config.sample_rate), target, peak, floor, speech)
            )

    def _stats(self, pcm: bytes) -> tuple[float, float, float]:
        rate = self.config.sample_rate
        frame_bytes = max(2, int(rate * 0.02) * 2)
        levels = [
            frame_rms(pcm[index : index + frame_bytes])
            for index in range(0, len(pcm) - frame_bytes + 1, frame_bytes)
        ]
        if not levels:
            return peak_level(pcm), 0.0, 0.0
        ordered = sorted(levels)
        floor = ordered[max(0, int(0.1 * (len(ordered) - 1)))]
        speech = [value for value in levels if value >= max(floor * 1.8, 0.0035)]
        if speech:
            speech_rms = (sum(value * value for value in speech) / len(speech)) ** 0.5
        else:
            speech_rms = 0.0
        return peak_level(pcm), floor, speech_rms

    def _inject(self, text: str, method: str = "sendinput") -> int:
        if self._real_typing:
            return inject_text(text, method=method)
        self._append(text)
        return len(text)

    def _append(self, text: str) -> None:
        def update() -> None:
            self.box.insert("end", text)
            self.box.see("end")

        self._ui(update)

    # -- actions --------------------------------------------------------
    def _clear(self) -> None:
        self.box.delete("1.0", "end")
        self.preview.set("پیش‌نمایش: —")

    def _toggle(self) -> None:
        self.controller.request_toggle()

    def _captured_pcm(self) -> bytes:
        if self._recorder is None:
            return b""
        return bytes(self._recorder.captured)

    def _save_pcm(self, pcm: bytes):
        target: Path = config_dir() / "last-recording.wav"
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(target), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(self.config.sample_rate)
                handle.writeframes(pcm)
        except OSError as exc:
            self._log("error: %s" % exc)
            return None
        return target

    def _save_wav(self) -> None:
        pcm = self._captured_pcm()
        if not pcm:
            self.log_line.set("هنوز صدایی ضبط نشده است")
            return
        target = self._save_pcm(pcm)
        if target is not None:
            self.log_line.set(
                "ذخیره شد: %s (%.1f ثانیه)"
                % (target, len(pcm) / (2 * self.config.sample_rate))
            )

    def _retranscribe(self) -> None:
        pcm = self._captured_pcm()
        if not pcm:
            self.log_line.set("هنوز صدایی ضبط نشده است")
            return
        seconds = len(pcm) / (2 * self.config.sample_rate)
        self.log_line.set("رونویسی کامل %.1f ثانیه صدا..." % seconds)
        self.status.set("در حال رونویسی کامل")

        def worker() -> None:
            started = time.perf_counter()
            try:
                event = self.client.deliver_sync(
                    pcm,
                    sample_rate=self.config.sample_rate,
                    language=self.config.language,
                )
            except CoreError as exc:
                self._log("core: %s" % exc)
                return
            text = str(event.get("text") or "").strip()
            elapsed = time.perf_counter() - started
            if not text:
                self._log("رونویسی کامل: خالی (%.1fs)" % elapsed)
                return
            self._append(text + " ")
            self._log(
                "[full] %d chars in %.1fs: %s" % (len(text), elapsed, text)
            )

        threading.Thread(target=worker, name="typi3t-testbox-full", daemon=True).start()

    def _tick(self) -> None:
        if self._closed:
            return
        value = max(0.0, min(1.0, float(self.app.level)))
        width = int(self.level.winfo_width() * min(1.0, value * 4.0))
        self.level.coords(self.level_bar, 0, 0, width, 14)

        pcm = self._captured_pcm()
        if self.app.recording and self._record_started:
            seconds = time.monotonic() - self._record_started
        else:
            seconds = len(pcm) / (2 * self.config.sample_rate) if pcm else 0.0
        peak = peak_level(pcm[-16000:]) if pcm else 0.0
        hint = ""
        if self.app.recording and seconds > 1.5 and peak < self.config.stream_threshold:
            hint = "  |  صدا کم است: نزدیک‌تر به میکروفن صحبت کنید"
        self.info.set(
            "ضبط: %.1f ثانیه | اوج صدا: %.3f | آستانه: %.3f%s"
            % (seconds, peak, self.config.stream_threshold, hint)
        )
        self.root.after(50, self._tick)

    # -- lifecycle ------------------------------------------------------
    def _listen(self) -> None:
        from .hotkey import HotkeyError, HotkeyListener, KeyboardHookListener

        if self.mode == "push-to-talk":
            listener = KeyboardHookListener(
                self.config.hotkey,
                on_press=self.controller.request_start,
                on_release=self.controller.request_stop,
            )
        else:
            listener = HotkeyListener(self.config.hotkey, self.controller.request_toggle)
        try:
            listener.start()
        except HotkeyError as exc:
            self._log("error: %s" % exc)
            return
        self._listeners.append(listener)

    def run(self) -> int:
        try:
            hello = self.client.handshake_sync()
        except CoreError as exc:
            self.status.set("هسته در دسترس نیست: %s" % exc)
        else:
            self._log("core: %s" % ((hello.get("server") or {}).get("version"),))
            self.controller.start()
            self._listen()
        try:
            self.root.mainloop()
        finally:
            self.close()
        return 0

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for listener in getattr(self, "_listeners", []):
            try:
                listener.stop()
            except Exception:  # noqa: BLE001 - shutting down
                pass
        try:
            self.controller.shutdown()
        except Exception:  # noqa: BLE001 - shutting down
            pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def run_testbox(config: ClientConfig, mode: str) -> int:
    """Open the dialog and return the process exit code."""
    return TestBox(config, mode).run()
