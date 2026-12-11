"""Shared overlay theme: state colours, Persian labels and small text helpers.

Kept free of Tk/Win32 imports so both the Tk overlay and the Win32 pill can use
it, and so the values can be tested without a display.
"""

from __future__ import annotations

STATE_COLORS = {
    "idle": "#5b6472",
    "recording": "#ff4d4f",
    "processing": "#2f9bff",
    "done": "#34c759",
    "error": "#ff9f43",
}

STATE_LABELS = {
    "idle": "آماده",
    "recording": "در حال ضبط",
    "processing": "در حال تبدیل به متن",
    "done": "متن تایپ شد",
    "error": "خطا",
}

# Palette shared by the overlays.
BG = "#14161a"
BG_TOP = "#1b1f26"
FG = "#f2f4f8"
MUTED = "#8b93a1"
BORDER = "#2f3540"

BARS = 14
BAR_WIDTH = 4
BAR_GAP = 3
BAR_MAX = 24


def format_elapsed(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return "%d:%02d" % (seconds // 60, seconds % 60)


def truncate(text: str, limit: int = 52) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def state_color(state: str) -> str:
    return STATE_COLORS.get(state, STATE_COLORS["idle"])


def state_label(state: str) -> str:
    return STATE_LABELS.get(state, STATE_LABELS["idle"])


def hex_rgb(value: str) -> tuple[int, int, int]:
    """Turn ``#rrggbb`` into an (r, g, b) tuple."""
    value = value.lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
