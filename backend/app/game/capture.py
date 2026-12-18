"""Screenshots of the PC's monitors, and cropping the saved region out of one."""
from __future__ import annotations

import importlib.util


class ScreenSource:
    """Grabs monitors with `mss`. Tests pass in their own object with the same methods."""

    def available(self) -> str:
        """Empty string when usable, otherwise what is missing."""
        for module, package in (("mss", "mss"), ("PIL", "pillow")):
            if importlib.util.find_spec(module) is None:
                return f"the {package} package is not installed"
        return ""

    def monitors(self) -> list[dict]:
        import mss
        with mss.mss() as sct:           # monitors[0] is all screens joined; real ones start at 1
            return [{"id": i, "width": m["width"], "height": m["height"], "left": m["left"], "top": m["top"]}
                    for i, m in enumerate(sct.monitors) if i > 0]

    def grab(self, monitor: int):
        import mss
        from PIL import Image
        with mss.mss() as sct:           # mss handles are per-thread, so open one per grab
            mons = sct.monitors
            shot = sct.grab(mons[monitor if 0 < monitor < len(mons) else 1])
            return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def grab_area(self, left: int, top: int, width: int, height: int):
        """A part of the desktop, in screen pixels (monitors to the left of or above the main one are negative)."""
        import mss
        from PIL import Image
        with mss.mss() as sct:
            shot = sct.grab({"left": int(left), "top": int(top), "width": int(width), "height": int(height)})
            return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def clean_region(region: dict) -> dict:
    """Clamp a region given as fractions of the monitor (so it survives a resolution change)."""
    x = min(max(float(region.get("x", 0)), 0.0), 0.99)
    y = min(max(float(region.get("y", 0)), 0.0), 0.99)
    w = min(max(float(region.get("w", 1)), 0.01), 1.0 - x)
    h = min(max(float(region.get("h", 1)), 0.01), 1.0 - y)
    return {"monitor": max(1, int(region.get("monitor", 1))), "x": round(x, 4), "y": round(y, 4), "w": round(w, 4), "h": round(h, 4)}


def crop(image, region: dict):
    W, H = image.size
    left, top = int(region["x"] * W), int(region["y"] * H)
    right, bottom = max(left + 8, int((region["x"] + region["w"]) * W)), max(top + 8, int((region["y"] + region["h"]) * H))
    return image.crop((left, top, min(right, W), min(bottom, H)))
