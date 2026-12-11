"""A global hotkey that works while the game has focus (Windows only)."""
from __future__ import annotations

import sys
import threading
from typing import Callable

MODIFIERS = {"alt": 0x0001, "ctrl": 0x0002, "control": 0x0002, "shift": 0x0004, "win": 0x0008}
NAMED_KEYS = {"space": 0x20, "pause": 0x13, "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23,
              "pageup": 0x21, "pagedown": 0x22, "printscreen": 0x2C, "scrolllock": 0x91}
MOD_NOREPEAT, WM_HOTKEY, WM_QUIT = 0x4000, 0x0312, 0x0012


def parse(combo: str) -> tuple[int, int]:
    """'ctrl+shift+j' -> (modifier flags, virtual-key code). Raises ValueError if it cannot be read."""
    mods, key = 0, None
    for part in (p.strip().lower() for p in combo.split("+")):
        if part in MODIFIERS:
            mods |= MODIFIERS[part]
        elif key is not None or not part:
            raise ValueError(f"“{combo}” is not a key combination")
        elif len(part) == 1 and (part.isascii() and part.isalnum()):
            key = ord(part.upper())
        elif part in NAMED_KEYS:
            key = NAMED_KEYS[part]
        elif part[0] == "f" and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            key = 0x6F + int(part[1:])
        else:
            raise ValueError(f"“{part}” is not a key this app can listen for")
    if key is None:
        raise ValueError(f"“{combo}” needs a key, such as ctrl+shift+j or f9")
    return mods, key


def supported() -> bool:
    return sys.platform == "win32"


class Hotkey(threading.Thread):
    """Registers the combination with Windows and calls `on_press` each time it is pressed."""

    def __init__(self, combo: str, on_press: Callable[[], None]):
        super().__init__(daemon=True, name="game-hotkey")
        self._mods, self._key = parse(combo)
        self._on_press = on_press
        self._thread_id = 0
        self.error = ""
        self._ready = threading.Event()

    def run(self) -> None:
        import ctypes
        from ctypes import wintypes
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, 1, self._mods | MOD_NOREPEAT, self._key):
            self.error = "Windows refused the hotkey; another program is probably using it."
            self._ready.set()
            return
        self._ready.set()
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:     # do the slow capture elsewhere so presses are never missed
                    threading.Thread(target=self._on_press, daemon=True).start()
        finally:
            user32.UnregisterHotKey(None, 1)

    def wait_ready(self, timeout: float = 2.0) -> str:
        self._ready.wait(timeout)
        return self.error

    def stop(self) -> None:
        if self._thread_id:
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
