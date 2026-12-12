"""Label diarized audio by speaker and turn it into readable text lines."""

from __future__ import annotations

from dataclasses import dataclass

from .diarize import SpeakerTurn, cosine

DEFAULT_PAD_SECONDS = 0.25


@dataclass(frozen=True)
class LectureLine:
    """One transcribed turn."""

    speaker: int
    start: float
    end: float
    text: str


def slice_pcm(
    pcm: bytes,
    start: float,
    end: float,
    sample_rate: int = 16000,
    pad_seconds: float = DEFAULT_PAD_SECONDS,
) -> bytes:
    """Return the PCM slice for [start, end], padded so words are not cut.

    The CTC model loses the first and last word of a tight clip, so every
    slice keeps a little audio on both sides. Padding never crosses the file
    boundaries.
    """
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    total = len(pcm) // 2
    begin = max(0, int((start - pad_seconds) * sample_rate))
    finish = min(total, int((end + pad_seconds) * sample_rate))
    if finish <= begin:
        return b""
    return pcm[begin * 2 : finish * 2]


def format_timestamp(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return "%02d:%02d" % (seconds // 60, seconds % 60)


def speaker_order(turns: list[SpeakerTurn]) -> list[int]:
    """Speaker ids in order of first appearance (matches the printed numbering)."""
    order: list[int] = []
    for turn in sorted(turns, key=lambda item: item.start):
        if turn.speaker not in order:
            order.append(turn.speaker)
    return order


def line_for_speaker(line: LectureLine, order: list[int]) -> str:
    position = order.index(line.speaker) + 1 if line.speaker in order else 0
    return "[%s–%s] گوینده %s: %s" % (
        format_timestamp(line.start),
        format_timestamp(line.end),
        position or "?",
        line.text,
    )


def format_lines(lines: list[LectureLine], order: list[int] | None = None) -> str:
    ordered = order if order is not None else speaker_order(
        [SpeakerTurn(line.speaker, line.start, line.end) for line in lines]
    )
    return "\n".join(line_for_speaker(line, ordered) for line in lines if line.text)


def best_match(reference: list[float], candidates: dict[int, list[float]]) -> tuple[int | None, float]:
    """Pick the diarized speaker whose voice print is closest to ``reference``."""
    best: int | None = None
    best_score = -1.0
    for speaker, embedding in candidates.items():
        score = cosine(reference, embedding)
        if score > best_score:
            best = speaker
            best_score = score
    return best, max(0.0, best_score)


def longest_turns(turns: list[SpeakerTurn]) -> dict[int, SpeakerTurn]:
    """The longest turn of every speaker: the best audio to build a voice print."""
    longest: dict[int, SpeakerTurn] = {}
    for turn in turns:
        current = longest.get(turn.speaker)
        if current is None or turn.duration > current.duration:
            longest[turn.speaker] = turn
    return longest


def speaker_embeddings(
    turns: list[SpeakerTurn],
    pcm: bytes,
    embed,
    sample_rate: int = 16000,
) -> dict[int, list[float]]:
    """One voice print per speaker, taken from that speaker's longest turn."""
    result: dict[int, list[float]] = {}
    for speaker, turn in longest_turns(turns).items():
        audio = slice_pcm(pcm, turn.start, turn.end, sample_rate)
        if not audio:
            continue
        try:
            result[speaker] = embed(audio)
        except Exception:  # noqa: BLE001 - one bad turn must not stop the run
            continue
    return result
