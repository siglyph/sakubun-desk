"""Play mode settings kept between runs: capture regions (one preset per game), hotkeys, sources, scene and overlay options."""
from __future__ import annotations

import json
import threading
from pathlib import Path

from .. import config

PATH = Path(__file__).resolve().parent.parent.parent / "data" / "game.json"
_lock = threading.Lock()


def _default() -> dict:
    return {"presets": {}, "active": "", "hotkey": config.GAME_HOTKEY,
            "scene_hotkey": config.SCENE_HOTKEY, "freeze": True, "scene_monitor": 0,
            "scene_background": "live", "card_english": False,
            "sources": {"clipboard": False, "hotkey": True, "watch": False, "scene": True}}


def load(path: Path = PATH) -> dict:
    state = _default()
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return state
    if isinstance(saved, dict):
        state["presets"] = {str(k): v for k, v in (saved.get("presets") or {}).items() if isinstance(v, dict)}
        state["active"] = saved.get("active", "") if saved.get("active") in state["presets"] else ""
        state["hotkey"] = saved.get("hotkey") or state["hotkey"]
        state["scene_hotkey"] = saved.get("scene_hotkey") or state["scene_hotkey"]
        state["freeze"] = bool(saved.get("freeze", state["freeze"]))
        state["scene_monitor"] = int(saved.get("scene_monitor") or 0)
        if saved.get("scene_background") in ("live", "snapshot"):
            state["scene_background"] = saved["scene_background"]
        state["card_english"] = bool(saved.get("card_english", False))
        state["sources"].update({k: bool(v) for k, v in (saved.get("sources") or {}).items() if k in state["sources"]})
    return state


def save(state: dict, path: Path = PATH) -> None:
    with _lock:
        path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
