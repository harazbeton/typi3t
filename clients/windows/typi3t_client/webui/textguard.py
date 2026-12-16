"""Transcript cleanup: Persian normalisation and repetition-loop guard.

ASR engines occasionally emit Arabic letter variants (ي/ك), repeated phrases
from a stuck decoder ("سلام سلام سلام") or stray tokens from another script.
The helpers here are pure string functions so they can run on every parsed
segment without touching the engine.
"""

from __future__ import annotations

import re

_ARABIC_TO_PERSIAN = str.maketrans(
    {
        "ي": "ی",
        "ى": "ی",
        "ك": "ک",
        "\u06a9": "ک",
        "ة": "ه",
        "ۀ": "ه",
        "\u0640": "",  # tatweel
    }
)
_DIACRITICS = re.compile(r"[\u064b-\u0652\u0670]")
_SPACES = re.compile(r"[ \t\u00a0]+")
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([،,؛;؟?!.…:])")
_REPEAT_PUNCT = re.compile(r"([،,؛;؟?!…])\1{1,}")
_PERSIAN_LETTER = re.compile(r"[\u0600-\u06ff]")
_CYRILLIC_WORD = re.compile(r"^[\u0400-\u04ff]+[.,!?؟،؛:]*$")
_WORD = re.compile(r"\S+")


def _is_persian_range(ch: str) -> bool:
    return "\u0600" <= ch <= "\u06ff"


def normalize_persian(text: str) -> str:
    """Normalise Arabic letter variants, diacritics and spacing."""
    value = str(text or "")
    value = value.replace("\u200c", "\u200c")  # keep ZWNJ as typed
    value = value.translate(_ARABIC_TO_PERSIAN)
    value = _DIACRITICS.sub("", value)
    value = _REPEAT_PUNCT.sub(r"\1", value)
    value = _SPACE_BEFORE_PUNCT.sub(r"\1", value)
    value = _SPACES.sub(" ", value)
    value = re.sub(r" *\n *", "\n", value)
    return value.strip()


def _strip_token(token: str) -> str:
    return token.strip(".,!?؟،؛:\"'»«()[]{}")


def _collapse_tokens(tokens: list[str]) -> list[str]:
    """Collapse consecutive repeated words (3+) and phrases (2-4 words, 2+)."""
    changed = True
    while changed and len(tokens) > 1:
        changed = False
        # Phrase loops first (longer repeat hides inside shorter ones).
        for size in (4, 3, 2):
            index = 0
            while index + size * 2 <= len(tokens):
                left = tokens[index : index + size]
                right = tokens[index + size : index + size * 2]
                if [w.lower() for w in left] == [w.lower() for w in right]:
                    del tokens[index + size : index + size * 2]
                    changed = True
                    continue
                index += 1
        # Single word repeated three or more times in a row.
        index = 0
        while index + 3 <= len(tokens):
            first = tokens[index].lower()
            if (
                tokens[index + 1].lower() == first
                and tokens[index + 2].lower() == first
            ):
                end = index + 3
                while end < len(tokens) and tokens[end].lower() == first:
                    end += 1
                del tokens[index + 1 : end]
                changed = True
                continue
            index += 1
    return tokens


def collapse_repeats(text: str) -> str:
    """Remove decoder loop repetitions from a transcript line."""
    value = str(text or "")
    if not value.strip():
        return value
    lines = []
    for line in value.split("\n"):
        tokens = _WORD.findall(line)
        if not tokens:
            continue
        lines.append(" ".join(_collapse_tokens(tokens)))
    return "\n".join(lines)


def drop_foreign_noise(text: str) -> str:
    """Drop stray Cyrillic-only tokens inside otherwise Persian text."""
    value = str(text or "")
    if not _PERSIAN_LETTER.search(value):
        return value
    kept = []
    for token in _WORD.findall(value):
        if _CYRILLIC_WORD.match(token) and not _is_persian_range(token[:1]):
            continue
        kept.append(token)
    return " ".join(kept)


def guard_text(
    text: str,
    *,
    persian: bool = True,
    drop_noise: bool = False,
) -> str:
    """Normalise a transcript line and remove repetition loops."""
    value = str(text or "")
    if not value.strip():
        return ""
    if persian:
        value = normalize_persian(value)
    if drop_noise:
        value = drop_foreign_noise(value)
    value = collapse_repeats(value)
    value = _SPACES.sub(" ", value)
    return value.strip()


def guard_segments(
    segments: list[dict],
    field_name: str = "text",
    *,
    persian: bool = True,
    drop_noise: bool = False,
) -> list[dict]:
    """Return copies of ``segments`` with the guard applied to one field."""
    cleaned = []
    for segment in segments or []:
        if not isinstance(segment, dict):
            continue
        item = dict(segment)
        item[field_name] = guard_text(
            str(item.get(field_name) or ""),
            persian=persian,
            drop_noise=drop_noise,
        )
        cleaned.append(item)
    return cleaned
