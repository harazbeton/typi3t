"""Text injection on Windows via SendInput with a clipboard fallback."""

from __future__ import annotations

import ctypes
import os
import threading

WINDOWS = os.name == "nt"

if WINDOWS:  # pragma: no cover - platform specific
    from ctypes import wintypes

    _ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", _ULONG_PTR),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", _ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    class GUITHREADINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("hwndActive", wintypes.HWND),
            ("hwndFocus", wintypes.HWND),
            ("hwndCapture", wintypes.HWND),
            ("hwndMenuOwner", wintypes.HWND),
            ("hwndMoveSize", wintypes.HWND),
            ("hwndCaret", wintypes.HWND),
            ("rcCaret", wintypes.RECT),
        ]

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

CF_TEXT = 1
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
EM_GETPASSWORDCHAR = 0x00D2
SMTO_ABORTIFHUNG = 0x0002

VK_CONTROL = 0x11
VK_MENU = 0x12
VK_SHIFT = 0x10
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_V = 0x56
VK_RETURN = 0x0D
VK_TAB = 0x09

MODIFIER_KEYS = (VK_CONTROL, VK_MENU, VK_SHIFT, VK_LWIN, VK_RWIN)

_SENSITIVE_CLASS_PARTS = (
    "passwordbox",
    "credential",
    "logonui",
    "sas window",
    "security",
)

_libs_cache: dict[str, object] = {}


class InjectionError(RuntimeError):
    """Raised when text cannot be injected."""

    def __init__(self, message: str, code: str = "INJECTION_FAILED") -> None:
        super().__init__(message)
        self.code = code


def _libs():
    if not WINDOWS:
        raise InjectionError("text injection is only implemented on Windows")

    if _libs_cache:
        return _libs_cache["user32"], _libs_cache["kernel32"]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT

    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GUITHREADINFO)]
    user32.GetGUIThreadInfo.restype = wintypes.BOOL
    user32.SendMessageTimeoutW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.POINTER(_ULONG_PTR),
    ]
    user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
    user32.EnumClipboardFormats.restype = wintypes.UINT

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HANDLE]
    kernel32.GlobalFree.restype = wintypes.HANDLE

    _libs_cache["user32"] = user32
    _libs_cache["kernel32"] = kernel32
    return user32, kernel32


def keyboard_events(text: str) -> list[tuple[int, int, int]]:
    """Translate text into ``(virtual_key, scan_code, flags)`` key events.

    Returns key-down/key-up pairs, including one pair per UTF-16 code unit so
    characters outside the BMP are sent correctly.
    """
    events: list[tuple[int, int, int]] = []
    for char in text.replace("\r\n", "\n"):
        if char == "\n":
            events.append((VK_RETURN, 0, 0))
            events.append((VK_RETURN, 0, KEYEVENTF_KEYUP))
            continue
        if char == "\t":
            events.append((VK_TAB, 0, 0))
            events.append((VK_TAB, 0, KEYEVENTF_KEYUP))
            continue
        encoded = char.encode("utf-16-le")
        for index in range(0, len(encoded), 2):
            unit = int.from_bytes(encoded[index : index + 2], "little")
            events.append((0, unit, KEYEVENTF_UNICODE))
            events.append((0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
    return events


def _make_inputs(events: list[tuple[int, int, int]]):
    array = (INPUT * len(events))()
    for index, (virtual_key, scan_code, flags) in enumerate(events):
        array[index].type = INPUT_KEYBOARD
        item = array[index].ki
        item.wVk = virtual_key
        item.wScan = scan_code
        item.dwFlags = flags
        item.time = 0
        item.dwExtraInfo = 0
    return array


def send_text_sendinput(text: str, batch_events: int = 256) -> int:
    """Type ``text`` into the focused control using ``SendInput``."""
    if not text:
        return 0
    if not WINDOWS:
        raise InjectionError("text injection is only implemented on Windows")
    if batch_events < 2 or batch_events % 2:
        raise InjectionError("batch_events must be an even number >= 2")

    user32, _ = _libs()
    events = keyboard_events(text)
    sent_events = 0

    for start in range(0, len(events), batch_events):
        chunk = events[start : start + batch_events]
        array = _make_inputs(chunk)
        sent = user32.SendInput(len(chunk), array, ctypes.sizeof(INPUT))
        if sent != len(chunk):
            error = ctypes.get_last_error()
            raise InjectionError(
                "SendInput failed after %d/%d events (error %d)"
                % (sent_events + sent, len(events), error)
            )
        sent_events += sent

    return len(text.replace("\r\n", "\n"))


def _open_clipboard(user32, attempts: int = 5) -> None:
    for _ in range(attempts):
        if user32.OpenClipboard(None):
            return
        threading.Event().wait(0.02)
    raise InjectionError("cannot open the clipboard")


def get_clipboard_text() -> str | None:
    """Return the current clipboard text, or ``None`` when it is not text."""
    if not WINDOWS:
        return None
    user32, kernel32 = _libs()
    _open_clipboard(user32)
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return None
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text: str) -> None:
    """Replace the clipboard with ``text``."""
    if not WINDOWS:
        raise InjectionError("the clipboard is only implemented on Windows")
    user32, kernel32 = _libs()
    payload = (text + "\x00").encode("utf-16-le")
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
    if not handle:
        raise InjectionError("GlobalAlloc failed for the clipboard payload")

    pointer = kernel32.GlobalLock(handle)
    if not pointer:
        kernel32.GlobalFree(handle)
        raise InjectionError("GlobalLock failed for the clipboard payload")

    try:
        ctypes.memmove(pointer, payload, len(payload))
    finally:
        kernel32.GlobalUnlock(handle)

    _open_clipboard(user32)
    try:
        if not user32.EmptyClipboard():
            kernel32.GlobalFree(handle)
            raise InjectionError("EmptyClipboard failed")
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)
            raise InjectionError("SetClipboardData failed")
    finally:
        user32.CloseClipboard()


def send_ctrl_v() -> None:
    """Send a Ctrl+V key combination."""
    user32, _ = _libs()
    events = [
        (VK_CONTROL, 0, 0),
        (VK_V, 0, 0),
        (VK_V, 0, KEYEVENTF_KEYUP),
        (VK_CONTROL, 0, KEYEVENTF_KEYUP),
    ]
    array = _make_inputs(events)
    sent = user32.SendInput(len(events), array, ctypes.sizeof(INPUT))
    if sent != len(events):
        raise InjectionError(
            "Ctrl+V failed (%d/%d events, error %d)"
            % (sent, len(events), ctypes.get_last_error())
        )


def release_modifiers() -> None:
    """Logically release Ctrl/Alt/Shift/Win before typing.

    Push-to-talk keeps modifiers physically down while speech segments are
    typed. Many controls drop Unicode input while Ctrl/Alt are held, so the
    client sends modifier key-ups first; the user's physical release later is
    harmless.
    """
    if not WINDOWS:
        return
    user32, _ = _libs()
    events = [(vk, 0, KEYEVENTF_KEYUP) for vk in MODIFIER_KEYS]
    array = _make_inputs(events)
    user32.SendInput(len(events), array, ctypes.sizeof(INPUT))


def clipboard_text_preserved() -> bool:
    """Whether the clipboard content can be restored after a paste.

    The clipboard can hold images, files or HTML; ``GetClipboardData`` only
    gives us text, so restoring after overwriting non-text data would lose it.
    Returns ``True`` when the clipboard is empty or text-only.
    """
    if not WINDOWS:
        return False
    user32, _ = _libs()
    _open_clipboard(user32)
    try:
        formats: list[int] = []
        value = 0
        while len(formats) < 64:
            value = user32.EnumClipboardFormats(value)
            if not value:
                break
            formats.append(int(value))
    finally:
        user32.CloseClipboard()

    if not formats:
        return True
    return CF_UNICODETEXT in formats or CF_TEXT in formats


def paste_text(
    text: str,
    restore: bool = True,
    restore_delay: float = 0.6,
) -> None:
    """Put ``text`` on the clipboard and paste it with Ctrl+V."""
    previous = get_clipboard_text() if restore else None
    set_clipboard_text(text)
    try:
        send_ctrl_v()
    except Exception:
        if previous is not None:
            _restore_clipboard(previous)
        raise

    if restore and previous is not None:
        timer = threading.Timer(restore_delay, _restore_clipboard, args=(previous,))
        timer.daemon = True
        timer.start()


def _restore_clipboard(text: str) -> None:
    try:
        set_clipboard_text(text)
    except InjectionError:
        pass


def _window_class_name(hwnd) -> str:
    user32, _ = _libs()
    buffer = ctypes.create_unicode_buffer(256)
    length = user32.GetClassNameW(hwnd, buffer, len(buffer))
    return buffer.value[:length] if length else ""


def _window_title(hwnd) -> str:
    user32, _ = _libs()
    buffer = ctypes.create_unicode_buffer(512)
    length = user32.GetWindowTextW(hwnd, buffer, len(buffer))
    return buffer.value[:length] if length else ""


def foreground_info() -> dict:
    """Describe the foreground window (used by diagnostics and tests)."""
    if not WINDOWS:
        return {"hwnd": 0, "class": "", "title": "", "sensitive": False}

    user32, _ = _libs()
    hwnd = user32.GetForegroundWindow()
    return {
        "hwnd": int(hwnd or 0),
        "class": _window_class_name(hwnd) if hwnd else "",
        "title": _window_title(hwnd) if hwnd else "",
        "sensitive": is_foreground_sensitive(),
    }


def is_foreground_sensitive() -> bool:
    """Best-effort check that the focused control must not receive text."""
    if not WINDOWS:
        return False

    user32, _ = _libs()
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        # No foreground window usually means the secure desktop (UAC/logon).
        return True

    class_name = _window_class_name(hwnd).lower()
    if any(part in class_name for part in _SENSITIVE_CLASS_PARTS):
        return True

    thread_id = user32.GetWindowThreadProcessId(hwnd, None)
    info = GUITHREADINFO()
    info.cbSize = ctypes.sizeof(GUITHREADINFO)
    if not user32.GetGUIThreadInfo(thread_id, ctypes.byref(info)):
        return False

    focus = info.hwndFocus
    if not focus:
        return False

    result = _ULONG_PTR()
    ok = user32.SendMessageTimeoutW(
        focus,
        EM_GETPASSWORDCHAR,
        0,
        0,
        SMTO_ABORTIFHUNG,
        100,
        ctypes.byref(result),
    )
    return bool(ok) and result.value != 0


def inject_text(
    text: str,
    method: str = "sendinput",
    check_sensitive: bool = True,
) -> int:
    """Inject ``text`` into the focused control and return the character count."""
    if not text:
        return 0
    if not WINDOWS:
        raise InjectionError("text injection is only implemented on Windows")

    if check_sensitive and is_foreground_sensitive():
        raise InjectionError(
            "the focused control is a password or protected field",
            code="TARGET_SENSITIVE",
        )

    if method == "sendinput":
        return send_text_sendinput(text)
    if method == "clipboard":
        if not clipboard_text_preserved():
            # An image/file is on the clipboard; overwriting it would lose it.
            return send_text_sendinput(text)
        paste_text(text)
        return len(text.replace("\r\n", "\n"))

    raise InjectionError("unknown injection method: %r" % (method,))
