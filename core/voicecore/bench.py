"""Latency benchmark helpers."""

from __future__ import annotations

import statistics
import time
from dataclasses import asdict, dataclass

from .asr import Transcriber
from .audio import AudioClip
from .session import DictationSession, SessionConfig


@dataclass
class BenchmarkResult:
    backend: str
    audio_ms: int
    iterations: int
    p50_ms: float
    p95_ms: float
    min_ms: float
    max_ms: float
    text: str

    def to_dict(self) -> dict:
        return asdict(self)


def _run_once(
    clip: AudioClip,
    transcriber: Transcriber,
    session_id: str,
) -> dict:
    session = DictationSession(
        SessionConfig(session_id=session_id),
        transcriber,
    )
    session.push_audio(clip.pcm)
    return session.stop()


def _percentile(sorted_values: list[float], percentile: float) -> float:
    if not sorted_values:
        return 0.0
    rank = (len(sorted_values) - 1) * percentile / 100.0
    lower = int(rank)
    upper = min(lower + 1, len(sorted_values) - 1)
    weight = rank - lower
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * weight


def run_benchmark(
    clip: AudioClip,
    transcriber: Transcriber,
    iterations: int = 5,
    warmup: int = 1,
) -> BenchmarkResult:
    if iterations < 1:
        raise ValueError("iterations must be >= 1")
    if warmup < 0:
        raise ValueError("warmup must be >= 0")

    for index in range(warmup):
        _run_once(clip, transcriber, "warmup-%d" % index)

    durations: list[float] = []
    text = ""
    for index in range(iterations):
        started = time.perf_counter()
        event = _run_once(clip, transcriber, "bench-%d" % index)
        durations.append((time.perf_counter() - started) * 1000.0)
        text = event["text"]

    ordered = sorted(durations)
    return BenchmarkResult(
        backend=getattr(transcriber, "name", "unknown"),
        audio_ms=clip.duration_ms,
        iterations=iterations,
        p50_ms=round(statistics.median(ordered), 1),
        p95_ms=round(_percentile(ordered, 95), 1),
        min_ms=round(ordered[0], 1),
        max_ms=round(ordered[-1], 1),
        text=text,
    )
