"""Subtitle captions: line wrapping, cue splitting, timing QC and SRT/VTT I/O.

Pure Python (no UI, ffmpeg or engine imports) so caption rules are easy to
test. The ideas (bounded characters per line, line count, reading speed and
minimum duration) follow common caption guidelines; cues are laid on the
original segment timeline without changing segment order.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

SENTENCE_ENDS = ".!?؟۔…"
CLAUSE_BREAKS = "،,;؛:"
_HTML_TAG = re.compile(r"<[^>]+>")
_TIMING = re.compile(
    r"^\s*(\d{1,2}:\d{2}(?::\d{2})?[.,]\d{1,3})\s*-->\s*"
    r"(\d{1,2}:\d{2}(?::\d{2})?[.,]\d{1,3})"
)


@dataclass(frozen=True)
class SubtitleStyle:
    """Caption limits used for wrapping, splitting and quality checks."""

    max_chars: int = 42
    max_lines: int = 2
    min_duration: float = 0.7
    max_duration: float = 7.0
    min_gap: float = 0.04
    max_cps: float = 21.0

    def to_dict(self) -> dict:
        return asdict(self)


DEFAULT_STYLE = SubtitleStyle()


def _style(style: SubtitleStyle | None) -> SubtitleStyle:
    if style is None:
        return DEFAULT_STYLE
    return SubtitleStyle(
        max_chars=max(8, int(style.max_chars)),
        max_lines=max(1, int(style.max_lines)),
        min_duration=max(0.0, float(style.min_duration)),
        max_duration=max(1.0, float(style.max_duration)),
        min_gap=max(0.0, float(style.min_gap)),
        max_cps=max(1.0, float(style.max_cps)),
    )


# -- wrapping --------------------------------------------------------------


def _split_long_word(word: str, width: int) -> list[str]:
    if len(word) <= width:
        return [word]
    return [word[index : index + width] for index in range(0, len(word), width)]


def _wrap_words(words: list[str], width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for raw in words:
        for word in _split_long_word(raw, width):
            if not current:
                current = word
            elif len(current) + 1 + len(word) <= width:
                current += " " + word
            else:
                lines.append(current)
                current = word
    if current:
        lines.append(current)
    return lines


def wrap_text(
    text: str, max_chars: int = 42, max_lines: int = 0
) -> list[str]:
    """Wrap ``text`` into lines of at most ``max_chars`` characters.

    ``max_lines`` (when truthy) asks for balanced line lengths instead of one
    full line followed by a short tail, which reads better in subtitles.
    """
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return []
    width = max(1, int(max_chars))
    words = cleaned.split(" ")
    if max_lines and int(max_lines) > 0:
        greedy = _wrap_words(words, width)
        count = min(len(greedy), int(max_lines))
        if count > 1:
            target = max(1, min(width, -(-len(cleaned) // count) + 1))
            balanced = _wrap_words(words, max(target, 1))
            if len(balanced) <= count:
                return balanced
        return greedy
    return _wrap_words(words, width)


# -- caption splitting -----------------------------------------------------


def _split_at_breaks(text: str, limit: int) -> list[str]:
    """Split ``text`` into pieces of at most ``limit`` chars at natural breaks."""
    text = " ".join(str(text or "").split())
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    words = text.split(" ")
    pieces: list[str] = []
    current: list[str] = []
    current_len = 0

    def flush() -> None:
        nonlocal current, current_len
        if current:
            pieces.append(" ".join(current))
            current = []
            current_len = 0

    for word in words:
        extra = len(word) + (1 if current else 0)
        if current and current_len + extra > limit:
            flush()
        current.append(word)
        current_len += len(word) + (1 if len(current) > 1 else 0)
        if (
            word
            and word[-1] in SENTENCE_ENDS
            and current_len >= limit * 0.45
        ):
            flush()
        elif (
            word
            and word[-1] in CLAUSE_BREAKS
            and current_len >= limit * 0.7
        ):
            flush()
    flush()
    return pieces or [text]


def split_caption(
    text: str, style: SubtitleStyle | None = None
) -> list[str]:
    """Break text into caption-sized pieces that each fit the line limit."""
    limits = _style(style)
    capacity = limits.max_chars * limits.max_lines
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return []
    pieces = _split_at_breaks(cleaned, capacity)
    if len(pieces) == 1:
        lines = wrap_text(cleaned, limits.max_chars)
        if len(lines) <= limits.max_lines:
            return pieces
        # A single very long word (or unbreakable run) needs a hard split.
        pieces = _split_at_breaks(cleaned, max(limits.max_chars, capacity))
    result: list[str] = []
    for piece in pieces:
        lines = wrap_text(piece, limits.max_chars)
        if len(lines) <= max(limits.max_lines, 1) or len(piece) <= limits.max_chars:
            result.append(piece)
            continue
        # Wrapping produced more lines than allowed: split in half until each
        # piece fits the configured line count.
        if len(piece) <= 2:
            result.append(piece)
            continue
        middle = len(piece) // 2
        left = piece[:middle]
        right = piece[middle:]
        space = left.rfind(" ")
        if space > 0 and space > len(left) // 2:
            left, right = left[:space], piece[space + 1 :]
        else:
            space = right.find(" ")
            if space > 0:
                left, right = piece[: middle + space], right[space + 1 :]
        result.extend(split_caption(left, limits))
        result.extend(split_caption(right, limits))
    return result


def _speaker_prefix(segment: dict) -> str:
    speaker = segment.get("speaker")
    if not speaker:
        return ""
    return "گوینده %s: " % speaker


def _cues_for_segment(
    text: str,
    start: float,
    end: float,
    style: SubtitleStyle,
    speaker: str = "",
) -> list[dict]:
    # Reserve room for the speaker label on the first line.
    wrap_style = style
    if speaker:
        wrap_style = SubtitleStyle(
            max_chars=max(8, style.max_chars - len(speaker)),
            max_lines=style.max_lines,
            min_duration=style.min_duration,
            max_duration=style.max_duration,
            min_gap=style.min_gap,
            max_cps=style.max_cps,
        )
    pieces = split_caption(text, wrap_style)
    if not pieces:
        return []
    start = max(0.0, float(start or 0.0))
    end = float(end or 0.0)
    if end <= start:
        end = start + max(style.min_duration, len(pieces[0]) / style.max_cps)
    total_chars = sum(max(1, len(piece)) for piece in pieces)
    span = end - start
    cues: list[dict] = []
    cursor = start
    for position, piece in enumerate(pieces):
        share = span * max(1, len(piece)) / total_chars
        piece_end = end if position == len(pieces) - 1 else min(end, cursor + share)
        if piece_end < cursor:
            piece_end = cursor
        display = (speaker if position == 0 else "") + piece
        if position == 0 and speaker:
            lines = wrap_text(display, wrap_style.max_chars, 0)
        else:
            lines = wrap_text(piece, style.max_chars, style.max_lines)
        cues.append(
            {
                "start": round(cursor, 3),
                "end": round(piece_end, 3),
                "text": piece,
                "lines": lines,
            }
        )
        cursor = piece_end
    return cues


def format_cues(
    segments: list[dict],
    field_name: str = "text",
    style: SubtitleStyle | None = None,
    *,
    speaker: bool = True,
) -> list[dict]:
    """Turn timed segments into caption cues, splitting long text."""
    limits = _style(style)
    cues: list[dict] = []
    for segment in segments or []:
        if not isinstance(segment, dict):
            continue
        text = str(segment.get(field_name) or "").strip()
        if not text:
            continue
        prefix = (
            _speaker_prefix(segment)
            if speaker and field_name == "text"
            else ""
        )
        for cue in _cues_for_segment(
            text,
            float(segment.get("start") or 0.0),
            float(segment.get("end") or 0.0),
            limits,
            prefix,
        ):
            cue["index"] = len(cues) + 1
            cues.append(cue)
    return cues


# -- SRT / VTT output ------------------------------------------------------


def srt_time(seconds: float) -> str:
    total = max(0, int(round(float(seconds) * 1000)))
    hours, rest = divmod(total, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return "%02d:%02d:%02d,%03d" % (hours, minutes, secs, millis)


def vtt_time(seconds: float) -> str:
    return srt_time(seconds).replace(",", ".")


def render_srt(cues: list[dict], offset: int = 0) -> str:
    blocks = []
    for position, cue in enumerate(cues, 1):
        text = "\n".join(cue["lines"]) if cue.get("lines") else cue["text"]
        blocks.append(
            "%d\n%s --> %s\n%s\n"
            % (
                offset + position,
                srt_time(cue["start"]),
                srt_time(cue["end"]),
                text.strip(),
            )
        )
    return "\n".join(blocks)


def render_vtt(cues: list[dict], offset: int = 0) -> str:
    blocks = ["WEBVTT", ""]
    for position, cue in enumerate(cues, 1):
        text = "\n".join(cue["lines"]) if cue.get("lines") else cue["text"]
        blocks.append(
            "%d\n%s --> %s\n%s\n"
            % (
                offset + position,
                vtt_time(cue["start"]),
                vtt_time(cue["end"]),
                text.strip(),
            )
        )
    return "\n".join(blocks)


def build_srt(
    segments: list[dict],
    field_name: str = "text",
    style: SubtitleStyle | None = None,
) -> str:
    return render_srt(format_cues(segments, field_name, style))


def build_vtt(
    segments: list[dict],
    field_name: str = "text",
    style: SubtitleStyle | None = None,
) -> str:
    return render_vtt(format_cues(segments, field_name, style))


def build_bilingual_srt(
    segments: list[dict],
    style: SubtitleStyle | None = None,
    translation_field: str = "translation",
) -> str:
    """Source caption followed by its translation, cue by cue."""
    limits = _style(style)
    blocks = []
    for segment in segments or []:
        if not isinstance(segment, dict):
            continue
        source = str(segment.get("text") or "").strip()
        translated = str(segment.get(translation_field) or "").strip()
        if not source and not translated:
            continue
        start = float(segment.get("start") or 0.0)
        end = float(segment.get("end") or 0.0)
        source_cues = _cues_for_segment(
            source, start, end, limits, _speaker_prefix(segment)
        )
        translated_cues = _cues_for_segment(
            translated, start, end, limits
        )
        count = max(len(source_cues), len(translated_cues))
        for position in range(count):
            if source_cues:
                source_cue = source_cues[
                    min(position, len(source_cues) - 1)
                ]
            else:
                source_cue = {"start": start, "end": end, "lines": []}
            if translated_cues:
                translated_cue = translated_cues[
                    min(position, len(translated_cues) - 1)
                ]
            else:
                translated_cue = {"start": start, "end": end, "lines": []}
            lines = list(source_cue["lines"]) + list(translated_cue["lines"])
            if not lines:
                continue
            blocks.append(
                "%d\n%s --> %s\n%s\n"
                % (
                    len(blocks) + 1,
                    srt_time(source_cue["start"]),
                    srt_time(source_cue["end"]),
                    "\n".join(lines).strip(),
                )
            )
    return "\n".join(blocks)


# -- quality report --------------------------------------------------------


def quality_report(
    segments: list[dict],
    field_name: str = "text",
    style: SubtitleStyle | None = None,
) -> dict:
    """List caption problems (length, reading speed, timing) without editing."""
    limits = _style(style)
    issues: list[dict] = []
    cues = format_cues(segments, field_name, limits)
    previous_end = None
    for index, segment in enumerate(segments or []):
        if not isinstance(segment, dict):
            continue
        text = str(segment.get(field_name) or "").strip()
        if not text:
            continue
        start = max(0.0, float(segment.get("start") or 0.0))
        end = float(segment.get("end") or 0.0)
        duration = max(0.0, end - start)
        problems: list[str] = []
        if len(text) > limits.max_chars * limits.max_lines:
            problems.append("too_long")
        if duration > 0:
            cps = len(text) / duration
            if cps > limits.max_cps:
                problems.append("cps_high")
        elif end > 0:
            problems.append("bad_timing")
        if duration and duration < limits.min_duration:
            problems.append("too_short")
        if duration > limits.max_duration:
            problems.append("too_long_duration")
        if previous_end is not None and start < previous_end - 0.001:
            problems.append("overlap")
        if end > 0:
            previous_end = max(previous_end or 0.0, end)
        for code in problems:
            issues.append(
                {
                    "segment": index,
                    "start": round(start, 2),
                    "end": round(end, 2),
                    "code": code,
                }
            )
    counts: dict[str, int] = {}
    for issue in issues:
        counts[issue["code"]] = counts.get(issue["code"], 0) + 1
    return {
        "ok": not issues,
        "cues": len(cues),
        "segments": len([s for s in segments or [] if isinstance(s, dict)]),
        "issues": issues[:500],
        "counts": counts,
        "style": limits.to_dict(),
    }


# -- SRT / VTT input -------------------------------------------------------


def _parse_clock(value: str) -> float:
    parts = value.replace(",", ".").split(":")
    try:
        numbers = [float(part) for part in parts]
    except ValueError:
        return 0.0
    if len(numbers) == 2:
        minutes, seconds = numbers
        return max(0.0, minutes * 60.0 + seconds)
    if len(numbers) == 3:
        hours, minutes, seconds = numbers
        return max(0.0, hours * 3600.0 + minutes * 60.0 + seconds)
    return 0.0


def _parse_subtitle_text(raw: str, *, vtt: bool = False) -> list[dict]:
    text = (raw or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if vtt:
        lines = [line for line in lines if not line.lstrip().startswith("WEBVTT")]
    segments: list[dict] = []
    block: list[str] = []

    def flush() -> None:
        if not block:
            return
        timing_index = None
        start = end = 0.0
        for position, line in enumerate(block[:3]):
            match = _TIMING.match(line)
            if match:
                timing_index = position
                start = _parse_clock(match.group(1))
                end = _parse_clock(match.group(2))
                break
        if timing_index is not None:
            body = " ".join(
                line.strip() for line in block[timing_index + 1 :] if line.strip()
            )
            body = _HTML_TAG.sub("", body).strip()
            if body:
                if end < start:
                    end = start
                segments.append(
                    {
                        "start": round(start, 3),
                        "end": round(end, 3),
                        "speaker": None,
                        "text": body,
                    }
                )
        block.clear()

    for line in lines:
        if not line.strip():
            flush()
            continue
        if vtt and block and line.lstrip().startswith("NOTE"):
            flush()
            continue
        block.append(line)
    flush()
    return segments


def parse_srt(raw: str) -> list[dict]:
    return _parse_subtitle_text(raw, vtt=False)


def parse_vtt(raw: str) -> list[dict]:
    return _parse_subtitle_text(raw, vtt=True)


def parse_subtitles(raw: str, suffix: str = ".srt") -> list[dict]:
    if str(suffix or "").lower() == ".vtt":
        return parse_vtt(raw)
    return parse_srt(raw)
