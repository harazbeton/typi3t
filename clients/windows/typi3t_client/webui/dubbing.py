"""Timed dubbing: lay synthesized speech over the original timeline.

Pure-numpy helpers for the Studio dubbing stage:

* read the WAV that a TTS engine just produced (16-bit PCM, any rate),
* resample it to a common 44.1 kHz stereo timeline,
* place every segment at its timestamp with a short fade,
* optionally duck the original audio underneath,
* write a 16-bit WAV and (with ffmpeg) encode MP3 or mux an MP4.

No ffmpeg is needed for a WAV-only replace/duck mix; ffmpeg is only used for
decoding compressed sources, MP3 encoding and video muxing.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

SAMPLE_RATE = 44100
MIN_SPEED = 1.0
MAX_SPEED = 1.35
FADE_IN = 0.02
FADE_OUT = 0.03
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class DubError(RuntimeError):
    """A user-facing dubbing, mixing or rendering problem."""


def _numpy():
    try:
        import numpy as np
    except ImportError as exc:  # pragma: no cover - numpy ships with the app
        raise DubError("برای میکس دوبله به numpy نیاز است.") from exc
    return np


def wav_duration(path: str | Path) -> float:
    try:
        with wave.open(str(path), "rb") as wav:
            frames = wav.getnframes()
            rate = wav.getframerate()
    except (wave.Error, EOFError, OSError) as exc:
        raise DubError("صدای ساخته‌شده قابل خواندن نیست: %s" % exc) from exc
    if rate <= 0:
        raise DubError("نرخ نمونهٔ صدای ساخته‌شده نامعتبر است.")
    return frames / float(rate)


def read_wav_mono(path: str | Path):
    """Read a 16-bit PCM WAV as float32 mono in [-1, 1]."""
    np = _numpy()
    try:
        with wave.open(str(path), "rb") as wav:
            channels = wav.getnchannels()
            width = wav.getsampwidth()
            rate = wav.getframerate()
            raw = wav.readframes(wav.getnframes())
    except (wave.Error, EOFError, OSError) as exc:
        raise DubError("صدای ساخته‌شده قابل خواندن نیست: %s" % exc) from exc
    if width != 2:
        raise DubError("فقط WAV 16-bit پشتیبانی می‌شود (عرض فعلی: %d)." % width)
    if channels < 1 or rate <= 0:
        raise DubError("پارامترهای WAV نامعتبر است.")
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples, rate


def resample(samples, source_rate: int, target_rate: int = SAMPLE_RATE):
    """Linear resampling; plenty for speech at 44.1 kHz."""
    np = _numpy()
    if source_rate == target_rate or samples.size == 0:
        return samples.astype(np.float32, copy=False)
    ratio = float(target_rate) / float(source_rate)
    length = max(1, int(round(samples.size * ratio)))
    positions = np.arange(length, dtype=np.float64) / ratio
    left = np.floor(positions).astype(np.int64)
    left = np.clip(left, 0, samples.size - 1)
    right = np.clip(left + 1, 0, samples.size - 1)
    fraction = (positions - left).astype(np.float32)
    return (
        samples[left].astype(np.float32) * (1.0 - fraction)
        + samples[right].astype(np.float32) * fraction
    )


def to_stereo(samples):
    np = _numpy()
    if samples.size == 0:
        return np.zeros((0, 2), dtype=np.float32)
    return np.stack([samples, samples], axis=1)


def _apply_fades(clip):
    np = _numpy()
    fade_in = min(int(SAMPLE_RATE * FADE_IN), clip.shape[0] // 2)
    fade_out = min(int(SAMPLE_RATE * FADE_OUT), clip.shape[0] // 2)
    if fade_in > 0:
        ramp = np.linspace(0.0, 1.0, fade_in, dtype=np.float32)[:, None]
        clip[:fade_in] *= ramp
    if fade_out > 0:
        ramp = np.linspace(1.0, 0.0, fade_out, dtype=np.float32)[:, None]
        clip[-fade_out:] *= ramp
    return clip


def fit_speed(natural: float, target: float) -> float:
    """Speed factor (>= 1) that tries to squeeze ``natural`` into ``target``."""
    if natural <= 0 or target <= 0:
        return MIN_SPEED
    if natural <= target:
        return MIN_SPEED
    return round(max(MIN_SPEED, min(MAX_SPEED, natural / target)), 3)


def decode_candidates(source: Path, kind: str = "") -> list[str]:
    """Where served media may live: original video first, then ASR wav."""
    paths: list[str] = []
    if source is not None:
        paths.append(str(source))
    return paths


def _decode_with_ffmpeg(
    source: Path, ffmpeg: str, target: Path, *, stereo: bool = True
) -> Path:
    command = [
        ffmpeg,
        "-y",
        "-i",
        str(source),
        "-vn",
        "-ac",
        "2" if stereo else "1",
        "-ar",
        str(SAMPLE_RATE),
        "-c:a",
        "pcm_s16le",
        str(target),
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=1800,
        creationflags=NO_WINDOW,
    )
    if result.returncode != 0:
        tail = (result.stderr or "").strip().splitlines()[-3:]
        raise DubError("خواندن صدای اصلی ناموفق بود: " + " | ".join(tail))
    return target


def load_original_stereo(source: Path, ffmpeg: str | None = None):
    """Decode an audio/video file to 44.1 kHz stereo float samples."""
    np = _numpy()
    source = Path(source)
    if not source.is_file():
        raise DubError("فایل اصلی برای میکس پیدا نشد.")
    suffix = source.suffix.lower()
    if suffix == ".wav":
        samples, rate = read_wav_mono(source)
        return to_stereo(resample(samples, rate, SAMPLE_RATE))
    if not ffmpeg:
        raise DubError(
            "برای میکس با صدای اصلیِ فایل غیر WAV به ffmpeg نیاز است."
        )
    tmp_dir = Path(tempfile.mkdtemp(prefix="typi3t-dub-"))
    try:
        decoded = _decode_with_ffmpeg(
            source, ffmpeg, tmp_dir / "original.wav", stereo=True
        )
        samples, rate = read_wav_float(decoded)
        if samples.ndim == 1:
            samples = to_stereo(samples)
        if rate != SAMPLE_RATE:
            left = resample(samples[:, 0], rate, SAMPLE_RATE)
            right = resample(samples[:, 1], rate, SAMPLE_RATE)
            samples = np.stack([left, right], axis=1)
        return samples.astype(np.float32, copy=False)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def read_wav_float(path: str | Path):
    """Read a WAV (mono or stereo 16-bit) returning (samples, rate)."""
    np = _numpy()
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        width = wav.getsampwidth()
        rate = wav.getframerate()
        raw = wav.readframes(wav.getnframes())
    if width != 2:
        raise DubError("WAV 16-bit انتظار می‌رفت.")
    data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels)
    return data, rate


def mix_timeline(
    placements: list[dict],
    duration: float,
    original=None,
    duck: float = 0.15,
):
    """Mix ``placements`` (start seconds + float samples) onto one timeline.

    ``original`` is an optional stereo float array for the ducked background.
    """
    np = _numpy()
    end_needed = max(0.0, float(duration or 0.0))
    for item in placements:
        start = max(0.0, float(item.get("start") or 0.0))
        samples = item.get("samples")
        if samples is not None and len(samples):
            end_needed = max(end_needed, start + len(samples) / SAMPLE_RATE)
    frames = max(1, int(round(end_needed * SAMPLE_RATE)))
    track = np.zeros((frames, 2), dtype=np.float32)
    if original is not None and len(original):
        background = np.asarray(original, dtype=np.float32)
        if background.ndim == 1:
            background = to_stereo(background)
        level = max(0.0, min(1.0, float(duck or 0.0)))
        count = min(frames, background.shape[0])
        track[:count] += background[:count] * level
    for item in placements:
        samples = item.get("samples")
        if samples is None or not len(samples):
            continue
        clip = np.array(samples, dtype=np.float32, copy=True)
        if clip.ndim == 1:
            clip = to_stereo(clip)
        clip = _apply_fades(clip)
        start = max(0, int(round(float(item.get("start") or 0.0) * SAMPLE_RATE)))
        if start >= frames:
            continue
        take = min(clip.shape[0], frames - start)
        track[start : start + take] += clip[:take]
    peak = float(np.max(np.abs(track))) if track.size else 0.0
    if peak > 0.98:
        track *= 0.98 / peak
    return track


def write_wav(path: str | Path, samples, rate: int = SAMPLE_RATE) -> Path:
    np = _numpy()
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = np.asarray(samples, dtype=np.float32)
    if data.ndim == 1:
        data = to_stereo(data)
    pcm = np.clip(data, -1.0, 1.0)
    pcm16 = (pcm * 32767.0).astype("<i2")
    with wave.open(str(target), "wb") as wav:
        wav.setnchannels(int(pcm16.shape[1]))
        wav.setsampwidth(2)
        wav.setframerate(int(rate))
        wav.writeframes(pcm16.tobytes())
    return target


def encode_mp3(wav_path: Path, ffmpeg: str, bitrate: str = "192k") -> Path:
    target = Path(wav_path).with_suffix(".mp3")
    result = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(wav_path),
            "-codec:a",
            "libmp3lame",
            "-b:a",
            bitrate,
            str(target),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=1800,
        creationflags=NO_WINDOW,
    )
    if result.returncode != 0 or not target.is_file():
        tail = (result.stderr or "").strip().splitlines()[-3:]
        raise DubError("ساخت MP3 ناموفق بود: " + " | ".join(tail))
    return target


def render_video(
    source: Path, audio_wav: Path, target: Path, ffmpeg: str
) -> Path:
    """Mux the dubbed WAV into the original video (stream copy, then re-encode)."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    base = [
        ffmpeg,
        "-y",
        "-i",
        str(source),
        "-i",
        str(audio_wav),
        "-map",
        "0:v:0?",
        "-map",
        "1:a:0",
    ]
    attempts = [
        base + ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(target)],
        base
        + [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "22",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            str(target),
        ],
    ]
    last = ""
    for command in attempts:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=6 * 60 * 60,
            creationflags=NO_WINDOW,
        )
        if result.returncode == 0 and target.is_file() and target.stat().st_size > 0:
            return target
        last = " | ".join((result.stderr or "").strip().splitlines()[-3:])
        try:
            target.unlink()
        except OSError:
            pass
    raise DubError("ساخت ویدئوی دوبله‌شده ناموفق بود: " + (last or "ffmpeg failed"))
