"""Record what the speakers play (WASAPI loopback) as 16 kHz mono PCM16.

For an online class or a meeting the teacher's voice reaches the machine as
system audio, which is already clean: no room, no other people. Windows
exposes that stream as a "loopback" microphone behind WASAPI; the ``soundcard``
package wraps it without any C code of ours.

The recorder mimics :class:`~typi3t_client.capture.MicRecorder` so the app does
not care where the audio comes from.
"""

from __future__ import annotations

import threading
import time

from .capture import CaptureError, PcmBuffer, peak_level

DEFAULT_BLOCK_MS = 20
LOOPBACK_CHANNELS = 2


def _soundcard():
    try:
        import soundcard
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise CaptureError(
            "soundcard is not installed; run: pip install -e clients/windows"
        ) from exc
    return soundcard


def list_loopback_devices() -> list[str]:
    """Names of the speakers that can be recorded (empty when unsupported)."""
    try:
        soundcard = _soundcard()
        return [
            str(item.name)
            for item in soundcard.all_microphones(include_loopback=True)
            if getattr(item, "isloopback", False)
        ]
    except CaptureError:
        raise
    except Exception as exc:  # noqa: BLE001 - WASAPI failures vary
        raise CaptureError("cannot list loopback devices: %s" % exc) from exc


def find_loopback(name: str | None):
    """Return a loopback microphone: the named one, else the default speaker."""
    soundcard = _soundcard()
    try:
        loopbacks = [
            item
            for item in soundcard.all_microphones(include_loopback=True)
            if getattr(item, "isloopback", False)
        ]
    except Exception as exc:  # noqa: BLE001
        raise CaptureError("cannot list loopback devices: %s" % exc) from exc

    if not loopbacks:
        raise CaptureError(
            "no loopback device found; is an output device connected?"
        )

    wanted = (name or "").strip().casefold()
    if wanted:
        for item in loopbacks:
            if wanted in str(item.name).casefold():
                return item

    try:
        speaker = soundcard.default_speaker()
        speaker_name = str(speaker.name).casefold()
    except Exception:  # noqa: BLE001 - no default speaker is not fatal
        speaker_name = ""

    for item in loopbacks:
        if speaker_name and str(item.name).casefold() == speaker_name:
            return item
    return loopbacks[0]


def float_frames_to_pcm16(frames, channels: int = LOOPBACK_CHANNELS) -> bytes:
    """Downmix float frames in [-1, 1] to mono 16-bit PCM bytes."""
    try:
        import numpy as np
    except ImportError as exc:  # pragma: no cover - soundcard needs numpy
        raise CaptureError("numpy is required for system audio capture") from exc

    data = np.asarray(frames, dtype=np.float32)
    if data.ndim == 1:
        data = data[:, None]
    if data.size == 0:
        return b""
    if data.ndim != 2:
        raise CaptureError("unexpected loopback buffer shape: %r" % (data.shape,))

    if data.shape[1] > 1 and channels > 1:
        data = data.mean(axis=1)
    else:
        data = data[:, 0]

    return (np.clip(data, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


class SystemAudioRecorder:
    """Collect speaker audio in memory until :meth:`stop`."""

    def __init__(
        self,
        sample_rate: int = 16000,
        device: str | None = None,
        max_seconds: float = 120.0,
        block_ms: int = DEFAULT_BLOCK_MS,
    ) -> None:
        if sample_rate <= 0:
            raise CaptureError("sample_rate must be positive")
        if max_seconds <= 0:
            raise CaptureError("max_seconds must be positive")
        if block_ms <= 0:
            raise CaptureError("block_ms must be positive")

        self.sample_rate = int(sample_rate)
        self.device = device
        self.max_frames = int(self.sample_rate * max_seconds)
        self.block_frames = max(1, int(self.sample_rate * block_ms / 1000))

        self._buffer = PcmBuffer()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._frames = 0
        self._level = 0.0
        self._status = ""
        self._overflowed = False
        self._recording = False
        self._error = ""
        self._device_name = ""

    # -- MicRecorder-compatible surface ---------------------------------

    @property
    def recording(self) -> bool:
        return self._recording

    @property
    def level(self) -> float:
        return self._level

    @property
    def status(self) -> str:
        return self._status

    @property
    def overflowed(self) -> bool:
        return self._overflowed

    @property
    def channels(self) -> int:
        return 1

    @property
    def duration_seconds(self) -> float:
        return self._frames / self.sample_rate if self.sample_rate else 0.0

    @property
    def device_name(self) -> str:
        return self._device_name

    @property
    def host_api(self) -> str:
        return "WASAPI loopback"

    def pending(self) -> bytes:
        return self._buffer.pending()

    def discard(self) -> None:
        self._buffer.discard()

    # -- lifecycle ------------------------------------------------------

    def start(self) -> "SystemAudioRecorder":
        if self._thread is not None and self._thread.is_alive():
            raise CaptureError("recorder is already running")

        self._buffer.clear()
        self._frames = 0
        self._level = 0.0
        self._status = ""
        self._overflowed = False
        self._recording = False
        self._error = ""
        self._device_name = ""
        self._stop.clear()
        self._ready.clear()

        self._thread = threading.Thread(
            target=self._run, name="typi3t-loopback", daemon=True
        )
        self._thread.start()

        # Surface a missing device or a closed endpoint immediately instead of
        # recording silence for the whole dictation.
        if not self._ready.wait(4.0):
            self._error = self._error or "loopback did not start in time"
            self._shutdown()
            raise CaptureError(self._error)
        if self._error:
            self._shutdown()
            raise CaptureError(self._error)
        return self

    def _run(self) -> None:
        try:
            soundcard = _soundcard()
            speaker = find_loopback(self.device)
            self._device_name = str(speaker.name)
            with speaker.recorder(
                samplerate=self.sample_rate,
                channels=LOOPBACK_CHANNELS,
                blocksize=self.block_frames,
            ) as recorder:
                self._recording = True
                self._ready.set()
                while not self._stop.is_set():
                    frames = recorder.record(numframes=self.block_frames)
                    data = float_frames_to_pcm16(frames, LOOPBACK_CHANNELS)
                    if not data:
                        continue
                    take = len(data) // 2
                    if self._frames >= self.max_frames:
                        self._overflowed = True
                        break
                    if self._frames + take > self.max_frames:
                        take = self.max_frames - self._frames
                        data = data[: take * 2]
                        self._overflowed = True
                    self._buffer.extend(data)
                    self._frames += take
                    self._level = peak_level(data[-2048:])
                    if self._overflowed:
                        break
        except Exception as exc:  # noqa: BLE001 - WASAPI errors vary
            self._error = str(exc)
        finally:
            self._recording = False
            self._ready.set()

    def _shutdown(self) -> None:
        self._stop.set()
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=3.0)
        self._recording = False

    def stop(self) -> bytes:
        if self._thread is None:
            raise CaptureError("recorder is not running")
        self._shutdown()
        return self._buffer.take()

    def halt(self) -> None:
        """Stop recording but keep the buffered audio for :meth:`pending`."""
        if self._thread is None:
            raise CaptureError("recorder is not running")
        self._shutdown()

    def cancel(self) -> None:
        self._shutdown()
        self._buffer.clear()
        self._frames = 0


def probe_loopback(seconds: float = 1.0, sample_rate: int = 16000) -> float:
    """Record the speakers for a moment and return the peak level (0..1)."""
    recorder = SystemAudioRecorder(
        sample_rate=sample_rate,
        max_seconds=max(1.0, seconds * 2.0),
    )
    recorder.start()
    try:
        time.sleep(max(0.05, seconds))
        pcm = recorder.pending()
    finally:
        recorder.cancel()
    return peak_level(pcm)
