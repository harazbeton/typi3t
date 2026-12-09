"""Always-on-top recording overlay built with Tkinter.

All public methods are thread-safe: they enqueue commands that are applied on
the Tk main thread inside :meth:`Overlay._pump`.
"""

from __future__ import annotations

import ctypes
import os
import queue
import time
import tkinter as tk

WIDTH = 340
HEIGHT = 66
MARGIN = 28
BG = "#14161a"
FG = "#f2f4f8"
MUTED = "#8b93a1"
BORDER = "#2a2f37"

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


def _enable_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001 - older Windows
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass


class Overlay:
    """Small pill near the bottom of the screen that shows dictation state."""

    def __init__(
        self,
        level_source=None,
        autohide_ms: int = 2600,
        root: tk.Tk | None = None,
    ) -> None:
        _enable_dpi_awareness()

        self._queue: queue.Queue = queue.Queue()
        self._level_source = level_source
        self._autohide_ms = max(0, int(autohide_ms))
        self._state = "idle"
        self._detail = ""
        self._started_at: float | None = None
        self._hide_job: str | None = None
        self._closed = False

        self.root = root or tk.Tk()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.94)
        self.root.configure(bg=BORDER)
        self.root.title("typi3t")

        frame = tk.Frame(self.root, bg=BG, padx=14, pady=10)
        frame.pack(fill="both", expand=True, padx=1, pady=1)

        self._dot = tk.Canvas(frame, width=14, height=14, bg=BG, highlightthickness=0)
        self._dot.grid(row=0, column=0, rowspan=2, padx=(0, 10), sticky="w")
        self._dot_id = self._dot.create_oval(2, 2, 12, 12, fill=state_color("idle"), outline="")

        self._title = tk.Label(
            frame,
            text=state_label("idle"),
            bg=BG,
            fg=FG,
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        )
        self._title.grid(row=0, column=1, sticky="w")

        self._detail_label = tk.Label(
            frame,
            text="",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
        )
        self._detail_label.grid(row=1, column=1, sticky="w")

        self._bars = tk.Canvas(
            frame,
            width=BARS * (BAR_WIDTH + BAR_GAP),
            height=BAR_MAX + 4,
            bg=BG,
            highlightthickness=0,
        )
        self._bars.grid(row=0, column=2, rowspan=2, padx=(12, 0), sticky="e")

        frame.columnconfigure(1, weight=1)
        self._position()
        self._apply_no_activate()
        self.root.withdraw()
        self.root.after(40, self._pump)

    def _position(self) -> None:
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        x = max(0, (screen_w - WIDTH) // 2)
        y = max(0, screen_h - HEIGHT - MARGIN - 48)
        self.root.geometry("%dx%d+%d+%d" % (WIDTH, HEIGHT, x, y))

    def _apply_no_activate(self) -> None:
        if os.name != "nt":
            return
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetParent.argtypes = [ctypes.c_void_p]
            user32.GetParent.restype = ctypes.c_void_p
            user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            user32.GetWindowLongW.restype = ctypes.c_long
            user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
            user32.SetWindowLongW.restype = ctypes.c_long

            hwnd = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            gwl_exstyle = -20
            ws_ex_noactivate = 0x08000000
            ws_ex_toolwindow = 0x00000080
            style = user32.GetWindowLongW(hwnd, gwl_exstyle)
            user32.SetWindowLongW(
                hwnd, gwl_exstyle, style | ws_ex_noactivate | ws_ex_toolwindow
            )
        except Exception:  # noqa: BLE001 - cosmetic only
            pass

    # -- thread-safe API -------------------------------------------------

    def show(self, state: str, detail: str = "") -> None:
        self._queue.put(("show", (state, detail)))

    def hide(self) -> None:
        self._queue.put(("hide", None))

    def close(self) -> None:
        self._queue.put(("close", None))

    @property
    def state(self) -> str:
        return self._state

    @property
    def detail(self) -> str:
        return self._detail

    def run(self) -> None:
        try:
            self.root.mainloop()
        finally:
            self._closed = True

    # -- main-thread internals ------------------------------------------

    def _pump(self) -> None:
        if self._closed:
            return

        try:
            while True:
                command, payload = self._queue.get_nowait()
                if command == "show":
                    self._apply_show(*payload)
                elif command == "hide":
                    self._apply_hide()
                elif command == "close":
                    self._closed = True
                    self.root.destroy()
                    return
        except queue.Empty:
            pass

        if self._state == "recording":
            elapsed = time.monotonic() - (self._started_at or time.monotonic())
            if not self._detail:
                self._detail_label.configure(text=format_elapsed(elapsed))
            self._draw_bars(self._current_level())

        self.root.after(40, self._pump)

    def _current_level(self) -> float:
        if self._level_source is None:
            return 0.0
        try:
            value = float(self._level_source())
        except Exception:  # noqa: BLE001 - never break the UI loop
            return 0.0
        return min(1.0, max(0.0, value))

    def _apply_show(self, state: str, detail: str) -> None:
        self._cancel_hide()
        self._state = state if state in STATE_COLORS else "idle"
        self._detail = detail

        self._title.configure(text=state_label(self._state))
        self._dot.itemconfigure(self._dot_id, fill=state_color(self._state))

        if self._state == "recording":
            self._started_at = time.monotonic()
            detail_text = truncate(detail) if detail else format_elapsed(0)
        else:
            self._started_at = None
            detail_text = truncate(detail) if detail else ""

        self._detail_label.configure(
            text=detail_text,
            fg=state_color(self._state) if self._state == "error" else MUTED,
        )

        if self._state == "idle":
            self._apply_hide()
            return

        self.root.deiconify()
        self.root.attributes("-topmost", True)
        self.root.lift()
        if self._state != "recording":
            self._draw_bars(0.0)

        if self._autohide_ms and self._state in ("done", "error"):
            self._hide_job = self.root.after(self._autohide_ms, self._apply_hide)

    def _apply_hide(self) -> None:
        self._cancel_hide()
        self._state = "idle"
        self._started_at = None
        self.root.withdraw()

    def _cancel_hide(self) -> None:
        if self._hide_job is not None:
            try:
                self.root.after_cancel(self._hide_job)
            except Exception:  # noqa: BLE001
                pass
            self._hide_job = None

    def _draw_bars(self, level: float) -> None:
        self._bars.delete("all")
        active = int(level * BARS + 0.5)
        color = state_color(self._state)

        for index in range(BARS):
            height = BAR_MAX if index < active else 4
            x0 = index * (BAR_WIDTH + BAR_GAP)
            y0 = BAR_MAX + 2 - height
            self._bars.create_rectangle(
                x0,
                y0,
                x0 + BAR_WIDTH,
                BAR_MAX + 2,
                fill=color if index < active else BORDER,
                outline="",
            )
