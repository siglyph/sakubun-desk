"""Clipboard listening: text hookers (Textractor and friends) copy each game line to the clipboard."""
from __future__ import annotations

import importlib.util
import threading
from typing import Callable


def default_reader() -> Callable[[], str] | None:
    if importlib.util.find_spec("pyperclip") is None:
        return None
    import pyperclip
    return pyperclip.paste


class ClipboardListener(threading.Thread):
    def __init__(self, read: Callable[[], str], on_text: Callable[[str], None], interval: float = 0.4):
        super().__init__(daemon=True, name="game-clipboard")
        self._read, self._on_text, self._interval = read, on_text, interval
        self._stop = threading.Event()

    def run(self) -> None:
        try:
            last = self._read()          # whatever is already on the clipboard is not a game line
        except Exception:
            last = None
        while not self._stop.wait(self._interval):
            try:
                text = self._read()
            except Exception:
                continue
            if text and text != last:
                last = text
                self._on_text(text)

    def stop(self) -> None:
        self._stop.set()
