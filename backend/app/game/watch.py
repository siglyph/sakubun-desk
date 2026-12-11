"""Auto-watch: notice when the text in the region has changed and then stopped changing."""
from __future__ import annotations

import threading
import time
from typing import Callable


def thumbnail(image):
    """A small grayscale copy; comparing these is cheap and ignores single-pixel noise."""
    return image.convert("L").resize((96, 32))


def changed(a, b, per_pixel: int = 24, share: float = 0.006) -> bool:
    """True when more than `share` of the pixels differ by more than `per_pixel` levels."""
    from PIL import ImageChops
    hist = ImageChops.difference(a, b).histogram()
    return sum(hist[per_pixel + 1:]) > share * a.size[0] * a.size[1]


class ChangeDetector:
    """Feed it frames; it answers True once per new picture, after that picture has held still.

    Game text usually types out letter by letter. Waiting for stillness means one read of the
    finished line instead of a dozen reads of half-lines.
    """

    def __init__(self, settle: float = 0.7):
        self.settle = settle
        self._last = None                # the newest frame
        self._still_since = 0.0
        self._read = None                # the frame that was last handed to OCR

    def feed(self, thumb, now: float) -> bool:
        if self._last is None or changed(thumb, self._last):
            self._last, self._still_since = thumb, now
            return False
        if now - self._still_since < self.settle:
            return False
        if self._read is not None and not changed(thumb, self._read):
            return False
        self._read = thumb
        return True


class Watcher(threading.Thread):
    def __init__(self, grab: Callable[[], object], on_new: Callable[[object], None], interval: float = 0.5, settle: float = 0.7):
        super().__init__(daemon=True, name="game-watch")
        self._grab, self._on_new, self._interval = grab, on_new, interval
        self._detector = ChangeDetector(settle)
        self._stop = threading.Event()

    def run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                image = self._grab()
                if image is not None and self._detector.feed(thumbnail(image), time.monotonic()):
                    self._on_new(image)
            except Exception:
                pass                     # a failed grab (game switching display mode) should not end the watch

    def stop(self) -> None:
        self._stop.set()
