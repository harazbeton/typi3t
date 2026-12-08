"""WAV loading and conversion to 16 kHz mono PCM16."""

from __future__ import annotations

import sys
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path

TARGET_SAMPLE_RATE = 16000


class WavError(ValueError):
    """Raised when a WAV file cannot be used."""


@dataclass(frozen=True)
class AudioClip:
    """Mono 16-bit PCM audio."""

    pcm: bytes
    sample_rate: int = TARGET_SAMPLE_RATE
    channels: int = 1

    @property
    def duration_ms(self) -> int:
        if not self.pcm or self.sample_rate <= 0 or self.channels <= 0:
            return 0
        seconds = len(self.pcm) / (2 * self.channels * self.sample_rate)
        return int(round(seconds * 1000))


def load_wav(path: str | Path, target_rate: int = TARGET_SAMPLE_RATE) -> AudioClip:
    """Load a PCM WAV file and return 16-bit mono audio at ``target_rate``."""
    try:
        with wave.open(str(path), "rb") as wav:
            channels = wav.getnchannels()
            width = wav.getsampwidth()
            rate = wav.getframerate()
            raw = wav.readframes(wav.getnframes())
    except (wave.Error, EOFError) as exc:
        raise WavError("cannot read WAV file: %s" % exc) from exc

    if channels < 1 or width < 1 or rate <= 0:
        raise WavError("invalid WAV parameters")

    samples = _to_int16(raw, width)
    if channels > 1:
        samples = _downmix(samples, channels)
    if rate != target_rate:
        samples = _resample_linear(samples, rate, target_rate)

    return AudioClip(pcm=_to_bytes(samples), sample_rate=target_rate, channels=1)


def write_wav(
    path: str | Path,
    pcm: bytes,
    rate: int = TARGET_SAMPLE_RATE,
    channels: int = 1,
) -> None:
    """Write mono/stereo 16-bit PCM to a WAV file (used by tests and tools)."""
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm)


def _to_int16(raw: bytes, width: int) -> array:
    if width == 1:
        return array("h", ((value - 128) << 8 for value in raw))

    if width == 2:
        samples = array("h")
        samples.frombytes(raw[: len(raw) - (len(raw) % 2)])
        if sys.byteorder == "big":
            samples.byteswap()
        return samples

    if width == 3:
        samples = array("h")
        for index in range(0, len(raw) - 2, 3):
            value = int.from_bytes(raw[index : index + 3], "little", signed=True)
            samples.append(value >> 8)
        return samples

    if width == 4:
        samples = array("h")
        for index in range(0, len(raw) - 3, 4):
            value = int.from_bytes(raw[index : index + 4], "little", signed=True)
            samples.append(value >> 16)
        return samples

    raise WavError("unsupported sample width: %d bytes" % width)


def _to_bytes(samples: array) -> bytes:
    if sys.byteorder == "big":
        copy = array("h", samples)
        copy.byteswap()
        return copy.tobytes()
    return samples.tobytes()


def _downmix(samples: array, channels: int) -> array:
    frame_count = len(samples) // channels
    mono = array("h", bytes(2 * frame_count))
    for frame in range(frame_count):
        start = frame * channels
        total = 0
        for channel in range(channels):
            total += samples[start + channel]
        mono[frame] = int(total / channels)
    return mono


def _resample_linear(samples: array, source_rate: int, target_rate: int) -> array:
    if source_rate <= 0 or target_rate <= 0:
        raise WavError("sample rate must be positive")
    if source_rate == target_rate or not samples:
        return samples

    ratio = target_rate / source_rate
    output_length = max(1, int(round(len(samples) * ratio)))
    output = array("h", bytes(2 * output_length))
    last = len(samples) - 1

    for index in range(output_length):
        position = index / ratio
        left = int(position)
        if left >= last:
            output[index] = samples[last]
            continue
        fraction = position - left
        output[index] = int(
            samples[left] * (1.0 - fraction) + samples[left + 1] * fraction
        )

    return output
