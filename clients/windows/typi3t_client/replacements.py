"""User replacements: map a mis-heard phrase to the text the user wants.

The recognisers are good at ordinary words but they cannot know product names,
people or in-house jargon. A replacement rule is a literal phrase pair, applied
to the finished transcript before it is typed::

    {"چت جی پی تی": "ChatGPT", "وی اس کد": "VS Code"}

Matching is deliberately conservative:

* a rule only matches whole words (Persian half-space counts as part of a word),
* ``ی``/``ي`` and ``ک``/``ك`` are treated as the same letter,
* a space in the rule matches a space *or* a half-space,
* a half-space in the rule also matches nothing ("می‌خواهم" ≈ "میخواهم"),
* Latin text ignores case, everything else is compared as written.

Rules are applied in one pass, longest first, so a replacement can never feed
another rule and re-replace itself.
"""

from __future__ import annotations

import re

MAX_RULES = 200
MAX_KEY = 64
MAX_VALUE = 200

_FOLD = {
    "ی": "[یي]",
    "ک": "[کك]",
}
_SPACE = r"[\s\u200c]+"
_HALF_SPACE = r"[\s\u200c]?"
_LEFT = r"(?<![\w\u200c])"
_RIGHT = r"(?![\w\u200c])"


def clean_replacements(rules) -> dict[str, str]:
    """Return a validated copy of ``rules``; raises ``ValueError`` on bad input."""
    if rules is None:
        return {}
    if not isinstance(rules, dict):
        raise ValueError("replacements must be an object of phrase pairs")
    if len(rules) > MAX_RULES:
        raise ValueError("replacements must hold at most %d rules" % MAX_RULES)

    cleaned: dict[str, str] = {}
    for key, value in rules.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError("replacement keys and values must be strings")
        phrase = key.strip()
        target = value.strip()
        if not phrase:
            raise ValueError("replacement phrases must not be empty")
        if len(phrase) > MAX_KEY:
            raise ValueError("replacement phrase is too long: %s" % phrase)
        if len(target) > MAX_VALUE:
            raise ValueError("replacement text is too long: %s" % target)
        if any(ch in phrase or ch in target for ch in ("\x00", "\n", "\r")):
            raise ValueError("replacements must not contain newlines")
        cleaned[phrase] = target
    return cleaned


def _pattern(phrase: str) -> str:
    tokens: list[str] = []
    for char in phrase:
        if char in _FOLD:
            tokens.append(_FOLD[char])
        elif char == "\u200c":
            tokens.append(_HALF_SPACE)
        elif char.isspace():
            if not tokens or tokens[-1] != _SPACE:
                tokens.append(_SPACE)
        else:
            tokens.append(re.escape(char))
    return _LEFT + "".join(tokens) + _RIGHT


_COMPILED: dict[tuple, tuple[re.Pattern, list[str]] | None] = {}


def _compiled(rules: tuple[tuple[str, str], ...]):
    if rules in _COMPILED:
        return _COMPILED[rules]
    if not rules:
        _COMPILED[rules] = None
        return None

    # Longest phrase first so "چت جی پی تی" wins over "چت".
    ordered = sorted(rules, key=lambda item: len(item[0]), reverse=True)
    parts = ["(%s)" % _pattern(phrase) for phrase, _target in ordered]
    pattern = re.compile("|".join(parts), re.IGNORECASE)
    targets = [target for _phrase, target in ordered]
    _COMPILED[rules] = (pattern, targets)
    return pattern, targets


def apply_replacements(text: str, rules) -> str:
    """Apply replacement rules to ``text``; returns the text unchanged if none."""
    if not text or not rules:
        return text
    cleaned = clean_replacements(rules)
    compiled = _compiled(tuple(sorted(cleaned.items())))
    if compiled is None:
        return text
    pattern, targets = compiled

    def replace(match: re.Match) -> str:
        index = match.lastindex
        if index is None:
            return match.group(0)
        return targets[index - 1]

    result = pattern.sub(replace, text)
    if any(not target for target in targets):
        # Deleting a phrase must not leave a double space (or a stray space at
        # the edge of the transcript).
        result = re.sub(r"[ \t\u200c]{2,}", " ", result).strip()
    return result
