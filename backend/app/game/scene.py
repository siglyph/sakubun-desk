"""Scene mode: read text anywhere on the screen, for games that don't keep it in one dialogue box.

A hotkey or the Capture scene button screenshots a whole monitor. A text finder (RapidOCR's
detector, whose models ship inside its package) marks every line of text; lines that belong together,
such as the two lines of one speech, are grouped into blocks; each block is then read with the same
manga-ocr reader as Visual novel mode. The scene appears in the Play feed right away and its blocks
fill in as they are read. On the gaming PC the hotkey also opens the overlay (see freeze.py): the
text outlined over the game, either over the running game (dimmed) or over the captured picture.
"""
from __future__ import annotations

import importlib.util
import io
import threading
import time
from collections import deque
from statistics import median

from .. import analyzer, reading
from . import GameError

MAX_SCENES = 20
FIND_SIDE = 2000          # screenshots are shrunk to this many pixels on the long side before finding text
FEED_SIDE = 1920          # and to this for the picture shown in the app
RESCAN_WAIT = 0.25        # seconds for the overlay to disappear from the screen before a rescan's screenshot
LIVE_SIDE = 1920          # the live game behind the overlay is sent at most this wide
DARK = 0.3                # a live frame this much darker than the capture means the screenshot shows the overlay


class TextFinder:
    """Finds the lines of text in a picture. Loaded on first use (a second or two)."""
    name = "rapidocr"

    def __init__(self):
        self._ocr = None
        self._lock = threading.Lock()

    def available(self) -> str:
        for module, package in (("rapidocr_onnxruntime", "rapidocr_onnxruntime"), ("numpy", "numpy")):
            if importlib.util.find_spec(module) is None:
                return f"the {package} package is not installed"
        return ""

    def find(self, image) -> list[tuple[int, int, int, int]]:
        """(left, top, right, bottom) of each line of text, in the picture's own pixels."""
        import numpy as np
        with self._lock:
            if self._ocr is None:
                from rapidocr_onnxruntime import RapidOCR
                self._ocr = RapidOCR()
            scale = min(1.0, FIND_SIDE / max(image.size))
            small = image if scale == 1 else image.resize((round(image.width * scale), round(image.height * scale)))
            bgr = np.asarray(small.convert("RGB"))[:, :, ::-1].copy()
            found = self._ocr.text_detector(bgr)
        boxes = found[0] if isinstance(found, tuple) else found
        rects = []
        for box in boxes if boxes is not None else []:
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            r = (int(min(xs) / scale), int(min(ys) / scale), int(max(xs) / scale) + 1, int(max(ys) / scale) + 1)
            if r[2] - r[0] >= 8 and r[3] - r[1] >= 8:
                rects.append(r)
        return rects


def _same_piece(a, b) -> bool:
    """Whether two boxes are pieces of one line: overlapping, or side by side on one line with almost no gap."""
    wa, ha, wb, hb = a[2] - a[0], a[3] - a[1], b[2] - b[0], b[3] - b[1]
    ix = min(a[2], b[2]) - max(a[0], b[0])        # horizontal overlap (negative: the gap between them)
    iy = min(a[3], b[3]) - max(a[1], b[1])
    if ix > 0 and iy > 0 and ix * iy >= 0.2 * min(wa * ha, wb * hb):
        return True
    h = min(ha, hb)
    return wa >= ha and wb >= hb and 0.6 <= ha / hb <= 1.6 and iy >= 0.6 * h and -ix <= 0.25 * h


def merge_pieces(rects: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    """Join the pieces the text finder sometimes splits one line into (large or spaced-out lettering)."""
    rects = list(rects)
    merged = True
    while merged:
        merged = False
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                if _same_piece(rects[i], rects[j]):
                    a, b = rects[i], rects.pop(j)
                    rects[i] = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
                    merged = True
                    break
            if merged:
                break
    return rects


def group_lines(rects: list[tuple[int, int, int, int]]) -> list[list[tuple[int, int, int, int]]]:
    """Group lines that read as one piece of text: stacked closely, about the same size, lined up.

    The two lines of a speech end up in one block; menu buttons a line-height or more apart stay apart.
    Vertical lines (taller than wide) are left as blocks of their own.
    """
    blocks: list[list[tuple[int, int, int, int]]] = []
    for r in sorted(rects, key=lambda r: (r[1], r[0])):
        x0, y0, x1, y1 = r
        h = y1 - y0
        horizontal = (x1 - x0) >= h
        for block in blocks:
            last = block[-1]
            lh = last[3] - last[1]
            if not horizontal or (last[2] - last[0]) < lh:
                continue
            same_size = 0.6 <= h / lh <= 1.6
            gap = y0 - last[3]
            close = -0.3 * lh <= gap <= 0.9 * lh
            overlap = min(x1, last[2]) - max(x0, last[0])
            lined_up = abs(x0 - last[0]) <= 1.5 * lh or overlap >= 0.5 * min(x1 - x0, last[2] - last[0])
            if same_size and close and lined_up:
                block.append(r)
                break
        else:
            blocks.append([r])
    return sorted(blocks, key=lambda b: (b[0][1], b[0][0]))


def _windows() -> str:
    import platform
    return f"Windows {platform.version()}" if platform.system() == "Windows" else platform.platform(terse=True)


def _brightness(image) -> float:
    """Average brightness (0-255) of a picture, from a small copy."""
    from PIL import ImageStat
    return ImageStat.Stat(image.convert("L").resize((64, 36))).mean[0]


def _bounds(block):
    return min(r[0] for r in block), min(r[1] for r in block), max(r[2] for r in block), max(r[3] for r in block)


class Scenes:
    """The scenes captured this session, and capturing and reading new ones."""

    def __init__(self, hub, finder=None, freezer=None):
        self.hub = hub
        self.finder = finder or TextFinder()
        self.freezer = freezer                    # a freeze.FreezeWindow, or None where it can't run
        self.items: deque[dict] = deque(maxlen=MAX_SCENES)
        self._pictures: dict[int, bytes] = {}     # scene id -> JPEG for the app
        self._next_id = 1
        self._lock = threading.RLock()
        self._capturing = threading.Lock()

    # ---- what can run ----
    def problem(self) -> str:
        return self.hub.screen.available() or self.finder.available() or self.hub.engine.available()

    def monitor(self) -> int:
        chosen = int(self.hub.settings.get("scene_monitor") or 0)
        if chosen:
            return chosen
        region = self.hub.region()
        return int(region["monitor"]) if region else 1

    # ---- capturing ----
    def capture(self, source: str = "button", freeze: bool = False) -> dict:
        missing = self.problem()
        if missing:
            raise GameError("not_installed", f"Scene mode is not set up: {missing}. Install backend/requirements-game.txt.", 503)
        if not self._capturing.acquire(blocking=False):
            raise GameError("busy", "A scene is already being captured. Try again in a moment.", 409)
        try:
            monitor = self.monitor()
            try:
                shot = self.hub.screen.grab(monitor)
            except Exception as e:
                raise GameError("grab_failed", f"Couldn’t take a screenshot: {type(e).__name__}: {e}", 500)
            try:
                rects = self.finder.find(shot)
            except Exception as e:
                raise GameError("find_failed", f"Finding text failed: {type(e).__name__}: {e}", 500)
            scene = self._new_scene(shot, rects, source, monitor)
        finally:
            self._capturing.release()
        public = self.public(scene)               # as captured, before any block is read
        self.hub._publish({"type": "scene", "scene": public})
        if freeze and self.freezer and not self.freezer.problem():
            self.freezer.show(scene["id"], self._monitor_rank(monitor), live=self.hub.settings.get("scene_background") != "snapshot")
        threading.Thread(target=self._read_blocks, args=(scene, shot), daemon=True, name="scene-read").start()
        return public

    def _new_scene(self, shot, rects, source, monitor) -> dict:
        W, H = shot.size
        blocks = []
        for i, block in enumerate(group_lines(merge_pieces(rects)), 1):
            x0, y0, x1, y1 = _bounds(block)
            blocks.append({"id": i, "x": x0 / W, "y": y0 / H, "w": (x1 - x0) / W, "h": (y1 - y0) / H,
                           "lines": len(block), "status": "reading", "text": "", "sentences": [],
                           "_px": (x0, y0, x1, y1), "_lh": median(r[3] - r[1] for r in block)})
        picture = shot.convert("RGB")
        picture.thumbnail((FEED_SIDE, FEED_SIDE))
        out = io.BytesIO()
        picture.save(out, "JPEG", quality=82)
        with self._lock:
            scene = {"id": self._next_id, "time": time.time(), "source": source, "monitor": monitor,
                     "width": W, "height": H, "blocks": blocks, "_light": _brightness(shot)}
            self._next_id += 1
            if len(self.items) == self.items.maxlen:
                self._pictures.pop(self.items[0]["id"], None)
            self.items.append(scene)
            self._pictures[scene["id"]] = out.getvalue()
        return scene

    def _read_blocks(self, scene: dict, shot) -> None:
        """Read the blocks one by one (in reading order), sending each to the app as it's done."""
        W, H = shot.size
        for block in scene["blocks"]:
            if self.get(scene["id"]) is None:
                return                                    # removed while it was being read
            x0, y0, x1, y1 = block["_px"]
            pad = int(block["_lh"] * 0.15)            # a slim margin read best in testing
            crop = shot.crop((max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)))
            try:
                with self.hub.engine_lock:
                    text = self.hub._clean(self.hub.engine.read(crop))
            except Exception as e:
                block.update(status="failed", text="", error=f"{type(e).__name__}: {e}")
            else:
                if len(analyzer.JP_RE.findall(text)) >= 1:
                    block.update(status="done", text=text, sentences=reading.with_meanings(reading.read(text)))
                else:
                    block.update(status="empty", text=text)
            self.hub._publish({"type": "scene_block", "scene": scene["id"], "block": self._public_block(block)})

    def _monitor_rank(self, monitor: int) -> int:
        """Position of the monitor when all monitors are ordered left to right, top to bottom."""
        try:
            mons = self.hub.screen.monitors()
        except Exception:
            return max(0, monitor - 1)
        order = sorted(mons, key=lambda m: (m.get("left", m["id"]), m.get("top", 0)))
        return next((i for i, m in enumerate(order) if m["id"] == monitor), max(0, monitor - 1))

    def rescan(self) -> dict:
        """Capture again with the overlay open. Unless the overlay is left out of screenshots, it hides for a
        moment so the screenshot shows the game, not the overlay."""
        if self.freezer and self.freezer.visible and not getattr(self.freezer, "excluded", False):
            self.freezer.hide()
            time.sleep(RESCAN_WAIT)
        return self.capture("hotkey", freeze=True)

    def live_frame(self, scene_id: int, width: int) -> bytes:
        """The scene's monitor right now, as a JPEG: the running game behind the open overlay."""
        scene = self.get(scene_id)
        if scene is None:
            raise GameError("not_found", "That scene is no longer kept.", 404)
        freezer = self.freezer
        if not (freezer and freezer.visible):
            raise GameError("overlay_closed", "The overlay is closed.", 410)
        if not getattr(freezer, "excluded", False):
            # The overlay would be in its own screenshots; the page shows the snapshot instead.
            error = getattr(freezer, "exclude_error", 0)
            raise GameError("live_unavailable", "Windows didn't let the overlay leave itself out of screenshots"
                            f"{f' (error {error})' if error else ''} on {_windows()}, so this is the picture from when "
                            "you pressed the hotkey.", 409)
        shot = self.hub.screen.grab(scene["monitor"])
        light = scene.get("_light", 0)
        now = _brightness(shot)
        if light >= 24 and now < light * DARK:
            # Windows said yes but the screenshot is black, or shows the overlay itself (it darkens itself
            # frame after frame): no live game on this PC.
            raise GameError("live_blocked", f"Windows agreed to leave the overlay out of screenshots on {_windows()}, but "
                            f"they still come out dark (brightness {now:.0f} against {light:.0f} before), so this is "
                            "the picture from when you pressed the hotkey.", 409)
        width = max(320, min(int(width), LIVE_SIDE, shot.width))
        if shot.width > width:
            shot = shot.resize((width, round(shot.height * width / shot.width)))
        out = io.BytesIO()
        shot.convert("RGB").save(out, "JPEG", quality=70)
        return out.getvalue()

    def hotkey_pressed(self) -> None:
        """The scene hotkey: close the overlay if it's showing, otherwise capture (and open the overlay)."""
        if self.freezer and self.freezer.visible:
            self.freezer.hide()
            return
        try:
            self.capture("hotkey", freeze=bool(self.hub.settings.get("freeze", True)))
        except GameError as e:
            self.hub._say(e.message)

    # ---- the scenes ----
    @staticmethod
    def _public_block(block: dict) -> dict:
        return {k: v for k, v in block.items() if not k.startswith("_")}

    def public(self, scene: dict) -> dict:
        return {**{k: v for k, v in scene.items() if k != "blocks" and not k.startswith("_")},
                "image": f"/api/game/scenes/{scene['id']}/image", "blocks": [self._public_block(b) for b in scene["blocks"]]}

    def get(self, scene_id: int) -> dict | None:
        with self._lock:
            return next((s for s in self.items if s["id"] == scene_id), None)

    def picture(self, scene_id: int) -> bytes | None:
        return self._pictures.get(scene_id)

    def edit_block(self, scene_id: int, block_id: int, text: str) -> dict:
        scene = self.get(scene_id)
        block = next((b for b in scene["blocks"] if b["id"] == block_id), None) if scene else None
        if not block:
            raise GameError("not_found", "That text box is no longer there.", 404)
        text = self.hub._clean(text)
        if not text:
            raise GameError("empty", "The text can’t be empty.")
        block.update(status="done", text=text, sentences=reading.with_meanings(reading.read(text)), edited=True)
        public = self._public_block(block)
        self.hub._publish({"type": "scene_block", "scene": scene_id, "block": public})
        return public

    def delete(self, scene_id: int) -> None:
        with self._lock:
            self.items = deque((s for s in self.items if s["id"] != scene_id), maxlen=MAX_SCENES)
            self._pictures.pop(scene_id, None)
        self.hub._publish({"type": "scene_delete", "id": scene_id})

    def clear(self) -> None:
        with self._lock:
            self.items.clear()
            self._pictures.clear()
        self.hub._publish({"type": "scene_clear"})
