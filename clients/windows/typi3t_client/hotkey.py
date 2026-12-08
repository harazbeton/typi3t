"""Global hotkey (toggle) via RegisterHotKey on Windows."""

from __future__ import annotations

import ctypes
import logging
import os
import re
import threading

try:  # pragma: no cover - wintypes is Windows only
    from ctypes import wintypes
except (ImportError, ValueError):  # pragma: no cover
    wintypes = None  # type: ignore[assignment]

LOG = logging.getLogger("typi3t.hotkey")

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_PRIOR = 0x21
VK_NEXT = 0x22
VK_END = 0x23
VK_HOME = 0x24
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_INSERT = 0x2D
VK_DELETE = 0x2E

_NAMED_KEYS = {
    "space": VK_SPACE,
    "enter": VK_RETURN,
    "return": VK_RETURN,
    "tab": VK_TAB,
    "escape": VK_ESCAPE,
    "esc": VK_ESCAPE,
    "backspace": VK_BACK,
    "insert": VK_INSERT,
    "delete": VK_DELETE,
    "home": VK_HOME,
    "end": VK_END,
    "pageup": VK_PRIOR,
    "pagedown": VK_NEXT,
    "left": VK_LEFT,
    "right": VK_RIGHT,
    "up": VK_UP,
    "down": VK_DOWN,
}

_MODIFIERS = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "windows": MOD_WIN,
    "super": MOD_WIN,
    "meta": MOD_WIN,
}


class HotkeyError(RuntimeError):
    """Raised when a hotkey cannot be parsed or registered."""


def _key_to_vk(name: str) -> int:
    key = name.strip().lower()
    if key in _NAMED_KEYS:
        return _NAMED_KEYS[key]

    if len(key) == 1:
        if "a" <= key <= "z" or "0" <= key <= "9":
            return ord(key.upper())

    match = re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", key)
    if match:
        return 0x6F + int(match.group(1))  # VK_F1 == 0x70

    raise HotkeyError("unknown key: %r" % name)


def parse_hotkey(spec: str) -> tuple[int, int]:
    """Parse ``ctrl+alt+space`` into ``(modifiers, virtual_key)``."""
    parts = [part for part in re.split(r"\s*\+\s*", spec.strip()) if part]
    if not parts:
        raise HotkeyError("hotkey is empty")

    modifiers = 0
    key: int | None = None

    for part in parts:
        low = part.lower()
        if low in _MODIFIERS:
            modifiers |= _MODIFIERS[low]
            continue
        if key is not None:
            raise HotkeyError("hotkey has more than one key: %r" % spec)
        key = _key_to_vk(part)

    if key is None:
        raise HotkeyError("hotkey must contain a key: %r" % spec)
    if modifiers == 0:
        raise HotkeyError("hotkey must contain at least one modifier: %r" % spec)

    return modifiers, key


class HotkeyListener:
    """Background thread that turns a global hotkey into toggle callbacks."""

    def __init__(self, spec: str, callback, hotkey_id: int = 0x5459):
        self.spec = spec
        self.modifiers, self.virtual_key = parse_hotkey(spec)
        self._callback = callback
        self._hotkey_id = hotkey_id
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._start_error: BaseException | None = None

    def start(self, timeout: float = 2.0) -> "HotkeyListener":
        if os.name != "nt":
            raise HotkeyError("global hotkeys are only implemented on Windows")

        if self._thread is not None and self._thread.is_alive():
            raise HotkeyError("hotkey listener is already running")

        self._ready.clear()
        self._start_error = None
        self._thread = threading.Thread(
            target=self._run,
            name="typi3t-hotkey",
            daemon=True,
        )
        self._thread.start()

        if not self._ready.wait(timeout):
            raise HotkeyError("hotkey listener did not start in time")
        if self._start_error is not None:
            raise HotkeyError(str(self._start_error)) from self._start_error
        return self

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = int(kernel32.GetCurrentThreadId())

        registered = user32.RegisterHotKey(
            None,
            self._hotkey_id,
            self.modifiers | MOD_NOREPEAT,
            self.virtual_key,
        )
        if not registered:
            self._start_error = OSError(
                "RegisterHotKey failed; the hotkey is probably already in use (error %d)"
                % ctypes.get_last_error()
            )
            self._ready.set()
            return

        self._ready.set()
        message = wintypes.MSG()

        try:
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if message.message == WM_HOTKEY and int(message.wParam) == self._hotkey_id:
                    try:
                        self._callback()
                    except Exception:  # noqa: BLE001 - keep the hotkey loop alive
                        LOG.exception("hotkey callback failed")
        finally:
            user32.UnregisterHotKey(None, self._hotkey_id)
            self._thread_id = None

    def stop(self, timeout: float = 2.0) -> None:
        thread_id = self._thread_id
        if thread_id is not None:
            ctypes.windll.user32.PostThreadMessageW(thread_id, WM_QUIT, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
