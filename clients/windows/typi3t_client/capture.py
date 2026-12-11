"""Microphone capture to 16 kHz mono PCM16."""

from __future__ import annotations

import os
import threading
import time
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
    host_api: str = ""

    @property
    def key(self) -> str:
        """Stable identifier that survives index changes between boots."""
        if self.host_api:
            return "%s [%s]" % (self.name, self.host_api)
        return self.name

    def as_dict(self) -> dict:
        return {
            "index": self.index,
            "name": self.name,
            "channels": self.channels,
            "default_rate": self.default_rate,
            "host_api": self.host_api,
            "key": self.key,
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
        host_apis = sd.query_hostapis()
    except Exception as exc:  # noqa: BLE001 - PortAudio errors vary by platform
        raise CaptureError("cannot query audio devices: %s" % exc) from exc

    devices: list[InputDevice] = []
    for index, item in enumerate(raw):
        channels = int(item.get("max_input_channels", 0))
        if channels < 1:
            continue
        host_index = int(item.get("hostapi", -1))
        host_name = ""
        if 0 <= host_index < len(host_apis):
            host_name = str(host_apis[host_index].get("name", ""))
        devices.append(
            InputDevice(
                index=index,
                name=str(item.get("name", "")),
                channels=channels,
                default_rate=float(item.get("default_samplerate", 0.0)),
                host_api=host_name,
            )
        )
    return devices


def find_device(
    index: int | None = None,
    key: str | None = None,
    devices: list[InputDevice] | None = None,
) -> InputDevice | None:
    """Find a device by its stable key first, then by raw index."""
    available = devices if devices is not None else list_input_devices()
    if key:
        for device in available:
            if device.key == key:
                return device
    if index is not None:
        for device in available:
            if device.index == index:
                return device
    return None


def device_chain(
    index: int | None = None,
    key: str | None = None,
    devices: list[InputDevice] | None = None,
) -> list[int | None]:
    """Try the pinned microphone, its other host APIs, then the default.

    The same physical microphone is often exposed once per host API (MME,
    WASAPI, WDM-KS, DirectSound); some of those paths refuse to open. A
    failure on one path must not take dictation down.
    """
    available = devices if devices is not None else list_input_devices()
    wanted = find_device(index, key, available)

    chain: list[int | None] = []
    if wanted is not None:
        chain.append(wanted.index)
        chain.extend(
            device.index
            for device in available
            if device.name == wanted.name and device.index != wanted.index
        )
    chain.append(None)

    unique: list[int | None] = []
    for item in chain:
        if item not in unique:
            unique.append(item)
    return unique


def host_api_name(device: int | None = None) -> str:
    """Name of the host API behind a device (empty when unknown)."""
    sd = _sounddevice()
    try:
        info = sd.query_devices(device)
        return str(sd.query_hostapis(int(info["hostapi"])).get("name", ""))
    except Exception:  # noqa: BLE001 - query failures must not break capture
        return ""


def default_wasapi_input() -> int | None:
    """Index of the default input device on the WASAPI host API.

    Windows applies the shared-mode audio engine on that path, which is the
    same route browsers use; MME (PortAudio's default) is a legacy path that
    often delivers quieter, noisier audio.
    """
    if os.name != "nt":
        return None
    sd = _sounddevice()
    try:
        host_apis = sd.query_hostapis()
    except Exception:  # noqa: BLE001
        return None
    for hostapi in host_apis:
        if "wasapi" not in str(hostapi.get("name", "")).lower():
            continue
        index = hostapi.get("default_input_device")
        try:
            index = int(index)
        except (TypeError, ValueError):
            continue
        if index >= 0:
            return index
    return None


def probe_device(index: int, seconds: float = 0.35, sample_rate: int = 16000) -> float:
    """Open a device briefly and return the peak level of the last moments."""
    recorder = MicRecorder(
        sample_rate=sample_rate,
        device=index,
        max_seconds=max(1.0, seconds * 2.0),
    )
    recorder.start()
    try:
        time.sleep(max(0.05, seconds))
        pcm = recorder.pending()
    finally:
        recorder.cancel()

    tail_bytes = int(sample_rate * 2 * 0.2)
    return peak_level(pcm[-tail_bytes:] if tail_bytes else pcm)


def detect_best_device(
    devices: list[InputDevice] | None = None,
    seconds: float = 0.35,
) -> InputDevice | None:
    """Probe every microphone and return the one with the strongest signal."""
    available = devices if devices is not None else list_input_devices()
    best: InputDevice | None = None
    best_level = -1.0
    for device in available:
        try:
            level = probe_device(device.index, seconds=seconds)
        except CaptureError:
            continue
        if level > best_level:
            best = device
            best_level = level
    return best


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


def downmix_to_mono(indata, channels: int) -> bytes:
    """Return mono PCM16 bytes from an interleaved input buffer.

    Some Windows drivers (the Conexant SmartAudio in shared mode is one)
    deliver twice the requested sample rate when a stream is opened as mono.
    That makes a 1 kHz tone arrive as 500 Hz and speech plays back at half
    speed, which the recogniser cannot read. Opening the device in its native
    stereo format and averaging here keeps the rate correct; it is the same
    thing the browser does.
    """
    raw = bytes(memoryview(indata))
    if channels <= 1:
        return raw

    frame_bytes = 2 * channels
    if len(raw) % frame_bytes:
        raw = raw[: len(raw) - len(raw) % frame_bytes]
    values = memoryview(raw).cast("h")

    if channels == 2:
        left = values[0::2]
        right = values[1::2]
        out = bytearray(len(left) * 2)
        mixed = memoryview(out).cast("h")
        for index in range(len(left)):
            mixed[index] = (left[index] + right[index]) // 2
        return bytes(out)

    frames = len(values) // channels
    out = bytearray(frames * 2)
    mixed = memoryview(out).cast("h")
    for frame in range(frames):
        base = frame * channels
        total = 0
        for channel in range(channels):
            total += values[base + channel]
        mixed[frame] = total // channels
    return bytes(out)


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
        prefer_wasapi: bool = True,
    ) -> None:
        if sample_rate <= 0:
            raise CaptureError("sample_rate must be positive")
        if max_seconds <= 0:
            raise CaptureError("max_seconds must be positive")
        if block_ms <= 0:
            raise CaptureError("block_ms must be positive")

        self.sample_rate = int(sample_rate)
        self.device = device
        self.prefer_wasapi = bool(prefer_wasapi)
        self.max_frames = int(self.sample_rate * max_seconds)
        self.block_frames = max(1, int(self.sample_rate * block_ms / 1000))

        self._stream = None
        self._buffer = PcmBuffer()
        self._frames = 0
        self._channels = 1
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

    @property
    def host_api(self) -> str:
        """Host API of the microphone that is actually open (diagnostics)."""
        return host_api_name(self.device)

    @property
    def device_name(self) -> str:
        """Name of the microphone that is actually open (diagnostics)."""
        if self.device is None:
            return ""
        try:
            sd = _sounddevice()
            return str(sd.query_devices(self.device).get("name", ""))
        except Exception:  # noqa: BLE001 - diagnostics must not fail
            return ""

    def start(self) -> "MicRecorder":
        if self._recording:
            raise CaptureError("recorder is already running")

        sd = _sounddevice()
        self._buffer.clear()
        self._frames = 0
        self._overflowed = False
        self._status = ""
        self._level = 0.0

        def callback_for(channels: int):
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
                data = downmix_to_mono(indata, channels)
                if take < int(frames):
                    data = data[: take * 2]
                    self._overflowed = True
                self._buffer.extend(data)
                self._frames += take
                self._level = peak_level(data[-2048:])

            return callback

        device = self.device
        extra_settings = None
        if self.prefer_wasapi:
            if device is None:
                wasapi_default = default_wasapi_input()
                if wasapi_default is not None:
                    device = wasapi_default
            if "wasapi" in host_api_name(device).lower():
                try:
                    extra_settings = sd.WasapiSettings(auto_convert=True)
                except Exception:  # noqa: BLE001 - older PortAudio builds
                    extra_settings = None
        # Remember the device actually opened (WASAPI may replace the default),
        # so the retry path and the diagnostics refer to the same microphone.
        self.device = device

        # Prefer the device's native stereo format: on some shared-mode Windows
        # drivers opening a mono stream yields a doubled sample rate (a 1 kHz
        # tone arrives as 500 Hz), which makes every transcript useless. Mono is
        # only the last resort for genuinely single-channel microphones.
        attempts: list[tuple[object, int]] = []
        if extra_settings is not None:
            attempts.extend([(extra_settings, 2), (extra_settings, 1)])
        attempts.extend([(None, 2), (None, 1)])

        last_error: Exception | None = None
        for settings, channels in attempts:
            try:
                stream = sd.InputStream(
                    samplerate=self.sample_rate,
                    channels=channels,
                    dtype="int16",
                    blocksize=self.block_frames,
                    device=device,
                    extra_settings=settings,
                    callback=callback_for(channels),
                )
            except Exception as exc:  # noqa: BLE001 - PortAudio errors vary by platform
                last_error = exc
                continue
            try:
                stream.start()
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                try:
                    stream.close()
                except Exception:  # noqa: BLE001
                    pass
                continue
            self._stream = stream
            self._channels = channels
            self._recording = True
            return self

        self._recording = False
        self._stream = None
        raise CaptureError("cannot start the microphone: %s" % last_error)

    @property
    def channels(self) -> int:
        """Channel count of the stream that was actually opened."""
        return self._channels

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
