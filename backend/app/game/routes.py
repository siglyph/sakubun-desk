"""HTTP routes for game mode. Everything except the status check refuses to run unless SAKUBUN_GAME is on."""
from __future__ import annotations

import asyncio
import io
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from .. import config
from . import GameError
from .hub import Hub

hub = Hub()


def require_enabled() -> None:
    if not config.GAME_ENABLED:
        raise GameError("disabled", "Game mode is off. Set SAKUBUN_GAME=1 in the .env file and restart the server.", 403)


router = APIRouter(prefix="/api/game")
on = APIRouter(dependencies=[Depends(require_enabled)])


class SourcesIn(BaseModel):
    clipboard: bool | None = None
    hotkey: bool | None = None
    watch: bool | None = None
    scene: bool | None = None             # the Scene hotkey
    overlay: bool | None = None           # the overlay hotkey


class RegionIn(BaseModel):
    name: str = Field(default="Default", max_length=40)
    monitor: int = Field(default=1, ge=1, le=16)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class NameIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)


class HotkeyIn(BaseModel):
    hotkey: str = Field(min_length=1, max_length=40)


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class SceneIn(BaseModel):
    freeze: bool = False                  # also show the frozen frame over the game on the PC


class OverlayIn(BaseModel):
    on: bool


class OverlaySettingsIn(BaseModel):
    hotkey: str | None = Field(default=None, max_length=40)
    english: bool | None = None           # also translate each line with the AI


class SceneSettingsIn(BaseModel):
    hotkey: str | None = Field(default=None, max_length=40)
    freeze: bool | None = None
    monitor: int | None = Field(default=None, ge=0, le=16)      # 0: the Visual novel region's monitor


@router.get("/status")
def status():
    return hub.status()


@on.post("/sources")
def set_sources(body: SourcesIn):
    hub.set_sources(body.model_dump())
    return hub.status()


@on.post("/hotkey")
def set_hotkey(body: HotkeyIn):
    hub.set_hotkey(body.hotkey)
    return hub.status()


@on.get("/screenshot")
def screenshot(monitor: int = 1):
    """A reduced picture of one monitor, for drawing the capture region on."""
    missing = hub.screen.available()
    if missing:
        raise GameError("not_installed", f"Screen capture is not set up: {missing}.", 503)
    try:
        image = hub.screen.grab(monitor)
    except Exception as e:
        raise GameError("grab_failed", f"Couldn’t take a screenshot: {type(e).__name__}: {e}", 500)
    image.thumbnail((1280, 1280))
    out = io.BytesIO()
    image.convert("RGB").save(out, "JPEG", quality=80)
    return Response(out.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@on.put("/region")
def save_region(body: RegionIn):
    hub.save_region(body.name, body.model_dump())
    return hub.status()


@on.post("/region/test")
def test_region(body: RegionIn):
    """Read a region (saved or not) and show what the reader sees there, without adding a line."""
    return hub.test_region(body.model_dump())


@on.post("/region/use")
def use_region(body: NameIn):
    hub.use_region(body.name)
    return hub.status()


@on.post("/region/delete")
def delete_region(body: NameIn):
    hub.delete_region(body.name)
    return hub.status()


@on.post("/capture")
def capture_now():
    """Screenshot the region and read it now: what the hotkey does, callable from any device."""
    return {"line": hub.capture("button"), "notice": hub.notice}


@on.get("/lines")
def lines():
    return {"lines": list(hub.lines)}


@on.patch("/lines/{line_id}")
def edit_line(line_id: int, body: TextIn):
    return {"line": hub.edit_line(line_id, body.text)}


@on.delete("/lines/{line_id}")
def delete_line(line_id: int):
    hub.delete_line(line_id)
    return {"ok": True}


@on.delete("/lines")
def clear_lines(only: str = "", keep: str = ""):
    """Clear the lines: all of them, `only` one source's (the overlay's), or all but one source's."""
    hub.clear(only, keep)
    return {"ok": True}


# ---- Scene mode ----
@on.post("/scenes")
def capture_scene(body: SceneIn):
    """Screenshot the whole monitor, find its text and start reading it (the scene hotkey does the same)."""
    return {"scene": hub.scenes.capture("button", freeze=body.freeze)}


@on.get("/scenes")
def scenes():
    return {"scenes": [hub.scenes.public(s) for s in reversed(hub.scenes.items)]}


def _scene(scene_id: int) -> dict:
    scene = hub.scenes.get(scene_id)
    if not scene:
        raise GameError("not_found", "That scene is no longer kept (only the last 20 are).", 404)
    return scene


@on.get("/scenes/{scene_id}")
def scene(scene_id: int):
    return {"scene": hub.scenes.public(_scene(scene_id))}


@on.get("/scenes/{scene_id}/image")
def scene_image(scene_id: int):
    picture = hub.scenes.picture(scene_id)
    if picture is None:
        raise GameError("not_found", "That scene's picture is no longer kept.", 404)
    return Response(picture, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@on.patch("/scenes/{scene_id}/blocks/{block_id}")
def edit_scene_block(scene_id: int, block_id: int, body: TextIn):
    return {"block": hub.scenes.edit_block(scene_id, block_id, body.text)}


@on.delete("/scenes/{scene_id}")
def delete_scene(scene_id: int):
    hub.scenes.delete(scene_id)
    return {"ok": True}


@on.delete("/scenes")
def clear_scenes():
    hub.scenes.clear()
    return {"ok": True}


@on.post("/scene-settings")
def scene_settings(body: SceneSettingsIn):
    hub.set_scene_settings(body.hotkey, body.freeze, body.monitor)
    return hub.status()


@on.post("/freeze/close")
def close_freeze():
    """Close the frozen frame over the game (Esc in the frozen frame calls this)."""
    if hub.scenes.freezer:
        hub.scenes.freezer.hide()
    return {"ok": True}


# ---- the live overlay ----
@on.post("/overlay")
def set_overlay(body: OverlayIn):
    """Turn the overlay on the gaming PC on or off (the overlay hotkey does the same)."""
    hub.overlay.set_active(body.on)
    return hub.status()


@on.post("/overlay-settings")
def overlay_settings(body: OverlaySettingsIn):
    hub.set_overlay_settings(body.hotkey, body.english)
    return hub.status()


@on.get("/overlay/card")
def overlay_card():
    """What the overlay's card is showing (the card page asks when it opens)."""
    return {"card": hub.overlay.card()}


@on.get("/stream")
async def stream(request: Request):
    """Server-sent events: every new, changed or removed line, for each open copy of the app."""
    queue = hub.subscribe()

    async def events():
        try:
            yield "retry: 2000\n\n"
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            hub.unsubscribe(queue)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


router.include_router(on)
