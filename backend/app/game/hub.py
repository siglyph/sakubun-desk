"""The centre of game mode: owns the captured lines, the capture sources and the live feed."""
from __future__ import annotations

import asyncio
import base64
import io
import re
import threading
import time
from collections import deque

from .. import analyzer, config, reading
from . import GameError, capture, clipboard, hotkey, store
from .freeze import FreezeWindow
from .ocr import MangaOcrEngine
from .overlay import Overlay
from .overlay_window import OverlayWindow
from .scene import Scenes
from .watch import Watcher

MAX_LINES = 300
MAX_TEXT = 2000
SOURCES = ("clipboard", "hotkey", "watch", "scene", "overlay")     # "scene" and "overlay" are those modes' hotkeys
HOTKEYS = {"hotkey": "Visual novel capture", "scene_hotkey": "Scene", "overlay_hotkey": "overlay"}


class Hub:
    """One per server. `screen`, `engine`, `read_clipboard`, `finder` and `freezer` can be swapped out in tests."""

    def __init__(self, screen=None, engine=None, read_clipboard=None, settings_path=store.PATH, finder=None, freezer=None,
                 overlay_window=None, pointer=None, background=True):
        self.screen = screen or capture.ScreenSource()
        self.engine = engine or MangaOcrEngine()
        self.read_clipboard = read_clipboard or clipboard.default_reader()
        self._settings_path = settings_path
        self.settings = store.load(settings_path)
        self.lines: deque[dict] = deque(maxlen=MAX_LINES)
        self._next_id = 1
        self._lock = threading.RLock()            # guards lines and settings
        self._busy = threading.Lock()             # one Visual novel screenshot-and-read at a time
        self.engine_lock = threading.Lock()       # the reader is used by one capture at a time
        self._subscribers: set[asyncio.Queue] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._threads: dict[str, object] = {}
        self.notice = ""                          # the last problem worth showing in the app
        self._skipped = ""                        # why the last add_line returned nothing
        self.running = False
        self.scenes = Scenes(self, finder=finder, freezer=freezer if freezer is not None else FreezeWindow(config.PORT))
        self.overlay = Overlay(self, self.scenes.finder, overlay_window if overlay_window is not None else OverlayWindow(config.PORT),
                               pointer=pointer, background=background)

    # ---- live feed ----
    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.discard(q)

    def _publish(self, event: dict) -> None:
        """Hand an event to every open app. Safe to call from the capture threads."""
        def deliver():
            for q in list(self._subscribers):
                if q.full():                      # a stalled reader loses old events, not the server's memory
                    q.get_nowait()
                q.put_nowait(event)
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(deliver)

    def _say(self, message: str) -> None:
        self.notice = message
        self._publish({"type": "status", "status": self.status()})

    # ---- lines ----
    @staticmethod
    def _clean(text: str) -> str:
        text = re.sub(r"[ \t　]*[\r\n]+[ \t　]*", "", text or "")     # dialogue boxes wrap mid-sentence
        return text.strip()[:MAX_TEXT]

    def _line(self, text: str, source: str, line_id: int | None = None) -> dict:
        if line_id is None:
            line_id, self._next_id = self._next_id, self._next_id + 1
        return {"id": line_id, "text": text, "source": source, "time": time.time(), "sentences": reading.read(text)}

    def add_line(self, text: str, source: str) -> dict | None:
        """Add a captured line. Returns None for text that is not Japanese or repeats the last line."""
        text = self._clean(text)
        if len(analyzer.JP_RE.findall(text)) < 2:
            self._skipped = ("No Japanese text was found in the capture region. Draw the box around just the text, "
                             "then use Test in capture setup to see what the reader picks up.")
            return None
        with self._lock:
            last = self.lines[-1] if self.lines else None
            # The watcher re-reads whatever is on screen when it starts or the picture flickers, so it
            # also skips a line it would be repeating from a few lines back.
            if source == "overlay":
                # Pointing at a line again moves it back to the top instead of adding it twice.
                again = next((l for l in reversed(self.lines) if l["source"] == "overlay" and l["text"] == text), None)
                if again is not None and again is last:
                    return None                   # already the newest line
                if again is not None:
                    self.lines.remove(again)
                    self._publish({"type": "delete", "id": again["id"]})
            recent = [l["text"] for l in list(self.lines)[-(4 if source == "watch" else 1):]]
            if text in recent:
                self._skipped = "That is the same line as the last capture."
                return None
            # The watcher can catch a line before it has finished typing out; the longer read replaces it.
            if last and source == "watch" and last["source"] == "watch" and text.startswith(last["text"]):
                line = self._line(text, source, last["id"])
                self.lines[-1] = line
                self._publish({"type": "update", "line": line})
                return line
            line = self._line(text, source)
            self.lines.append(line)
        self._publish({"type": "line", "line": line})
        return line

    def edit_line(self, line_id: int, text: str) -> dict:
        text = self._clean(text)
        if not text:
            raise GameError("empty", "A line can’t be empty. Remove it instead.")
        with self._lock:
            for i, old in enumerate(self.lines):
                if old["id"] == line_id:
                    line = {**self._line(text, old["source"], line_id), "time": old["time"]}
                    self.lines[i] = line
                    break
            else:
                raise GameError("not_found", "That line is no longer in the list.", 404)
        self._publish({"type": "update", "line": line})
        return line

    def delete_line(self, line_id: int) -> None:
        with self._lock:
            kept = [l for l in self.lines if l["id"] != line_id]
            self.lines = deque(kept, maxlen=MAX_LINES)
        self._publish({"type": "delete", "id": line_id})

    def clear(self, only: str = "", keep: str = "") -> None:
        """Remove every line, or only the lines from one source, or all but one source's."""
        with self._lock:
            kept = [l for l in self.lines if (only and l["source"] != only) or (keep and l["source"] == keep)]
            self.lines = deque(kept, maxlen=MAX_LINES)
        self._publish({"type": "clear", "only": only, "keep": keep})

    # ---- capture ----
    def region(self) -> dict | None:
        return self.settings["presets"].get(self.settings["active"])

    def _grab_region(self):
        region = self.region()
        if not region:
            return None
        return capture.crop(self.screen.grab(region["monitor"]), region)

    def _require_capture(self) -> None:
        missing = self.screen.available() or self.engine.available()
        if missing:
            raise GameError("not_installed", f"Screen capture is not set up: {missing}. Install backend/requirements-game.txt.", 503)
        if not self.region():
            raise GameError("no_region", "Set the capture region first (the game’s dialogue box).")

    def read_image(self, image, source: str) -> dict | None:
        """OCR a cropped picture and add what it says."""
        if not self._busy.acquire(blocking=False):
            return None                           # already reading one; skip rather than queue up
        try:
            if getattr(self.engine, "state", "ready") == "not_loaded":
                self._say("Loading the OCR model. The first capture takes a while.")
            with self.engine_lock:
                text = self.engine.read(image)
            if self.notice:
                self._say("")
            return self.add_line(text, source)
        except GameError:
            raise
        except Exception as e:
            self._say(f"OCR failed: {type(e).__name__}: {e}")
            raise GameError("ocr_failed", self.notice, 500)
        finally:
            self._busy.release()

    def test_region(self, region: dict) -> dict:
        """Read a region without adding a line: what the reader sees there and what it reads."""
        missing = self.screen.available() or self.engine.available()
        if missing:
            raise GameError("not_installed", f"Screen capture is not set up: {missing}. Install backend/requirements-game.txt.", 503)
        region = capture.clean_region(region)
        try:
            image = capture.crop(self.screen.grab(region["monitor"]), region)
        except Exception as e:
            raise GameError("grab_failed", f"Couldn’t take a screenshot: {type(e).__name__}: {e}", 500)
        try:
            from . import layout
            seen = layout.prepare(image)
        except Exception:                        # numpy missing, or a picture the text finder can't handle
            seen = image
        with self.engine_lock:
            try:
                text = self._clean(self.engine.read(image))
            except Exception as e:
                raise GameError("ocr_failed", f"OCR failed: {type(e).__name__}: {e}", 500)
        preview = seen.convert("RGB")
        preview.thumbnail((900, 600))
        out = io.BytesIO()
        preview.save(out, "PNG")
        return {"text": text, "japanese": len(analyzer.JP_RE.findall(text)) >= 2,
                "preview": "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")}

    def capture(self, source: str = "button") -> dict | None:
        """Screenshot the saved region now and read it."""
        self._require_capture()
        try:
            image = self._grab_region()
        except Exception as e:
            self._say(f"Couldn’t take a screenshot: {type(e).__name__}: {e}")
            raise GameError("grab_failed", self.notice, 500)
        self._skipped = ""
        line = self.read_image(image, source)
        if line is None and self._skipped:
            self._say(self._skipped)
        return line

    def _hotkey_pressed(self) -> None:
        try:
            self.capture("hotkey")
        except GameError as e:
            self._say(e.message)

    def _watch_saw(self, image) -> None:
        try:
            self.read_image(image, "watch")
        except GameError:
            pass                                  # read_image already put the problem in the notice

    # ---- sources ----
    def _source_problem(self, name: str) -> str:
        """Why a source cannot run here, or an empty string."""
        if name == "clipboard":
            return "" if self.read_clipboard else "the pyperclip package is not installed"
        if name in ("hotkey", "scene", "overlay") and not hotkey.supported():
            return "global hotkeys only work when the server runs on Windows"
        if name == "scene":
            return self.scenes.problem()
        if name == "overlay":
            return self.overlay.problem()
        return self.screen.available() or self.engine.available()

    def _stop(self, name: str) -> None:
        thread = self._threads.pop(name, None)
        if thread:
            thread.stop()

    def _start(self, name: str) -> None:
        self._stop(name)
        if not self.running or not self.settings["sources"].get(name) or self._source_problem(name):
            return
        if name == "clipboard":
            thread = clipboard.ClipboardListener(self.read_clipboard, lambda text: self.add_line(text, "clipboard"))
        elif name == "watch":
            thread = Watcher(self._grab_region, self._watch_saw)
        elif name == "scene":
            thread = hotkey.Hotkey(self.settings["scene_hotkey"], self.scenes.hotkey_pressed)
        elif name == "overlay":
            thread = hotkey.Hotkey(self.settings["overlay_hotkey"], self.overlay.toggle)
        else:
            thread = hotkey.Hotkey(self.settings["hotkey"], self._hotkey_pressed)
        thread.start()
        self._threads[name] = thread
        if name in ("hotkey", "scene", "overlay") and thread.wait_ready():
            self.notice = thread.error
            self._threads.pop(name, None)

    def start(self) -> None:
        self.running = True
        for name in SOURCES:
            self._start(name)
        freezer = self.scenes.freezer
        if freezer and self.settings.get("freeze") and not freezer.problem() and not self.scenes.problem():
            freezer.start()                       # warm up in the background so the first freeze is instant

    def stop(self) -> None:
        self.running = False
        for name in list(self._threads):
            self._stop(name)
        if self.scenes.freezer:
            self.scenes.freezer.stop()
        self.overlay.stop()

    def _check_hotkey(self, combo: str, setting: str) -> str:
        """The combination, cleaned up, if it is valid and not used by another of the app's hotkeys."""
        try:
            hotkey.parse(combo)
        except ValueError as e:
            raise GameError("bad_hotkey", str(e))
        combo = combo.strip().lower()
        for other, label in HOTKEYS.items():
            if other != setting and combo == self.settings.get(other):
                raise GameError("bad_hotkey", f"That's already the {label} hotkey. Pick a different one.")
        return combo

    def set_scene_settings(self, hotkey_combo: str | None = None, freeze: bool | None = None, monitor: int | None = None) -> None:
        if hotkey_combo is not None:
            hotkey_combo = self._check_hotkey(hotkey_combo, "scene_hotkey")
        with self._lock:
            if hotkey_combo is not None:
                self.settings["scene_hotkey"] = hotkey_combo
            if freeze is not None:
                self.settings["freeze"] = bool(freeze)
            if monitor is not None:
                self.settings["scene_monitor"] = max(0, int(monitor))
            store.save(self.settings, self._settings_path)
        if hotkey_combo is not None:
            self.notice = ""
            self._start("scene")
        if freeze and self.running and self.scenes.freezer and not self.scenes.freezer.problem():
            self.scenes.freezer.start()
        self._publish({"type": "status", "status": self.status()})

    def set_sources(self, changes: dict) -> None:
        with self._lock:
            for name, on in changes.items():
                if name in SOURCES and on is not None:
                    self.settings["sources"][name] = bool(on)
            store.save(self.settings, self._settings_path)
        for name in changes:
            if name in SOURCES:
                self._start(name)
        self._publish({"type": "status", "status": self.status()})

    def set_overlay_settings(self, hotkey_combo: str | None = None, english: bool | None = None) -> None:
        if hotkey_combo is not None:
            hotkey_combo = self._check_hotkey(hotkey_combo, "overlay_hotkey")
        with self._lock:
            if hotkey_combo is not None:
                self.settings["overlay_hotkey"] = hotkey_combo
            if english is not None:
                self.settings["overlay_english"] = bool(english)
            store.save(self.settings, self._settings_path)
        if hotkey_combo is not None:
            self.notice = ""
            self._start("overlay")
        self._publish({"type": "status", "status": self.status()})

    def set_hotkey(self, combo: str) -> None:
        combo = self._check_hotkey(combo, "hotkey")
        with self._lock:
            self.settings["hotkey"] = combo
            store.save(self.settings, self._settings_path)
        self.notice = ""
        self._start("hotkey")
        self._publish({"type": "status", "status": self.status()})

    # ---- regions ----
    def save_region(self, name: str, region: dict) -> None:
        name = name.strip()[:40] or "Default"
        with self._lock:
            self.settings["presets"][name] = capture.clean_region(region)
            self.settings["active"] = name
            store.save(self.settings, self._settings_path)
        self._start("watch")                      # the watcher should forget the old region's picture
        self._say("")

    def use_region(self, name: str) -> None:
        with self._lock:
            if name not in self.settings["presets"]:
                raise GameError("not_found", "No saved region has that name.", 404)
            self.settings["active"] = name
            store.save(self.settings, self._settings_path)
        self._start("watch")
        self._publish({"type": "status", "status": self.status()})

    def delete_region(self, name: str) -> None:
        with self._lock:
            self.settings["presets"].pop(name, None)
            if self.settings["active"] == name:
                self.settings["active"] = next(iter(self.settings["presets"]), "")
            store.save(self.settings, self._settings_path)
        self._publish({"type": "status", "status": self.status()})

    # ---- status ----
    def status(self) -> dict:
        if not config.GAME_ENABLED:
            return {"enabled": False}
        try:
            monitors = self.screen.monitors() if not self.screen.available() else []
        except Exception:
            monitors = []
        return {
            "enabled": True,
            "sources": {name: {"on": bool(self.settings["sources"].get(name)), "running": name in self._threads,
                               "problem": self._source_problem(name)} for name in SOURCES},
            "capture_problem": self.screen.available() or self.engine.available(),
            "ocr": {"engine": getattr(self.engine, "name", "ocr"), "state": getattr(self.engine, "state", "ready")},
            "hotkey": self.settings["hotkey"],
            "presets": self.settings["presets"], "active": self.settings["active"],
            "monitors": monitors, "notice": self.notice,
            "scene": {"problem": self.scenes.problem(), "hotkey": self.settings["scene_hotkey"],
                      "freeze": bool(self.settings.get("freeze")), "monitor": int(self.settings.get("scene_monitor") or 0),
                      "freeze_problem": self.scenes.freezer.problem() if self.scenes.freezer else "freeze-frame is off",
                      "finder": getattr(self.scenes.finder, "name", "finder")},
            "overlay": {"problem": self.overlay.problem(), "hotkey": self.settings["overlay_hotkey"],
                        "active": self.overlay.active, "english": bool(self.settings.get("overlay_english"))},
        }
