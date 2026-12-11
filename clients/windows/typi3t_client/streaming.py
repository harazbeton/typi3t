"""Split live microphone audio into speech segments.

The offline Shenava CTC model cannot emit word-by-word partials, so the client
cuts audio into self-contained utterances while the user speaks: a segment is
flushed after a short silence (or after ``max_seconds`` of continuous speech).
Each segment is transcribed and typed immediately; releasing the hotkey only
flushes the final tail.
"""

from __future__ import annotations

from dataclasses import dataclass


def frame_rms(pcm: bytes) -> float:
    """Return the root-mean-square amplitude of PCM16 audio as a 0..1 value."""
    if not pcm:
        return 0.0
    view = memoryview(pcm)
    if view.nbytes % 2:
        view = view[: view.nbytes - 1]
    values = view.cast("h")
    count = len(values)
    if not count:
        return 0.0
    total = 0
    for value in values:
        total += value * value
    return (total / count) ** 0.5 / 32768.0


def normalize_pcm16(pcm: bytes, target_peak: float = 0.6, max_gain: float = 4.0) -> bytes:
    """Raise the level of quiet audio before it reaches the recogniser.

    Laptop microphones often deliver speech at -30 dBFS, and the CTC model
    returns empty text for those fragments. Loud audio is returned unchanged.
    """
    if not pcm or target_peak <= 0 or max_gain <= 1.0:
        return pcm
    view = memoryview(pcm)
    if view.nbytes % 2:
        view = view[: view.nbytes - 1]
    values = view.cast("h")
    if not values:
        return pcm

    peak = 0
    for value in values:
        magnitude = -value if value < 0 else value
        if magnitude > peak:
            peak = magnitude
    if peak == 0:
        return pcm

    gain = (min(1.0, target_peak) * 32767.0) / peak
    gain = min(gain, max_gain)
    if gain <= 1.05:
        return pcm

    scaled = bytearray(pcm)
    out = memoryview(scaled).cast("h")
    for index, value in enumerate(values):
        result = int(value * gain)
        if result > 32767:
            result = 32767
        elif result < -32768:
            result = -32768
        out[index] = result
    return bytes(scaled)


def pad_pcm16(pcm: bytes, seconds: float, sample_rate: int = 16000) -> bytes:
    """Add leading and trailing silence.

    The offline CTC model loses short words at the very start or end of a
    clip; a few hundred milliseconds of margin fixes most of it.
    """
    if not pcm or seconds <= 0 or sample_rate <= 0:
        return pcm
    silence = b"\x00\x00" * int(sample_rate * seconds)
    if not silence:
        return pcm
    return silence + pcm + silence


def agc_pcm16(
    pcm: bytes,
    sample_rate: int = 16000,
    target_rms: float = 0.09,
    max_gain: float = 6.0,
    loud_enough_peak: float = 0.15,
    gate_gain: float = 0.5,
) -> bytes:
    """Automatic gain control for quiet microphones (browser-style AGC).

    Peak normalisation alone amplifies the loudest click, not the speech. Here
    the gain follows the RMS of the frames that carry speech, so a quiet
    sentence reaches the same level the recogniser saw during training. Clips
    that are already loud are returned untouched, and frames far below the
    estimated noise floor are attenuated to cut room tone between words.
    """
    if not pcm or sample_rate <= 0 or target_rms <= 0 or max_gain <= 1.0:
        return pcm

    view = memoryview(pcm)
    if view.nbytes % 2:
        view = view[: view.nbytes - 1]
    if not view.nbytes:
        return pcm

    import array

    samples = array.array("h")
    samples.frombytes(bytes(view))
    peak = max((abs(value) for value in samples), default=0) / 32768.0
    if peak <= 0 or peak >= loud_enough_peak:
        # Already at a healthy level; boosting would only add distortion.
        return pcm

    frame_samples = max(1, int(sample_rate * 0.02))
    frame_count = len(samples) // frame_samples
    if frame_count < 2:
        return pcm

    levels = []
    for index in range(frame_count):
        start = index * frame_samples
        chunk = samples[start : start + frame_samples]
        total = 0
        for value in chunk:
            total += value * value
        levels.append((total / len(chunk)) ** 0.5 / 32768.0)

    ordered = sorted(levels)
    floor = ordered[max(0, int(0.1 * (len(ordered) - 1)))]
    gate_threshold = max(floor * 1.8, 0.0035)
    speech = [level for level in levels if level >= gate_threshold]
    if speech:
        energy = sum(level * level for level in speech) / len(speech)
        gated = True
    else:
        energy = sum(level * level for level in levels) / len(levels)
        gated = False
    speech_rms = energy ** 0.5
    gain = min(max_gain, target_rms / max(speech_rms, 1e-5))
    if gain <= 1.05:
        return pcm

    out = array.array("h", bytes(len(samples) * 2))
    for index in range(frame_count):
        start = index * frame_samples
        if not gated or levels[index] >= gate_threshold:
            factor = gain
        else:
            factor = gain * gate_gain
        for offset in range(start, start + frame_samples):
            value = int(samples[offset] * factor)
            if value > 32767:
                value = 32767
            elif value < -32768:
                value = -32768
            out[offset] = value
    tail = len(samples) - frame_count * frame_samples
    for index in range(len(samples) - tail, len(samples)):
        value = int(samples[index] * gain)
        out[index] = 32767 if value > 32767 else (-32768 if value < -32768 else value)

    out_peak = max((abs(value) for value in out), default=0)
    if out_peak > 32000:
        limit = 32000.0 / out_peak
        for index, value in enumerate(out):
            out[index] = int(value * limit)
    return out.tobytes()


@dataclass(frozen=True)
class SegmenterConfig:
    sample_rate: int = 16000
    frame_ms: int = 20
    threshold: float = 0.02
    silence_seconds: float = 0.7
    min_seconds: float = 0.3
    max_seconds: float = 10.0
    # Keep speech shorter than ``min_seconds`` buffered instead of dropping it,
    # so the next words join it rather than the audio disappearing.
    keep_short: bool = True

    def __post_init__(self) -> None:
        if self.sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if self.frame_ms <= 0:
            raise ValueError("frame_ms must be positive")
        if not 0.0 <= self.threshold <= 1.0:
            raise ValueError("threshold must be between 0 and 1")
        if self.silence_seconds <= 0:
            raise ValueError("silence_seconds must be positive")
        if self.min_seconds <= 0:
            raise ValueError("min_seconds must be positive")
        if self.max_seconds < self.min_seconds:
            raise ValueError("max_seconds must be >= min_seconds")


class SpeechSegmenter:
    """Turn a stream of PCM16 frames into ready-to-transcribe segments."""

    def __init__(self, config: SegmenterConfig | None = None) -> None:
        self.config = config or SegmenterConfig()
        self._frame_bytes = max(2, int(self.config.sample_rate * self.config.frame_ms / 1000) * 2)
        self._frame_seconds = self.config.frame_ms / 1000.0
        self._silence_frames = max(1, int(round(self.config.silence_seconds / self._frame_seconds)))
        self._min_frames = max(1, int(round(self.config.min_seconds / self._frame_seconds)))
        self._max_frames = max(self._min_frames, int(round(self.config.max_seconds / self._frame_seconds)))

        self._pending = bytearray()
        self._frames: list[bytes] = []
        self._voice: list[bool] = []
        self._silence_run = 0
        self._started = False

    @property
    def active(self) -> bool:
        """True when part of an unfinished utterance is buffered."""
        return self._started

    @property
    def buffered_seconds(self) -> float:
        return len(self._frames) * self._frame_seconds

    def preview_pcm(self, max_seconds: float | None = None) -> bytes:
        """Audio of the unfinished utterance, optionally only the last N seconds.

        Used for the optional live preview in the overlay. The data is a copy:
        feeding or flushing later does not change what the caller receives.
        """
        if not self._frames:
            return b""
        frames = self._frames
        if max_seconds is not None and max_seconds > 0:
            keep = max(1, int(round(max_seconds / self._frame_seconds)))
            frames = frames[-keep:]
        return b"".join(frames)

    def feed(self, pcm: bytes) -> list[bytes]:
        """Add audio and return every segment completed by this call."""
        if not pcm:
            return []

        self._pending.extend(pcm)
        segments: list[bytes] = []
        size = self._frame_bytes
        while len(self._pending) >= size:
            frame = bytes(self._pending[:size])
            del self._pending[:size]
            segment = self._push_frame(frame)
            if segment is not None:
                segments.append(segment)
        return segments

    def flush(self) -> bytes | None:
        """Finish the current utterance (used when recording stops)."""
        segment = None
        if self._pending and self._started:
            tail = bytes(self._pending)
            self._pending.clear()
            segment = self._push_frame(tail)
        self._pending.clear()

        if segment is not None:
            return segment
        if not self._started:
            return None
        return self._finish()

    def reset(self) -> None:
        self._pending.clear()
        self._frames.clear()
        self._voice.clear()
        self._silence_run = 0
        self._started = False

    def _push_frame(self, frame: bytes) -> bytes | None:
        loud = frame_rms(frame) >= self.config.threshold

        if not self._started:
            if not loud:
                return None
            self._started = True

        self._frames.append(frame)
        self._voice.append(loud)
        self._silence_run = 0 if loud else self._silence_run + 1

        if self._silence_run >= self._silence_frames:
            return self._finish()
        if len(self._frames) >= self._max_frames:
            return self._finish()
        return None

    def _finish(self) -> bytes | None:
        frames = self._frames
        voice = self._voice
        self._frames = []
        self._voice = []
        self._silence_run = 0
        self._started = False

        if not frames:
            return None

        first = next((index for index, loud in enumerate(voice) if loud), None)
        if first is None:
            return None
        last = len(voice) - 1 - next(
            index for index, loud in enumerate(reversed(voice)) if loud
        )
        if last - first + 1 < self._min_frames:
            if self.config.keep_short:
                # Too short to stand alone: keep the voiced part buffered so
                # the next words are transcribed together with it.
                self._frames = frames[first : last + 1]
                self._voice = voice[first : last + 1]
                self._started = True
            return None
        return b"".join(frames[first : last + 1])
