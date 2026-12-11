"""Glass pill overlay: a layered Win32 window with per-pixel alpha.

Unlike the Tk overlay (``overlay.py``) this window paints its own pixels: a
rounded translucent pill, an optional blurred copy of whatever is behind it,
anti-aliased text (GDI, so Persian/Arabic shaping is correct) and the live
level bars. It never takes the keyboard focus:

* ``WS_EX_NOACTIVATE`` keeps it out of the activation chain,
* ``WM_MOUSEACTIVATE`` answers ``MA_NOACTIVATE``,
* ``WM_NCHITTEST`` answers ``HTTRANSPARENT`` so clicks fall through.

The public API matches :class:`typi3t_client.overlay.Overlay`, so the client
can swap one for the other. Rendering needs Pillow and numpy; when either is
missing :func:`available` returns ``False`` and the caller falls back to Tk.
"""

from __future__ import annotations

import ctypes
import os
import queue
import time
from ctypes import wintypes

from .theme import (
    BAR_GAP,
    BAR_MAX,
    BAR_WIDTH,
    BARS,
    BG,
    BG_TOP,
    BORDER,
    FG,
    MUTED,
    STATE_COLORS,
    format_elapsed,
    hex_rgb,
    state_color,
    state_label,
    truncate,
)

LOGICAL_WIDTH = 340
LOGICAL_HEIGHT = 66
LOGICAL_RADIUS = 20
LOGICAL_MARGIN = 28
LOGICAL_BOTTOM_EXTRA = 48
LOGICAL_PAD = 16

TITLE_FONT_PX = 14
DETAIL_FONT_PX = 12
DOT_RADIUS = 5
DOT_CY = 29
TITLE_Y = 6
DETAIL_Y = 35
BAR_CENTER_Y = 33
BAR_AREA = BARS * (BAR_WIDTH + BAR_GAP) - BAR_GAP

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_TIMER = 0x0113
WM_MOUSEACTIVATE = 0x0021
WM_NCHITTEST = 0x0084
WM_APP_DRAIN = 0x8001
MA_NOACTIVATE = 3
HTTRANSPARENT = -1

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
BLACKNESS = 0x00000042
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
DIB_RGB_COLORS = 0
TRANSPARENT = 1
DT_SINGLELINE = 0x00000020
DT_NOPREFIX = 0x00000800
DT_RTLREADING = 0x00020000
DT_END_ELLIPSIS = 0x00008000
FW_NORMAL = 400
FW_BOLD = 700
ANTIALIASED_QUALITY = 4


class PillUnavailable(RuntimeError):
    """Raised when the pill cannot be created on this platform."""


_DLLS: tuple | None = None


def _configure_dlls(user32, gdi32, kernel32) -> None:
    """Pin ctypes signatures so 64-bit handles are never truncated."""
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.SetTimer.argtypes = [
        wintypes.HWND,
        ctypes.c_size_t,
        wintypes.UINT,
        ctypes.c_void_p,
    ]
    user32.SetTimer.restype = ctypes.c_size_t
    user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
    user32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = ctypes.c_ssize_t
    user32.DefWindowProcW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.DrawTextW.argtypes = [
        wintypes.HDC,
        wintypes.LPCWSTR,
        ctypes.c_int,
        ctypes.POINTER(wintypes.RECT),
        wintypes.UINT,
    ]
    user32.DrawTextW.restype = ctypes.c_int
    user32.UpdateLayeredWindow.restype = wintypes.BOOL
    user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND,
        wintypes.HDC,
        ctypes.POINTER(wintypes.POINT),
        ctypes.POINTER(wintypes.SIZE),
        wintypes.HDC,
        ctypes.POINTER(wintypes.POINT),
        wintypes.COLORREF,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]

    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.c_void_p,
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.CreateCompatibleBitmap.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
    ]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.CreateFontW.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPCWSTR,
    ]
    gdi32.CreateFontW.restype = wintypes.HFONT
    gdi32.GetDeviceCaps.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.GetDeviceCaps.restype = ctypes.c_int
    gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
    gdi32.PatBlt.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
    ]
    gdi32.BitBlt.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
    ]
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int

    kernel32.GetModuleHandleW.restype = wintypes.HMODULE


def _dlls():
    global _DLLS
    if _DLLS is None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _configure_dlls(user32, gdi32, kernel32)
        _DLLS = (user32, gdi32, kernel32)
    return _DLLS


def available() -> bool:
    """True when the layered pill can run here (Windows + Pillow + numpy)."""
    if os.name != "nt":
        return False
    try:
        import numpy  # noqa: F401
        from PIL import Image  # noqa: F401
    except Exception:  # noqa: BLE001 - optional dependencies
        return False
    return True


def pill_geometry(
    screen_w: int, screen_h: int, scale: float = 1.0
) -> tuple[int, int, int, int]:
    """Return ``(x, y, width, height)`` for the pill on this screen."""
    scale = max(0.75, min(4.0, float(scale)))
    width = int(round(LOGICAL_WIDTH * scale))
    height = int(round(LOGICAL_HEIGHT * scale))
    x = max(0, (screen_w - width) // 2)
    y = max(0, screen_h - height - int(round((LOGICAL_MARGIN + LOGICAL_BOTTOM_EXTRA) * scale)))
    return x, y, width, height


def _rgba(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    r, g, b = hex_rgb(color)
    return r, g, b, max(0, min(255, int(alpha)))


def _rounded_mask(width: int, height: int, radius: int) -> "object":
    from PIL import Image, ImageDraw

    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, width - 1, height - 1), radius=radius, fill=255
    )
    return mask


def _backdrop_image(backdrop, width: int, height: int, scale: float):
    """Blur and darken a screen snapshot; fall back to a gradient."""
    from PIL import Image, ImageDraw, ImageFilter

    if backdrop is not None:
        image = backdrop.convert("RGB")
        if image.size != (width, height):
            image = image.resize((width, height))
        image = image.filter(ImageFilter.GaussianBlur(radius=max(1, int(18 * scale))))
        # Darken and cool the blur so text stays readable over any window; a
        # stronger scrim also hides the text of the window behind the pill.
        image = Image.blend(image, Image.new("RGB", image.size, (0, 0, 0)), 0.35)
        tint = Image.new("RGB", (width, height), hex_rgb(BG))
        image = Image.blend(image, tint, 0.72)
        return image

    gradient = Image.new("RGB", (width, height), hex_rgb(BG))
    draw = ImageDraw.Draw(gradient)
    top = hex_rgb(BG_TOP)
    bottom = hex_rgb(BG)
    for y in range(height):
        t = y / max(1, height - 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        draw.line((0, y, width, y), fill=color)
    return gradient


def _text_mask(
    width: int, height: int, scale: float, title: str, detail: str
):
    """Render white text on black with GDI and return a Pillow ``L`` mask.

    GDI (Uniscribe) shapes Persian/Arabic correctly, unlike Pillow without
    ``raqm``. Returns ``None`` off Windows or when any call fails.
    """
    if os.name != "nt":
        return None
    try:
        import numpy as np
        from PIL import Image
    except Exception:  # noqa: BLE001 - optional dependency
        return None

    user32, gdi32, _kernel32 = _dlls()

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", wintypes.DWORD * 3),
        ]

    info = BITMAPINFO()
    info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    info.bmiHeader.biWidth = width
    info.bmiHeader.biHeight = -height  # top-down
    info.bmiHeader.biPlanes = 1
    info.bmiHeader.biBitCount = 32
    info.bmiHeader.biCompression = 0

    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bits = ctypes.c_void_p()
    bitmap = gdi32.CreateDIBSection(
        mem, ctypes.byref(info), DIB_RGB_COLORS, ctypes.byref(bits), None, 0
    )
    if not bitmap or not bits:
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)
        return None

    old_bitmap = gdi32.SelectObject(mem, bitmap)
    fonts = []
    try:
        gdi32.PatBlt(mem, 0, 0, width, height, BLACKNESS)
        gdi32.SetBkMode(mem, TRANSPARENT)
        gdi32.SetTextColor(mem, 0x00FFFFFF)

        pad = int(round(LOGICAL_PAD * scale))
        text_x = pad + int(round(18 * scale))
        bars_left = width - pad - int(round(BAR_AREA * scale))
        right = bars_left - int(round(8 * scale))

        runs = [
            (title, TITLE_FONT_PX, FW_BOLD, TITLE_Y),
            (detail, DETAIL_FONT_PX, FW_NORMAL, DETAIL_Y),
        ]
        for text, size, weight, y in runs:
            if not text:
                continue
            font = gdi32.CreateFontW(
                -int(round(size * scale)),
                0,
                0,
                0,
                weight,
                0,
                0,
                0,
                1,
                0,
                0,
                ANTIALIASED_QUALITY,
                0,
                "Segoe UI",
            )
            if not font:
                continue
            fonts.append(font)
            previous = gdi32.SelectObject(mem, font)
            rect = wintypes.RECT(
                text_x,
                int(round(y * scale)),
                right,
                int(round((y + 20) * scale)),
            )
            flags = DT_SINGLELINE | DT_NOPREFIX | DT_RTLREADING | DT_END_ELLIPSIS
            user32.DrawTextW(mem, text, -1, ctypes.byref(rect), flags)
            gdi32.SelectObject(mem, previous)

        raw = ctypes.string_at(bits, width * height * 4)
        pixels = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 4)
        coverage = pixels[:, :, 0].copy()  # B channel; white text -> 255
        return Image.fromarray(coverage, mode="L")
    finally:
        for font in fonts:
            gdi32.DeleteObject(font)
        gdi32.SelectObject(mem, old_bitmap)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)


def render_pill(
    state: str,
    detail: str = "",
    level: float = 0.0,
    elapsed: float = 0.0,
    scale: float = 1.0,
    backdrop=None,
    size: tuple[int, int] | None = None,
):
    """Compose one RGBA frame of the pill and return a Pillow image."""
    from PIL import Image, ImageDraw

    scale = max(0.75, min(4.0, float(scale)))
    if size is None:
        size = (
            int(round(LOGICAL_WIDTH * scale)),
            int(round(LOGICAL_HEIGHT * scale)),
        )
    width, height = size
    state = state if state in STATE_COLORS else "idle"
    level = max(0.0, min(1.0, float(level or 0.0)))

    image = _backdrop_image(backdrop, width, height, scale).convert("RGBA")
    radius = int(round(LOGICAL_RADIUS * scale))
    mask = _rounded_mask(width, height, radius)
    # The backdrop is translucent glass rather than a solid card.
    image.putalpha(mask.point(lambda value: int(value * 0.92)))

    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (0, 0, width - 1, height - 1),
        radius=radius,
        outline=_rgba(BORDER, 210),
        width=max(1, int(round(scale))),
    )

    pad = int(round(LOGICAL_PAD * scale))
    dot_radius = int(round(DOT_RADIUS * scale))
    dot_cy = int(round(DOT_CY * scale))
    draw.ellipse(
        (
            pad,
            dot_cy - dot_radius,
            pad + 2 * dot_radius,
            dot_cy + dot_radius,
        ),
        fill=_rgba(state_color(state), 255),
    )

    active = int(level * BARS + 0.5)
    bar_width = max(1, int(round(BAR_WIDTH * scale)))
    bar_step = max(bar_width + 1, int(round((BAR_WIDTH + BAR_GAP) * scale)))
    bar_max = int(round(BAR_MAX * scale))
    bar_bottom = int(round(BAR_CENTER_Y * scale)) + bar_max // 2
    bars_left = width - pad - (BARS - 1) * bar_step - bar_width
    accent = _rgba(state_color(state), 255)
    dim = _rgba(BORDER, 230)
    for index in range(BARS):
        x0 = bars_left + index * bar_step
        bar_height = bar_max if index < active else max(2, int(round(4 * scale)))
        draw.rounded_rectangle(
            (x0, bar_bottom - bar_height, x0 + bar_width, bar_bottom),
            radius=max(1, bar_width // 2),
            fill=accent if index < active else dim,
        )

    if state == "recording" and not detail:
        detail = format_elapsed(elapsed)
    title = state_label(state)
    text = truncate(detail) if detail else ""
    mask_image = _text_mask(width, height, scale, title, text)
    if mask_image is not None:
        title_layer = Image.new("RGBA", (width, height), _rgba(FG, 245))
        detail_color = state_color(state) if state == "error" else MUTED
        detail_layer = Image.new("RGBA", (width, height), _rgba(detail_color, 235))
        image.paste(title_layer, (0, 0), mask_image)
        image.paste(detail_layer, (0, 0), mask_image)
    return image


def _premultiplied_bgra(image) -> bytes:
    import numpy as np

    pixels = np.asarray(image.convert("RGBA"), dtype=np.uint32)
    alpha = pixels[:, :, 3]
    red = (pixels[:, :, 0] * alpha + 127) // 255
    green = (pixels[:, :, 1] * alpha + 127) // 255
    blue = (pixels[:, :, 2] * alpha + 127) // 255
    out = np.empty(pixels.shape, dtype=np.uint8)
    out[:, :, 0] = blue.astype(np.uint8)
    out[:, :, 1] = green.astype(np.uint8)
    out[:, :, 2] = red.astype(np.uint8)
    out[:, :, 3] = alpha.astype(np.uint8)
    return out.tobytes()


class Pill:
    """Layered glass pill. Thread-safe; call :meth:`run` on the main thread."""

    _instances: dict[int, "Pill"] = {}

    def __init__(
        self,
        level_source=None,
        autohide_ms: int = 2600,
        backdrop: bool = True,
    ) -> None:
        if os.name != "nt":
            raise PillUnavailable("the pill overlay is Windows only")
        if not available():
            raise PillUnavailable("Pillow and numpy are required for the pill overlay")

        self._queue: queue.Queue = queue.Queue()
        self._level_source = level_source
        self._autohide_ms = max(0, int(autohide_ms))
        self._use_backdrop = bool(backdrop)
        self._state = "idle"
        self._detail = ""
        self._started_at: float | None = None
        self._deadline: float | None = None
        self._closed = False
        self._hwnd: int | None = None
        self._scale = 1.0
        self._backdrop_image = None
        self._last_frame = 0.0
        self._window_cache: dict[str, object] = {}

        self._user32, self._gdi32, self._kernel32 = _dlls()
        self._wndproc_type = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t,
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        )
        self._wndproc = self._wndproc_type(self._on_message)
        self._enable_dpi_awareness()

    # -- thread-safe API -------------------------------------------------

    @property
    def state(self) -> str:
        return self._state

    @property
    def detail(self) -> str:
        return self._detail

    def show(self, state: str, detail: str = "") -> None:
        self._queue.put(("show", (state, detail)))
        self._wake()

    def hide(self) -> None:
        self._queue.put(("hide", None))
        self._wake()

    def close(self) -> None:
        self._queue.put(("close", None))
        self._wake()

    def run(self) -> None:
        if self._closed:
            return
        self._create_window()
        self._drain()
        try:
            message = wintypes.MSG()
            while True:
                result = self._user32.GetMessageW(ctypes.byref(message), None, 0, 0)
                if result <= 0:
                    break
                self._user32.TranslateMessage(ctypes.byref(message))
                self._user32.DispatchMessageW(ctypes.byref(message))
        finally:
            self._closed = True
            self._destroy_window()

    # -- setup -----------------------------------------------------------

    def _enable_dpi_awareness(self) -> None:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001 - older Windows
            try:
                self._user32.SetProcessDPIAware()
            except Exception:  # noqa: BLE001
                pass
        try:
            self._scale = max(1.0, self._user32.GetDpiForSystem() / 96.0)
        except Exception:  # noqa: BLE001
            try:
                screen = self._user32.GetDC(None)
                dpi = self._gdi32.GetDeviceCaps(screen, 88)  # LOGPIXELSX
                self._user32.ReleaseDC(None, screen)
                self._scale = max(1.0, dpi / 96.0)
            except Exception:  # noqa: BLE001
                self._scale = 1.0

    def _create_window(self) -> None:
        user32 = self._user32
        kernel32 = self._kernel32
        screen_w = user32.GetSystemMetrics(0)
        screen_h = user32.GetSystemMetrics(1)
        x, y, width, height = pill_geometry(screen_w, screen_h, self._scale)

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.UINT),
                ("style", wintypes.UINT),
                ("lpfnWndProc", self._wndproc_type),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
                ("hIconSm", wintypes.HICON),
            ]

        hinstance = kernel32.GetModuleHandleW(None)
        class_name = "typi3t_pill"
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinstance
        wc.lpszClassName = class_name
        user32.RegisterClassExW(ctypes.byref(wc))

        ex_style = WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST
        hwnd = user32.CreateWindowExW(
            ex_style,
            class_name,
            "typi3t",
            WS_POPUP,
            x,
            y,
            width,
            height,
            None,
            None,
            hinstance,
            None,
        )
        if not hwnd:
            raise PillUnavailable("cannot create the layered pill window")
        self._hwnd = int(hwnd)
        self._x, self._y, self._width, self._height = x, y, width, height
        self._instances[self._hwnd] = self
        user32.SetTimer(hwnd, 1, 50, None)
        user32.ShowWindow(hwnd, SW_HIDE)
        self._render_frame(force=True)

    def _destroy_window(self) -> None:
        if self._hwnd is None:
            return
        try:
            self._user32.KillTimer(self._hwnd, 1)
            self._user32.DestroyWindow(self._hwnd)
        except Exception:  # noqa: BLE001
            pass
        self._instances.pop(self._hwnd, None)
        self._hwnd = None
        self._window_cache.clear()

    # -- message loop ----------------------------------------------------

    def _on_message(self, hwnd, msg, wparam, lparam) -> int:
        try:
            if msg == WM_APP_DRAIN:
                self._drain()
                return 0
            if msg == WM_TIMER:
                self._tick()
                return 0
            if msg == WM_CLOSE:
                self._closed = True
                self._destroy_window()
                self._user32.PostQuitMessage(0)
                return 0
            if msg == WM_MOUSEACTIVATE:
                return MA_NOACTIVATE
            if msg == WM_NCHITTEST:
                return HTTRANSPARENT
            if msg == WM_DESTROY:
                self._user32.PostQuitMessage(0)
                return 0
        except Exception:  # noqa: BLE001 - never kill the dictation app
            try:
                self.hide()
            except Exception:  # noqa: BLE001
                pass
        return self._user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _wake(self) -> None:
        if self._hwnd is not None:
            try:
                self._user32.PostMessageW(self._hwnd, WM_APP_DRAIN, 0, 0)
            except Exception:  # noqa: BLE001
                pass

    def _drain(self) -> None:
        try:
            while True:
                command, payload = self._queue.get_nowait()
                if command == "show":
                    self._apply_show(*payload)
                elif command == "hide":
                    self._apply_hide()
                elif command == "close":
                    self._closed = True
                    self._user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
                    return
        except queue.Empty:
            pass

    def _apply_show(self, state: str, detail: str) -> None:
        state = state if state in STATE_COLORS else "idle"
        if state == "idle":
            self._apply_hide()
            return
        if self._state != state:
            self._started_at = time.monotonic()
            self._deadline = None
        self._state = state
        self._detail = detail
        if self._backdrop_image is None:
            self._capture_backdrop()
        self._render_frame(force=True)
        self._user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
        if self._autohide_ms and state in ("done", "error"):
            self._deadline = time.monotonic() + self._autohide_ms / 1000.0

    def _apply_hide(self) -> None:
        self._state = "idle"
        self._detail = ""
        self._started_at = None
        self._deadline = None
        self._backdrop_image = None
        if self._hwnd is not None:
            self._user32.ShowWindow(self._hwnd, SW_HIDE)

    def _tick(self) -> None:
        if self._hwnd is None:
            return
        if self._state == "idle":
            return
        if self._deadline is not None and time.monotonic() >= self._deadline:
            self._apply_hide()
            return
        if self._state == "recording":
            self._render_frame(force=False)

    # -- rendering -------------------------------------------------------

    def _level(self) -> float:
        if self._level_source is None:
            return 0.0
        try:
            return max(0.0, min(1.0, float(self._level_source())))
        except Exception:  # noqa: BLE001 - never break the UI loop
            return 0.0

    def _capture_backdrop(self) -> None:
        if not self._use_backdrop:
            self._backdrop_image = None
            return
        try:
            self._backdrop_image = capture_screen(
                self._x, self._y, self._width, self._height
            )
        except Exception:  # noqa: BLE001 - plain gradient is a fine fallback
            self._backdrop_image = None

    def _render_frame(self, force: bool) -> None:
        now = time.monotonic()
        if not force and now - self._last_frame < 0.04:
            return
        self._last_frame = now
        elapsed = now - (self._started_at or now) if self._state == "recording" else 0.0
        image = render_pill(
            self._state,
            self._detail,
            level=self._level(),
            elapsed=elapsed,
            scale=self._scale,
            backdrop=self._backdrop_image,
            size=(self._width, self._height),
        )
        self._present(image)

    def _present(self, image) -> None:
        user32 = self._user32
        gdi32 = self._gdi32

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        class BITMAPINFO(ctypes.Structure):
            _fields_ = [
                ("bmiHeader", BITMAPINFOHEADER),
                ("bmiColors", wintypes.DWORD * 3),
            ]

        class BLENDFUNCTION(ctypes.Structure):
            _fields_ = [
                ("BlendOp", ctypes.c_ubyte),
                ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte),
                ("AlphaFormat", ctypes.c_ubyte),
            ]

        width, height = image.size
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0

        hdc_screen = user32.GetDC(None)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        bits = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(
            hdc_mem, ctypes.byref(info), DIB_RGB_COLORS, ctypes.byref(bits), None, 0
        )
        if not bitmap or not bits:
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(None, hdc_screen)
            return
        old = gdi32.SelectObject(hdc_mem, bitmap)
        try:
            payload = _premultiplied_bgra(image)
            ctypes.memmove(bits, payload, len(payload))
            size = wintypes.SIZE(width, height)
            source = wintypes.POINT(0, 0)
            destination = wintypes.POINT(self._x, self._y)
            blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
            user32.UpdateLayeredWindow(
                self._hwnd,
                hdc_screen,
                ctypes.byref(destination),
                ctypes.byref(size),
                hdc_mem,
                ctypes.byref(source),
                0,
                ctypes.byref(blend),
                ULW_ALPHA,
            )
        finally:
            gdi32.SelectObject(hdc_mem, old)
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(None, hdc_screen)


def capture_screen(x: int, y: int, width: int, height: int):
    """Return a Pillow RGB image of the screen area (Windows only)."""
    from PIL import Image

    user32, gdi32, _kernel32 = _dlls()

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", wintypes.DWORD * 3),
        ]

    import numpy as np

    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
    old = gdi32.SelectObject(mem, bitmap)
    try:
        gdi32.BitBlt(
            mem, 0, 0, width, height, screen, x, y, SRCCOPY | CAPTUREBLT
        )
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0
        buffer = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(
            mem, bitmap, 0, height, buffer, ctypes.byref(info), DIB_RGB_COLORS
        )
        pixels = np.frombuffer(buffer.raw, dtype=np.uint8).reshape(height, width, 4)
        rgb = pixels[:, :, [2, 1, 0]].copy()
        return Image.fromarray(rgb, mode="RGB")
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)
