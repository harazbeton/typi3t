"""Offline speaker diarization: who spoke, and when.

A classroom recording mixes the teacher with students, chairs and room tone.
Diarization does not separate the voices, but it labels the timeline by voice,
so a caller can keep the teacher's turns and skip the rest.

The models are not shipped with typi3t; ``scripts/get-diarization-models.ps1``
downloads them into ``models/diarization``:

    segmentation.onnx   pyannote segmentation-3.0 (~7 MB)
    embedding.onnx      3D-Speaker CAM++ zh/en, 16 kHz (~27 MB)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

SAMPLE_RATE = 16000


class DiarizeError(RuntimeError):
    """Raised when diarization cannot run."""


@dataclass(frozen=True)
class SpeakerTurn:
    """One contiguous stretch of one voice."""

    speaker: int
    start: float
    end: float

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def _sherpa():
    try:
        import sherpa_onnx
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise DiarizeError("sherpa-onnx is not installed") from exc
    return sherpa_onnx


def pcm_to_float(pcm: bytes):
    """PCM16 bytes -> float32 samples in [-1, 1] (sherpa-onnx input form)."""
    try:
        import numpy as np
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise DiarizeError("numpy is required for diarization") from exc
    if len(pcm) % 2:
        pcm = pcm[:-1]
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0


def model_paths(directory: str | Path) -> tuple[Path, Path]:
    """Resolve and check the two model files inside ``directory``."""
    base = Path(directory)
    segmentation = base / "segmentation.onnx"
    embedding = base / "embedding.onnx"
    missing = [
        str(path) for path in (segmentation, embedding) if not path.is_file()
    ]
    if missing:
        raise DiarizeError(
            "diarization model missing: %s (run scripts/get-diarization-models.ps1)"
            % ", ".join(missing)
        )
    return segmentation, embedding


def merge_turns(
    turns: list[SpeakerTurn],
    gap_seconds: float = 0.8,
    min_seconds: float = 0.8,
) -> list[SpeakerTurn]:
    """Join consecutive turns of the same speaker across short gaps.

    The recogniser needs a phrase, not a syllable: two 0.4 s pieces of the same
    voice separated by a breath are one turn. Very short turns are folded into
    the neighbouring turn of the same speaker when possible.
    """
    if not turns:
        return []

    ordered = sorted(turns, key=lambda item: (item.start, item.end))
    merged: list[SpeakerTurn] = [ordered[0]]
    for turn in ordered[1:]:
        last = merged[-1]
        if turn.speaker == last.speaker and turn.start - last.end <= gap_seconds:
            merged[-1] = SpeakerTurn(last.speaker, last.start, max(last.end, turn.end))
        else:
            merged.append(turn)

    # A sub-second interjection between two turns of the same speaker is noise:
    # drop it so the speaker's audio stays contiguous.
    kept: list[SpeakerTurn] = []
    for index, turn in enumerate(merged):
        before = kept[-1] if kept else None
        after = merged[index + 1] if index + 1 < len(merged) else None
        if (
            turn.duration < min_seconds
            and before is not None
            and after is not None
            and before.speaker == after.speaker
            and turn.start - before.end <= gap_seconds
            and after.start - turn.end <= gap_seconds
        ):
            continue
        kept.append(turn)

    # Dropping the interjection can leave two turns of one speaker adjacent;
    # join them so the caller does not transcribe a broken phrase twice.
    joined: list[SpeakerTurn] = [kept[0]]
    for turn in kept[1:]:
        last = joined[-1]
        if turn.speaker == last.speaker and turn.start - last.end <= gap_seconds:
            joined[-1] = SpeakerTurn(last.speaker, last.start, max(last.end, turn.end))
        else:
            joined.append(turn)
    return joined


def speaker_totals(turns: list[SpeakerTurn]) -> dict[int, float]:
    """Total speaking time per speaker, in seconds."""
    totals: dict[int, float] = {}
    for turn in turns:
        totals[turn.speaker] = totals.get(turn.speaker, 0.0) + turn.duration
    return totals


def main_speaker(turns: list[SpeakerTurn]) -> int | None:
    """The speaker with the most speaking time (the teacher, usually)."""
    totals = speaker_totals(turns)
    if not totals:
        return None
    return max(totals, key=lambda speaker: totals[speaker])


def cosine(a, b) -> float:
    """Cosine similarity of two embeddings (0 when either is empty)."""
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a <= 0 or norm_b <= 0:
        return 0.0
    return dot / (norm_a * norm_b)


class Diarizer:
    """Assign speaker labels to a 16 kHz mono PCM16 recording."""

    def __init__(
        self,
        model_dir: str | Path,
        num_speakers: int = -1,
        threshold: float = 0.5,
        num_threads: int = 2,
    ) -> None:
        sherpa = _sherpa()
        segmentation, embedding = model_paths(model_dir)
        config = sherpa.OfflineSpeakerDiarizationConfig(
            segmentation=sherpa.OfflineSpeakerSegmentationModelConfig(
                pyannote=sherpa.OfflineSpeakerSegmentationPyannoteModelConfig(
                    model=str(segmentation)
                ),
                num_threads=num_threads,
            ),
            embedding=sherpa.SpeakerEmbeddingExtractorConfig(
                model=str(embedding),
                num_threads=num_threads,
            ),
            clustering=sherpa.FastClusteringConfig(
                num_clusters=num_speakers,
                threshold=threshold,
            ),
        )
        try:
            self._diarizer = sherpa.OfflineSpeakerDiarization(config)
        except Exception as exc:  # noqa: BLE001 - sherpa raises RuntimeError
            raise DiarizeError("cannot load diarization models: %s" % exc) from exc

    def run(self, pcm: bytes) -> list[SpeakerTurn]:
        samples = pcm_to_float(pcm)
        if samples.size < SAMPLE_RATE // 2:
            raise DiarizeError("audio is too short for diarization (need >= 0.5s)")
        try:
            result = self._diarizer.process(samples)
        except Exception as exc:  # noqa: BLE001
            raise DiarizeError("diarization failed: %s" % exc) from exc
        return [
            SpeakerTurn(int(segment.speaker), float(segment.start), float(segment.end))
            for segment in result.sort_by_start_time()
        ]


class SpeakerEmbedder:
    """Voice prints: a short recording becomes a comparable vector."""

    def __init__(self, model_dir: str | Path, num_threads: int = 2) -> None:
        sherpa = _sherpa()
        _segmentation, embedding = model_paths(model_dir)
        self._embedder = sherpa.SpeakerEmbeddingExtractor(
            sherpa.SpeakerEmbeddingExtractorConfig(
                model=str(embedding),
                num_threads=num_threads,
            )
        )

    def embedding(self, pcm: bytes) -> list[float]:
        samples = pcm_to_float(pcm)
        if samples.size < SAMPLE_RATE // 2:
            raise DiarizeError("voice sample is too short (need >= 0.5s)")
        stream = self._embedder.create_stream()
        stream.accept_waveform(SAMPLE_RATE, samples)
        stream.input_finished()
        if not self._embedder.is_ready(stream):
            raise DiarizeError("voice sample is not usable; try a cleaner clip")
        return list(self._embedder.compute(stream))
