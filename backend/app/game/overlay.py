"""Live overlay: point at text in a running game and a card under it says what it means.

A hotkey (default Ctrl+Shift+L) turns it on and off on the gaming PC. While it is on, the server follows
the mouse pointer. When the pointer rests for a moment, it screenshots the area around the pointer, finds
the line of text under it (and the lines that belong with it) with Scene mode's text finder, reads them
with manga-ocr, and shows a small card just below the text: the words with furigana, what each one means,
and the grammar patterns in it. The game keeps running and keeps every click: nothing covers the text,
and the card never takes the keyboard focus. Moving away hides the card.

Text that was read before is remembered by what it looks like, so pointing at it again is instant, and
the text under a card is re-checked every second, so the card follows dialogue as it moves on.

It only takes screenshots and shows its own window; it never touches the game's process. Some anti-cheat
systems still dislike other programs' windows over a game, so it is meant for games without anti-cheat.
The card itself is drawn by a separate window program (overlay_window.py).
"""
from __future__ import annotations

import sys
import threading
import time
from collections import OrderedDict
from statistics import median

from .. import analyzer, reading
from .scene import group_lines

DWELL = 0.3           # seconds the pointer has to rest before the text under it is read
HIDE_AFTER = 0.35     # seconds off the text (and off the card) before the card goes away
RECHECK = 1.0         # how often the text under a card is checked for a change
MOVE = 6              # pixels of pointer movement that count as moving
AREA = (0.6, 0.35)    # the area searched around the pointer, as a share of the monitor's width and height
POLL = 0.04           # seconds between looks at the pointer
REMEMBER = 300        # pieces of text remembered by their look
THUMB = (96, 20)      # size of the small grey picture that a piece of text is recognized by
SAME = 9.0            # average brightness difference (0-255) below which two pictures count as the same text


def thumb(image) -> bytes:
    return image.convert("L").resize(THUMB).tobytes()


def same(a: bytes, b: bytes) -> bool:
    return len(a) == len(b) and sum(abs(x - y) for x, y in zip(a, b)) / max(1, len(a)) <= SAME


def inside(rect, x: float, y: float, margin: float = 0) -> bool:
    return bool(rect) and rect[0] - margin <= x <= rect[2] + margin and rect[1] - margin <= y <= rect[3] + margin


class Pointer:
    """Where the mouse pointer is, in screen pixels (the same pixels as the screenshots). Windows only."""

    def __init__(self):
        self._ready = False

    def problem(self) -> str:
        return "" if sys.platform == "win32" else "the overlay works only when the server runs on Windows"

    def __call__(self) -> tuple[int, int]:
        import ctypes
        from ctypes import wintypes
        if not self._ready:
            # Count in real pixels on every monitor, like the screenshots do, whatever the display scaling.
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except (AttributeError, OSError):
                pass
            self._ready = True
        point = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
        return point.x, point.y


class Overlay:
    """Follows the pointer while the overlay is on, and keeps the card in step with the text under it."""

    def __init__(self, hub, finder, window, pointer=None, clock=time.monotonic, background=True):
        self.hub = hub
        self.finder = finder
        self.window = window                      # overlay_window.OverlayWindow, or a stand-in
        self.pointer = pointer or Pointer()
        self.clock = clock
        self.background = background              # False in tests: reads happen inside step()
        self.active = False
        self.shown: dict | None = None            # the text the card is showing
        self.card_rect = None                     # where the card window is, once placed
        self.error = ""
        self._remembered: OrderedDict[int, dict] = OrderedDict()
        self._next_id = 1
        self._seq = 0
        self._busy = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._at = None                           # where the pointer settled
        self._moved_at = 0.0
        self._tried = None                        # where the last read was made, so it isn't repeated
        self._left_at = None
        self._checked_at = 0.0
        self._monitors: list[dict] = []
        self._monitors_at = -1e9
        if hasattr(window, "on_placed"):
            window.on_placed = self._placed

    # ---- what can run ----
    def problem(self) -> str:
        pointer_problem = self.pointer.problem() if hasattr(self.pointer, "problem") else ""
        return (pointer_problem or self.hub.screen.available() or self.finder.available() or self.hub.engine.available()
                or (self.window.problem() if self.window else "the card window is missing"))

    # ---- on and off ----
    def toggle(self) -> None:
        self.set_active(not self.active)

    def set_active(self, on: bool) -> None:
        if on and not self.active:
            missing = self.problem()
            if missing:
                self.hub._say(f"The overlay can't start: {missing}.")
                return
            self.window.start()
            self.active = True
            self._stop.clear()
            self._at, self._tried, self._left_at = None, None, None
            if self.background:
                self._thread = threading.Thread(target=self._run, daemon=True, name="overlay")
                self._thread.start()
        elif not on and self.active:
            self.active = False
            self._stop.set()
            self._hide()
        self.hub._publish({"type": "status", "status": self.hub.status()})

    def stop(self) -> None:
        self.set_active(False)
        if self.window:
            self.window.stop()

    def _run(self) -> None:
        while not self._stop.wait(POLL):
            try:
                self.step()
            except Exception as e:                # a bad moment (a monitor unplugged, say) must not end the overlay
                self.error = f"{type(e).__name__}: {e}"

    # ---- following the pointer ----
    def step(self) -> None:
        """One look at the pointer: hide, read or re-check as needed."""
        if not self.active:
            return
        freezer = self.hub.scenes.freezer
        if freezer and freezer.visible:           # the frozen frame is up; it has its own reading
            self._hide()
            return
        now = self.clock()
        x, y = self.pointer()
        if self._at is None or abs(x - self._at[0]) > MOVE or abs(y - self._at[1]) > MOVE:
            self._at, self._moved_at = (x, y), now
        shown = self.shown
        on_text = shown is not None and inside(shown["rect"], x, y, shown["lh"] * 0.3)
        on_card = inside(self.card_rect, x, y, 4)
        if shown is not None and not (on_text or on_card):
            if self._left_at is None:
                self._left_at = now
            elif now - self._left_at >= HIDE_AFTER:
                self._hide()
        else:
            self._left_at = None
        if on_card:
            return
        if on_text:
            if now - self._checked_at >= RECHECK:
                self._checked_at = now
                self._work(self._recheck, x, y)
            return
        if now - self._moved_at >= DWELL and self._at != self._tried:
            self._tried = self._at
            self._work(self._read, *self._at)

    def _work(self, job, x, y) -> None:
        if not self._busy.acquire(blocking=False):
            return                                # still reading; the pointer is looked at again shortly
        def run():
            try:
                job(x, y)
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"
            finally:
                self._busy.release()
        if self.background:
            threading.Thread(target=run, daemon=True, name="overlay-read").start()
        else:
            run()

    def _read(self, x, y) -> None:
        entry = self.read_at(x, y)
        if not self.active:
            return
        px, py = self.pointer()
        still_here = abs(px - x) <= MOVE * 3 and abs(py - y) <= MOVE * 3
        if entry and entry["status"] == "done" and (still_here or inside(entry["rect"], px, py, entry["lh"] * 0.3)):
            self._show(entry)

    def _recheck(self, x, y) -> None:
        shown = self.shown
        if shown is None:
            return
        if same(thumb(self._grab(shown["rect"])), shown["thumb"]):
            return
        entry = self.read_at(x, y)                # the text changed under the card (the dialogue moved on)
        if entry and entry["status"] == "done":
            self._show(entry)
        else:
            self._hide()

    # ---- reading what is under the pointer ----
    def _monitor_at(self, x, y) -> dict | None:
        now = self.clock()
        if now - self._monitors_at > 5 or not self._monitors:
            self._monitors, self._monitors_at = self.hub.screen.monitors(), now
        for m in self._monitors:
            if m["left"] <= x < m["left"] + m["width"] and m["top"] <= y < m["top"] + m["height"]:
                return m
        return None

    def _grab(self, rect):
        l, t, r, b = (int(v) for v in rect)
        return self.hub.screen.grab_area(l, t, max(1, r - l), max(1, b - t))

    def read_at(self, x, y) -> dict | None:
        """The text under a point of the screen, read (or remembered). None where there is no text."""
        for entry in reversed(list(self._remembered.values())):
            if inside(entry["rect"], x, y, entry["lh"] * 0.3) and same(thumb(self._grab(entry["rect"])), entry["thumb"]):
                self._remembered.move_to_end(entry["id"])
                return entry
        mon = self._monitor_at(x, y)
        if mon is None:
            return None
        whole = (mon["left"], mon["top"], mon["left"] + mon["width"], mon["top"] + mon["height"])
        w, h = int(mon["width"] * AREA[0]), int(mon["height"] * AREA[1])
        left = min(max(int(x - w / 2), whole[0]), whole[2] - w)
        top = min(max(int(y - h / 2), whole[1]), whole[3] - h)
        found = self._find(x, y, (left, top, left + w, top + h))
        if found and found[1] and found[0] != whole:
            found = self._find(x, y, whole)       # the text runs past the searched area: look at the whole monitor
        if not found:
            return None
        area, _, shot, block = found
        return self._remember(shot, area, block)

    def _find(self, x, y, area):
        """Find the block of lines under the point within an area. (area, touches its edge, picture, block)."""
        shot = self._grab(area)
        px, py = x - area[0], y - area[1]
        lines = self.finder.find(shot)
        under = [r for r in lines if inside(r, px, py, (r[3] - r[1]) * 0.25)]
        if not under:
            return None
        line = min(under, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
        block = next(b for b in group_lines(lines) if line in b)
        x0, y0, x1, y1 = min(r[0] for r in block), min(r[1] for r in block), max(r[2] for r in block), max(r[3] for r in block)
        edge = x0 <= 3 or y0 <= 3 or x1 >= shot.width - 3 or y1 >= shot.height - 3
        return area, edge, shot, block

    def _remember(self, shot, area, block) -> dict:
        x0, y0, x1, y1 = min(r[0] for r in block), min(r[1] for r in block), max(r[2] for r in block), max(r[3] for r in block)
        lh = median(r[3] - r[1] for r in block)
        pad = int(lh * 0.15)
        crop = shot.crop((max(0, x0 - pad), max(0, y0 - pad), min(shot.width, x1 + pad), min(shot.height, y1 + pad)))
        rect = (area[0] + x0, area[1] + y0, area[0] + x1, area[1] + y1)
        with self.hub.engine_lock:
            text = self.hub._clean(self.hub.engine.read(crop))
        entry = {"id": self._next_id, "rect": rect, "lh": lh, "thumb": thumb(shot.crop((x0, y0, x1, y1))), "text": text}
        self._next_id += 1
        if len(analyzer.JP_RE.findall(text)) >= 1:
            sentences = reading.read(text)
            entry.update(status="done", sentences=sentences, words=reading.meanings(sentences))
        else:
            entry.update(status="empty", sentences=[], words=[])   # remembered too, so it isn't read again
        self._remembered[entry["id"]] = entry
        while len(self._remembered) > REMEMBER:
            self._remembered.popitem(last=False)
        return entry

    # ---- the card ----
    def card(self) -> dict | None:
        """What the card shows (also sent to the app's overlay page when it opens)."""
        e = self.shown
        if e is None:
            return None
        return {"seq": self._seq, "text": e["text"], "sentences": e["sentences"], "words": e["words"],
                "english": bool(self.hub.settings.get("overlay_english"))}

    def _show(self, entry: dict) -> None:
        mon = self._monitor_at((entry["rect"][0] + entry["rect"][2]) / 2, (entry["rect"][1] + entry["rect"][3]) / 2)
        if self.shown is not entry:
            self._seq += 1
            self.card_rect = None
        self.shown = entry
        self._checked_at = self.clock()
        self._left_at = None
        whole = (mon["left"], mon["top"], mon["left"] + mon["width"], mon["top"] + mon["height"]) if mon else None
        self.window.show(self.card(), entry["rect"], whole)
        self.hub.add_line(entry["text"], "overlay")   # a history of what was pointed at, on every device

    def _hide(self) -> None:
        if self.shown is None and self.card_rect is None:
            return
        self.shown, self.card_rect, self._left_at = None, None, None
        self.window.hide()

    def _placed(self, seq: int, rect) -> None:
        if seq == self._seq and self.shown is not None:
            self.card_rect = tuple(rect)
