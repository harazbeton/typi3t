"""Persian text normalization."""

from __future__ import annotations

import re

_ARABIC_TO_PERSIAN = str.maketrans(
    {
        "\u064a": "\u06cc",  # Arabic yeh -> Persian yeh
        "\u0649": "\u06cc",  # Alef maksura -> Persian yeh
        "\u0643": "\u06a9",  # Arabic kaf -> Persian kaf
        "\u0640": "",  # Tatweel
    }
)

_DIGITS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹" "٠١٢٣٤٥٦٧٨٩",
    "0123456789" "0123456789",
)


def normalize_persian(text: str | None) -> str:
    """Normalize common Persian/Arabic variants without changing meaning."""
    if not text:
        return ""

    value = text.translate(_ARABIC_TO_PERSIAN).translate(_DIGITS)
    value = re.sub(r"[ \t\u00a0]+", " ", value)
    value = re.sub(r"\s+([،؛؟!])", r"\1", value)
    value = re.sub(r"([،؛؟!])(?=\S)", r"\1 ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()
