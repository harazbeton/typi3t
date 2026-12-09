"""Persian post-processing for dictation output.

Two ASR-related cleanups that are safe to run on every final transcript:

* ``rejoin_prefixes`` — the model often writes the verbal prefix as a separate
  word ("می کنم", "نمی روم"); in Persian "می/نمی" is never a standalone word.
* ``normalize_numbers`` — spoken numbers become digits ("بیست و سه" -> "23",
  "سه ممیز چهارده" -> "3.14") while small single digits stay as words so the
  text keeps reading naturally ("یک کتاب" stays "یک کتاب").

Both functions are pure and language-level: no model, no audio.
"""

from __future__ import annotations

import re

_ZWNJ = "\u200c"
_PUNCT = "،؛؟!.:;,…»«\"'()[]{}"

# --- number words -------------------------------------------------------

_UNITS = {
    "صفر": 0,
    "یک": 1,
    "دو": 2,
    "سه": 3,
    "چهار": 4,
    "پنج": 5,
    "شش": 6,
    "هفت": 7,
    "هشت": 8,
    "نه": 9,
    "ده": 10,
    "یازده": 11,
    "دوازده": 12,
    "سیزده": 13,
    "چهارده": 14,
    "پانزده": 15,
    "شانزده": 16,
    "هفده": 17,
    "هجده": 18,
    "نوزده": 19,
    "بیست": 20,
    "سی": 30,
    "چهل": 40,
    "پنجاه": 50,
    "شصت": 60,
    "هفتاد": 70,
    "هشتاد": 80,
    "نود": 90,
    "صد": 100,
    "یکصد": 100,
    "دویست": 200,
    "سیصد": 300,
    "چهارصد": 400,
    "پانصد": 500,
    "ششصد": 600,
    "هفتصد": 700,
    "هشتصد": 800,
    "نهصد": 900,
}

_SCALES = {
    "هزار": 1_000,
    "میلیون": 1_000_000,
    "میلیارد": 1_000_000_000,
}

_NUM_WORDS = frozenset(_UNITS) | frozenset(_SCALES)
_AND = "و"
_DECIMAL = "ممیز"

_REJOIN = re.compile(
    r"(?<![\u0600-\u06FF\u200c])(ن?می)[ \t\u00a0]+([\u0600-\u06FF][\u0600-\u06FF\u200c]*)"
)


def _rank(value: int) -> int:
    """Magnitude class used to reject out-of-order number words."""
    if value < 20:
        return 1
    if value < 100:
        return 3
    return 4


def _parse(words: list[str]) -> int | None:
    """Parse a list of Persian number words into an int, or ``None``.

    Returns ``None`` when the words cannot belong to one number, e.g.
    "چهار و پنج" (4 then 5) or "سه بیست" (wrong order).
    """
    total = 0
    current = 0
    last_rank = 0
    count = 0

    for index, word in enumerate(words):
        if word == _AND:
            if (
                index == 0
                or index == len(words) - 1
                or words[index - 1] == _AND
                or words[index + 1] == _AND
            ):
                return None
            continue

        if word in _SCALES:
            scale = _SCALES[word]
            total += (current or 1) * scale
            current = 0
            last_rank = 5
            count += 1
            continue

        value = _UNITS.get(word)
        if value is None:
            return None
        rank = _rank(value)
        if last_rank and rank >= last_rank:
            return None
        current += value
        last_rank = rank
        count += 1

    if count == 0:
        return None
    return total + current


def _split_glued(core: str) -> tuple[str, ...] | None:
    """Split a glued number ("سی‌وپنج", "بیست‌وسه") into its words."""
    if core in _NUM_WORDS or core == _AND:
        return (core,)

    def expand(pieces: list[str]) -> list[str] | None:
        out: list[str] = []
        for piece in pieces:
            if piece in _NUM_WORDS or piece == _AND:
                out.append(piece)
            elif piece.startswith(_AND) and piece[1:] in _NUM_WORDS:
                out.extend([_AND, piece[1:]])
            else:
                return None
        return out

    if _ZWNJ in core:
        pieces = expand([part for part in core.split(_ZWNJ) if part])
        if pieces and any(piece in _NUM_WORDS for piece in pieces):
            return tuple(pieces)
        return None

    # Fully glued forms ("بیست‌وسه" without a ZWNJ) still separate on "و".
    if _AND in core and len(core) > 2:
        pieces = expand([part for part in core.split(_AND) if part])
        if pieces and len(pieces) >= 2 and all(
            piece in _NUM_WORDS or piece == _AND for piece in pieces
        ):
            return tuple(pieces)
    return None


class _Token:
    __slots__ = ("start", "end", "raw", "core", "parts")

    def __init__(self, start: int, raw: str) -> None:
        self.start = start
        self.end = start + len(raw)
        self.raw = raw
        self.core = raw.strip(_PUNCT)
        self.parts = _split_glued(self.core) if self.core else None

    @property
    def is_and(self) -> bool:
        return self.core == _AND

    @property
    def lead(self) -> str:
        return self.raw[: len(self.raw) - len(self.raw.lstrip(_PUNCT))]

    @property
    def trail(self) -> str:
        return self.raw[len(self.raw.rstrip(_PUNCT)) :]


def _is_number(token: _Token) -> bool:
    return token.parts is not None and token.core not in (_AND, _DECIMAL)


def _is_bare_scale(parts: tuple[str, ...] | list[str]) -> bool:
    return len(parts) == 1 and parts[0] in _SCALES


def _eligible(parts: list[str], min_value: int) -> str | None:
    value = _parse(parts)
    if value is None:
        return None
    spoken = sum(1 for part in parts if part != _AND)
    if spoken >= 2:
        return str(value)
    if value < min_value or _is_bare_scale(parts):
        return None
    return str(value)


def _greedy(tokens: list["_Token"], start: int) -> tuple[list[str], int]:
    """Collect the longest parseable number phrase starting at ``start``."""
    parts = list(tokens[start].parts or ())
    last = start
    while last + 1 < len(tokens):
        nxt = tokens[last + 1]
        if nxt.is_and and last + 2 < len(tokens) and _is_number(tokens[last + 2]):
            candidate = parts + [_AND] + list(tokens[last + 2].parts or ())
            if _parse(candidate) is None:
                break
            parts = candidate
            last += 2
            continue
        if _is_number(nxt):
            candidate = parts + list(nxt.parts or ())
            if _parse(candidate) is None:
                break
            parts = candidate
            last += 1
            continue
        break
    return parts, last


def _fraction_text(parts: list[str]) -> str | None:
    """Digits after "ممیز", keeping a spoken leading zero ("صفر پنج" -> 05)."""
    if not parts:
        return None
    if parts[0] == "صفر" and len(parts) > 1:
        rest = _parse(parts[1:])
        return None if rest is None else "0" + str(rest)
    value = _parse(parts)
    return None if value is None else str(value)


def normalize_numbers(text: str, min_value: int = 10) -> str:
    """Rewrite spoken numbers as digits; small single digits stay words."""
    if not text:
        return ""

    tokens = [_Token(match.start(), match.group()) for match in re.finditer(r"\S+", text)]
    total = len(tokens)
    pieces: list[str] = []
    position = 0
    index = 0

    while index < total:
        if not _is_number(tokens[index]):
            index += 1
            continue

        parts, last = _greedy(tokens, index)

        # "<int> ممیز <fraction>" — one number even when the integer part is a
        # small digit that would otherwise stay as a word.
        decimal = None
        end = last
        if last + 1 < total and tokens[last + 1].core == _DECIMAL:
            frac_parts: list[str] = []
            frac_end = last + 1
            cursor = last + 2
            while cursor < total:
                token = tokens[cursor]
                if _is_number(token):
                    candidate = frac_parts + list(token.parts or ())
                    if _fraction_text(candidate) is None:
                        break
                    frac_parts = candidate
                    frac_end = cursor
                    cursor += 1
                    continue
                if (
                    token.is_and
                    and cursor + 1 < total
                    and _is_number(tokens[cursor + 1])
                ):
                    candidate = (
                        frac_parts + [_AND] + list(tokens[cursor + 1].parts or ())
                    )
                    if _fraction_text(candidate) is None:
                        break
                    frac_parts = candidate
                    frac_end = cursor + 1
                    cursor += 2
                    continue
                break

            whole = _parse(parts)
            fraction = _fraction_text(frac_parts)
            if whole is not None and fraction is not None:
                decimal = "%d.%s" % (whole, fraction)
                end = frac_end

        converted = decimal if decimal is not None else _eligible(parts, min_value)
        if converted is not None:
            start = tokens[index].start
            stop = tokens[end].end
            pieces.append(text[position:start])
            pieces.append(tokens[index].lead + converted + tokens[end].trail)
            position = stop

        index = end + 1

    pieces.append(text[position:])
    return "".join(pieces)


# --- verbal prefix ------------------------------------------------------


def rejoin_prefixes(text: str) -> str:
    """Attach a standalone "می"/"نمی" to the following verb with a ZWNJ."""
    if not text:
        return ""

    def join(match: re.Match[str]) -> str:
        prefix, word = match.group(1), match.group(2)
        return prefix + _ZWNJ + word

    return _REJOIN.sub(join, text)


def post_process(text: str) -> str:
    """Apply every safe Persian cleanup, in order."""
    return normalize_numbers(rejoin_prefixes(text))
