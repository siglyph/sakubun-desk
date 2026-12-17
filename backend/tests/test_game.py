"""Game mode with the screen, the OCR model and the clipboard replaced by stand-ins."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import config
from app.game import GameError, capture, hotkey
from app.game import routes as game
from app.game.clipboard import ClipboardListener
from app.game.hub import Hub
from app.game.watch import ChangeDetector, thumbnail
from app.main import app


class FakeScreen:
    def __init__(self):
        self.grabbed = []

    def available(self):
        return ""

    def monitors(self):
        return [{"id": 1, "width": 1920, "height": 1080}]

    def grab(self, monitor):
        self.grabbed.append(monitor)
        return Image.new("RGB", (1920, 1080), "black")


class FakeOcr:
    name, state = "fake", "ready"

    def __init__(self, *texts):
        self.texts, self.sizes = list(texts), []

    def available(self):
        return ""

    def read(self, image):
        self.sizes.append(image.size)
        return self.texts.pop(0) if self.texts else ""


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GAME_ENABLED", True)
    h = Hub(screen=FakeScreen(), engine=FakeOcr(), read_clipboard=lambda: "", settings_path=tmp_path / "game.json")
    monkeypatch.setattr(game, "hub", h)
    return h


@pytest.fixture
def client(hub):
    with TestClient(app) as c:
        yield c


def frame(text=""):
    img = Image.new("RGB", (640, 160), "black")
    if text:
        ImageDraw.Draw(img).rectangle((20, 40, 20 + 60 * len(text), 120), fill="white")
    return thumbnail(img)


def test_only_new_japanese_lines_are_kept(hub):
    assert hub.add_line("Press any button", "clipboard") is None
    line = hub.add_line("扉を開けますか？\n  はい", "clipboard")
    assert line["text"] == "扉を開けますか？はい"                       # the box's line break is not a sentence break
    assert line["sentences"][0]["items"] and line["source"] == "clipboard"
    assert hub.add_line("扉を開けますか？はい", "hotkey") is None      # same line again
    assert [l["id"] for l in hub.lines] == [1]


def test_watcher_replaces_a_half_typed_line(hub):
    first = hub.add_line("この先に進むには", "watch")
    longer = hub.add_line("この先に進むには鍵が必要だ。", "watch")
    assert longer["id"] == first["id"] and len(hub.lines) == 1 and hub.lines[0]["text"].endswith("必要だ。")


def test_watcher_does_not_repeat_a_recent_line(hub):
    hub.add_line("扉を開けますか？", "hotkey")
    hub.add_line("鍵が必要だ。", "clipboard")
    assert hub.add_line("扉を開けますか？", "watch") is None      # still on screen from two lines ago
    assert hub.add_line("扉を開けますか？", "hotkey") is not None  # a deliberate capture is kept


def test_capture_reads_only_the_saved_region(hub):
    hub.engine.texts = ["鍵を手に入れた。"]
    with pytest.raises(GameError) as no_region:
        hub.capture()
    assert no_region.value.code == "no_region"
    hub.save_region("Elden Ring", {"monitor": 1, "x": 0.25, "y": 0.75, "w": 0.5, "h": 0.2})
    line = hub.capture()
    assert line["text"] == "鍵を手に入れた。" and hub.engine.sizes == [(960, 216)] and hub.screen.grabbed == [1]
    assert hub.capture() is None and "No Japanese" in hub.notice      # the model saw nothing


def test_region_is_clamped_to_the_screen():
    r = capture.clean_region({"monitor": 0, "x": 0.9, "y": -1, "w": 0.5, "h": 3})
    assert r == {"monitor": 1, "x": 0.9, "y": 0.0, "w": 0.1, "h": 1.0}


def test_change_detector_waits_for_text_to_settle():
    d = ChangeDetector(settle=0.7)
    assert d.feed(frame("こ"), 0.0) is False                 # first sight
    assert d.feed(frame("この"), 0.3) is False               # still typing
    assert d.feed(frame("この先"), 0.6) is False
    assert d.feed(frame("この先"), 1.0) is False             # still for 0.4 s: not long enough
    assert d.feed(frame("この先"), 1.4) is True              # settled: read it once
    assert d.feed(frame("この先"), 2.0) is False             # nothing new
    assert d.feed(frame("つぎ"), 2.5) is False
    assert d.feed(frame("つぎ"), 3.3) is True


def dialogue_box(chars, lines=1, frame=True, size=(1440, 238), glyph=52):
    """A picture shaped like a game's text box: white blocks for characters, optionally inside a frame."""
    img = Image.new("RGB", size, (12, 14, 20))
    d = ImageDraw.Draw(img)
    if frame:
        d.rounded_rectangle((2, 4, size[0] - 3, size[1] - 5), 24, outline=(210, 210, 220), width=3)
    for row in range(lines):
        for i in range(chars):
            x, y = 60 + i * (glyph + 6), 40 + row * (glyph + 24)
            d.rectangle((x, y, x + glyph - 1, y + glyph - 1), fill=(245, 245, 245))
    return img


def test_short_line_is_trimmed_to_its_text():
    from app.game import layout
    out = layout.prepare(dialogue_box(8))
    # 8 characters of 52px plus gaps is about 460px wide; the 1440px box and its frame are gone
    assert 440 <= out.size[0] <= 520 and out.size[1] <= 100


def test_long_line_is_rewrapped_into_rows():
    from app.game import layout
    wide = dialogue_box(22)
    out = layout.prepare(wide)
    assert wide.size[0] / wide.size[1] > 6 and out.size[0] / out.size[1] < 3      # no longer a thin strip
    assert out.size[1] > 3 * 52                                                   # three rows of text
    two_lines = layout.prepare(dialogue_box(10, lines=2))
    assert two_lines.size[1] > 2 * 52 and two_lines.size[0] < 700


def outlined_text_over_art(chars=8):
    """A screen region like a visual novel's: outlined white text at the top, bright pink artwork below and beside it."""
    img = Image.new("RGB", (1200, 450), (60, 18, 30))
    d = ImageDraw.Draw(img)
    for x in (300, 560, 800):                                        # lit windows, taller than any line of text
        d.rectangle((x, 90, x + 150, 440), fill=(255, 190, 235))
        d.rectangle((x + 70, 90, x + 80, 440), fill=(90, 30, 50))
    d.ellipse((850, 60, 1250, 520), fill=(240, 150, 170))            # the character's hair
    for i in range(chars):                                           # hollow "glyphs" with a dark outline
        x = 400 + i * 40
        d.rectangle((x, 30, x + 30, 62), outline=(10, 10, 10), width=7)
        d.rectangle((x + 2, 32, x + 28, 60), outline=(250, 250, 250), width=3)
    return img


def test_text_is_found_among_bright_artwork():
    import numpy as np
    from app.game import layout
    out = layout.prepare(outlined_text_over_art())
    px = np.asarray(out).astype(int)
    pink = (px[..., 0] > 200) & (px[..., 1] < 200) & (px[..., 2] > 150)
    assert out.size[1] < 100 and 300 <= out.size[0] <= 400           # one line of 8 glyphs, nothing else
    assert pink.mean() < 0.01                                        # the windows and hair were left out


def test_cutting_a_very_thin_line_does_not_crash():
    import numpy as np
    from app.game import layout
    assert len(layout._cut_points(np.zeros(400, dtype=int), 0, 400, 1)) > 0


def test_picture_without_text_is_left_alone():
    from app.game import layout
    blank = Image.new("RGB", (800, 200), (30, 60, 40))
    assert layout.prepare(blank) is blank


def test_clipboard_listener_skips_what_was_already_copied():
    values, seen = ["old password"], []
    listener = ClipboardListener(lambda: values[-1], seen.append, interval=0.01)
    listener.start()
    time.sleep(0.05)
    values.append("新しい台詞です。")
    time.sleep(0.08)
    listener.stop()
    assert seen == ["新しい台詞です。"]


def test_hotkey_names():
    assert hotkey.parse("ctrl+shift+j") == (0x0002 | 0x0004, ord("J"))
    assert hotkey.parse("F9") == (0, 0x78)
    for bad in ("ctrl+shift", "ctrl+j+k", "banana"):
        with pytest.raises(ValueError):
            hotkey.parse(bad)


def test_feed_reaches_subscribers(hub):
    async def run():
        hub.bind_loop(asyncio.get_running_loop())
        q = hub.subscribe()
        await asyncio.to_thread(hub.add_line, "扉が開いた。", "clipboard")      # from a worker thread, as captures are
        event = await asyncio.wait_for(q.get(), 2)
        hub.unsubscribe(q)
        return event
    event = asyncio.run(run())
    assert event["type"] == "line" and event["line"]["text"] == "扉が開いた。"


def test_routes(client, hub):
    assert client.get("/api/game/status").json()["enabled"] is True
    assert client.post("/api/game/capture").json()["code"] == "no_region"
    region = {"name": "VN", "monitor": 1, "x": 0.1, "y": 0.7, "w": 0.8, "h": 0.25}
    s = client.put("/api/game/region", json=region).json()
    assert s["active"] == "VN" and s["presets"]["VN"]["w"] == 0.8
    hub.engine.texts = ["村に戻りますか？"]
    line = client.post("/api/game/capture").json()["line"]
    assert line["text"] == "村に戻りますか？"
    edited = client.patch(f"/api/game/lines/{line['id']}", json={"text": "町に戻りますか？"}).json()["line"]
    assert edited["id"] == line["id"] and edited["sentences"][0]["text"] == "町に戻りますか？"
    assert client.get("/api/game/screenshot").headers["content-type"] == "image/jpeg"
    client.delete(f"/api/game/lines/{line['id']}")
    assert client.get("/api/game/lines").json()["lines"] == []
    assert client.post("/api/game/hotkey", json={"hotkey": "banana"}).json()["code"] == "bad_hotkey"
    assert client.post("/api/game/hotkey", json={"hotkey": "f9"}).json()["hotkey"] == "f9"
    assert client.post("/api/game/sources", json={"clipboard": True}).json()["sources"]["clipboard"]["on"] is True
    # settings survive a restart
    assert Hub(screen=FakeScreen(), engine=FakeOcr(), read_clipboard=lambda: "", settings_path=hub._settings_path).settings["active"] == "VN"


def test_region_test_reads_without_adding_a_line(client, hub):
    hub.engine.texts = ["地獄のお酒で、"]
    r = client.post("/api/game/region/test", json={"name": "x", "monitor": 1, "x": 0.1, "y": 0.1, "w": 0.5, "h": 0.1}).json()
    assert r["text"] == "地獄のお酒で、" and r["japanese"] is True and r["preview"].startswith("data:image/png;base64,")
    assert client.get("/api/game/lines").json()["lines"] == []
    hub.engine.texts = [""]
    assert client.post("/api/game/region/test", json={"monitor": 1, "x": 0, "y": 0, "w": 1, "h": 1}).json()["japanese"] is False


def test_off_unless_switched_on(client, monkeypatch):
    monkeypatch.setattr(config, "GAME_ENABLED", False)
    assert client.get("/api/game/status").json() == {"enabled": False}
    for call in (lambda: client.post("/api/game/capture"), lambda: client.get("/api/game/screenshot"), lambda: client.get("/api/game/lines")):
        r = call()
        assert r.status_code == 403 and r.json()["code"] == "disabled"
