"""Microphone capture to 16 kHz mono PCM16."""

from __future__ import annotations

import threading
from dataclasses import dataclass


class CaptureError(RuntimeError):
    """Raised when the microphone cannot be used."""


class PcmBuffer:
    """Thread-safe append/read buffer for PCM16 bytes."""

    def __init__(self, compact_bytes: int = 1 << 20) -> None:
        self._data = bytearray()
        self._read = 0
        self._lock = threading.Lock()
        self._compact_bytes = max(4096, int(compact_bytes))

    def extend(self, pcm: bytes) -> None:
        with self._lock:
            self._data.extend(pcm)

    def pending(self) -> bytes:
        """Bytes appended since the last :meth:`discard`/``take``."""
        with self._lock:
            return bytes(self._data[self._read :])

    def discard(self) -> None:
        """Drop the bytes returned by the last :meth:`pending` call."""
        with self._lock:
            self._read = len(self._data)
            if self._read >= self._compact_bytes:
                del self._data[: self._read]
                self._read = 0

    def take(self) -> bytes:
        """Return every remaining byte and empty the buffer."""
        with self._lock:
            out = bytes(self._data[self._read :])
            self._data.clear()
            self._read = 0
            return out

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self._read = 0

    def __len__(self) -> int:
        with self._lock:
            return len(self._data) - self._read


@dataclass(frozen=True)
class InputDevice:
    index: int
    name: str
    channels: int
    default_rate: float

    def as_dict(self) -> dict:
        return {
            "index": self.index,
            "name": self.name,
            "channels": self.channels,
            "default_rate": self.default_rate,
        }


def _sounddevice():
    try:
        import sounddevice
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise CaptureError(
            "sounddevice is not installed; run: pip install -e clients/windows"
        ) from exc
    return sounddevice


def list_input_devices() -> list[InputDevice]:
    """List microphones visible to PortAudio."""
    sd = _sounddevice()
    try:
        raw = sd.query_devices()
    except Exception as exc:  # noqa: BLE001 - PortAudio errors vary by platform
        raise CaptureError("cannot query audio devices: %s" % exc) from exc

    devices: list[InputDevice] = []
    for index, item in enumerate(raw):
        channels = int(item.get("max_input_channels", 0))
        if channels < 1:
            continue
        devices.append(
            InputDevice(
                index=index,
                name=str(item.get("name", "")),
                channels=channels,
                default_rate=float(item.get("default_samplerate", 0.0)),
            )
        )
    return devices


def default_input_device() -> InputDevice | None:
    sd = _sounddevice()
    try:
        default = sd.default.device
    except Exception:  # noqa: BLE001 - not every backend exposes defaults
        return None

    index = None
    if isinstance(default, (list, tuple)) and default:
        index = default[0]
    elif isinstance(default, int):
        index = default

    if index is None or index < 0:
        return None

    for device in list_input_devices():
        if device.index == index:
            return device
    return None


def peak_level(pcm: bytes) -> float:
    """Return the peak amplitude of PCM16 audio as a 0..1 value."""
    if not pcm:
        return 0.0
    samples = memoryview(pcm)
    if samples.nbytes % 2:
        samples = samples[: samples.nbytes - 1]
    values = samples.cast("h")
    count = len(values)
    if not count:
        return 0.0

    step = max(1, count // 512)
    peak = 0
    for index in range(0, count, step):
        value = values[index]
        magnitude = -value if value < 0 else value
        if magnitude > peak:
            peak = magnitude
    return peak / 32768.0


class MicRecorder:
    """Collect microphone audio in memory until :meth:`stop`."""

    def __init__(
        self,
        sample_rate: int = 16000,
        device: int | None = None,
        max_seconds: float = 120.0,
        block_ms: int = 20,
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

        self._stream = None
        self._buffer = PcmBuffer()
        self._frames = 0
        self._recording = False
        self._overflowed = False
        self._status = ""
        self._level = 0.0

    @property
    def recording(self) -> bool:
        return self._recording

    @property
    def level(self) -> float:
        """Latest input level as a 0..1 value (updated by the audio callback)."""
        return self._level

    def pending(self) -> bytes:
        """Audio captured since the previous :meth:`discard` call."""
        return self._buffer.pending()

    def discard(self) -> None:
        """Drop the audio already handed out by :meth:`pending`."""
        self._buffer.discard()

    @property
    def duration_seconds(self) -> float:
        return self._frames / self.sample_rate if self.sample_rate else 0.0

    @property
    def overflowed(self) -> bool:
        return self._overflowed

    @property
    def status(self) -> str:
        return self._status

    def start(self) -> "MicRecorder":
        if self._recording:
            raise CaptureError("recorder is already running")

        sd = _sounddevice()
        self._buffer.clear()
        self._frames = 0
        self._overflowed = False
        self._status = ""
        self._level = 0.0

        def callback(indata, frames, _time_info, status) -> None:
            if status:
                self._status = str(status)
            if not self._recording:
                return
            if self._frames >= self.max_frames:
                self._overflowed = True
                return
            take = min(int(frames), self.max_frames - self._frames)
            if take <= 0:
                self._overflowed = True
                return
            data = bytes(memoryview(indata)) if not isinstance(indata, bytes) else indata
            if take < int(frames):
                data = data[: take * 2]
                self._overflowed = True
            self._buffer.extend(data)
            self._frames += take
            self._level = peak_level(data[-2048:])

        try:
            self._stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="int16",
                blocksize=self.block_frames,
                device=self.device,
                callback=callback,
            )
            self._recording = True
            self._stream.start()
        except Exception as exc:  # noqa: BLE001 - PortAudio errors vary by platform
            self._recording = False
            self._stream = None
            raise CaptureError("cannot start the microphone: %s" % exc) from exc

        return self

    def _close_stream(self) -> None:
        self._recording = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            finally:
                self._stream = None

    def stop(self) -> bytes:
        if self._stream is None:
            raise CaptureError("recorder is not running")
        self._close_stream()
        return self._buffer.take()

    def halt(self) -> None:
        """Stop the microphone but keep buffered audio for :meth:`pending`."""
        if self._stream is None:
            raise CaptureError("recorder is not running")
        self._close_stream()

    def cancel(self) -> None:
        self._recording = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            finally:
                self._stream = None
        self._buffer.clear()
        self._frames = 0
