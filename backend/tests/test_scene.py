"""Scene mode with the screen, the text finder, the reader and the freeze window replaced by stand-ins."""
import asyncio
import json
import sys
import types
import io
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import ai, config, reading
from app.game import routes as game
from app.game import scene as scene_module
from app.game.hub import Hub
from app.game.scene import group_lines, merge_pieces
from app.main import app

DIALOGUE = [(480, 49, 1053, 102), (480, 124, 1290, 169)]                 # two lines of one speech
BUTTONS = [(685, 410, 1132, 457), (571, 558, 1246, 613), (758, 874, 1052, 919)]


class FakeScreen:
    def available(self):
        return ""

    def monitors(self):
        return [{"id": 1, "width": 2000, "height": 1577, "left": 0, "top": 0},
                {"id": 2, "width": 1920, "height": 1080, "left": -1920, "top": 0}]

    def grab(self, monitor):
        self.monitor = monitor
        return Image.new("RGB", (2000, 1577), "black")


class FakeFinder:
    name = "fake"

    def __init__(self, rects):
        self.rects = rects

    def available(self):
        return ""

    def find(self, image):
        return list(self.rects)


class FakeOcr:
    name, state = "fake", "ready"

    def __init__(self, *texts):
        self.texts = list(texts)

    def available(self):
        return ""

    def read(self, image):
        return self.texts.pop(0) if self.texts else ""


class FakeFreezer:
    def __init__(self):
        self.visible, self.shown, self.excluded = False, [], False

    def problem(self):
        return ""

    def start(self):
        pass

    def stop(self):
        pass

    def show(self, scene_id, rank, live=False):
        self.visible = True
        self.shown.append((scene_id, rank, live))

    def hide(self):
        self.visible = False


@pytest.fixture
def hub(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GAME_ENABLED", True)
    h = Hub(screen=FakeScreen(), engine=FakeOcr("ダーリン。地獄のお酒で、死んじゃうくらいに酔わせてあげる。", "次のラウンドに挑む", "５００", "探索を続ける"),
            read_clipboard=lambda: "", settings_path=tmp_path / "game.json",
            finder=FakeFinder(DIALOGUE + BUTTONS), freezer=FakeFreezer())
    monkeypatch.setattr(game, "hub", h)
    return h


def wait_read(hub, scene_id):
    deadline = time.time() + 5
    while any(b["status"] == "reading" for b in hub.scenes.get(scene_id)["blocks"]):
        assert time.time() < deadline
        time.sleep(0.02)
    return hub.scenes.get(scene_id)


def test_lines_of_one_speech_are_grouped_and_buttons_are_not():
    blocks = group_lines(BUTTONS + DIALOGUE)
    assert blocks[0] == DIALOGUE and [b for b in blocks[1:]] == [[r] for r in BUTTONS]


def test_pieces_of_one_line_are_joined():
    # Large lettering split into three overlapping boxes (seen on a real game screen) becomes one line...
    assert merge_pieces([(631, 375, 828, 541), (768, 392, 1199, 527), (1135, 410, 1349, 551)]) == [(631, 375, 1349, 551)]
    # ...and so do two pieces of a line side by side with almost no gap; separate things stay separate.
    assert merge_pieces([(100, 100, 300, 140), (305, 102, 500, 141)]) == [(100, 100, 500, 141)]
    assert merge_pieces(BUTTONS + DIALOGUE) == BUTTONS + DIALOGUE
    assert merge_pieces([(100, 100, 300, 140), (360, 100, 500, 140)]) == [(100, 100, 300, 140), (360, 100, 500, 140)]


def test_vertical_lines_stay_separate():
    vertical = [(900, 100, 950, 600), (840, 100, 890, 600)]                 # 縦書き columns
    assert len(group_lines(vertical)) == 2


def test_scene_is_found_grouped_and_read(hub):
    scene = hub.scenes.capture("button")
    assert [b["lines"] for b in scene["blocks"]] == [2, 1, 1, 1] and all(b["status"] == "reading" for b in scene["blocks"])
    assert scene["image"] == f"/api/game/scenes/{scene['id']}/image" and "_px" not in scene["blocks"][0]
    done = wait_read(hub, scene["id"])
    assert [b["status"] for b in done["blocks"]] == ["done", "done", "empty", "done"]     # "５００" has no Japanese
    assert done["blocks"][0]["sentences"][0]["items"] and 0.2 < done["blocks"][0]["x"] < 0.3
    # Each word also has its meaning, for the overlay's card (shown when the word is clicked).
    words = [i for s in done["blocks"][0]["sentences"] for i in s["items"] if i["t"] == "w"]
    assert words[0]["s"] == "ダーリン" and words[0]["gloss"] == "darling"
    assert hub.scenes.picture(scene["id"])[:2] == b"\xff\xd8"                          # a JPEG for the app


def test_blocks_reach_the_feed_as_they_are_read(hub):
    async def run():
        hub.bind_loop(asyncio.get_running_loop())
        q = hub.subscribe()
        await asyncio.to_thread(hub.scenes.capture, "button")
        events = [await asyncio.wait_for(q.get(), 3) for _ in range(5)]
        hub.unsubscribe(q)
        return events
    events = asyncio.run(run())
    assert events[0]["type"] == "scene" and {e["type"] for e in events[1:]} == {"scene_block"}
    assert events[1]["block"]["text"].startswith("ダーリン")


def test_scene_hotkey_opens_the_overlay_then_closes_it(hub):
    hub.scenes.hotkey_pressed()                                               # capture + overlay over the game
    assert hub.scenes.freezer.shown == [(1, 1, True)]                         # monitor 1 is second from the left; live
    hub.scenes.hotkey_pressed()                                               # pressed again: back to the game
    assert hub.scenes.freezer.visible is False and len(hub.scenes.items) == 1
    hub.set_scene_settings(background="snapshot")
    hub.scenes.hotkey_pressed()
    assert hub.scenes.freezer.shown[-1] == (2, 1, False)                      # over the captured picture
    hub.scenes.hotkey_pressed()
    hub.set_scene_settings(freeze=False)
    hub.scenes.hotkey_pressed()
    assert len(hub.scenes.freezer.shown) == 2 and len(hub.scenes.items) == 3   # captured, no overlay


def test_live_game_behind_the_overlay(hub):
    with TestClient(app) as client:
        scene = client.post("/api/game/scenes", json={}).json()["scene"]
        url = f"/api/game/scenes/{scene['id']}/live?w=1000"
        assert client.get(url).status_code == 410                         # the overlay isn't open
        hub.scenes.freezer.visible = True
        hub.scenes.freezer.exclude_error = 87
        r = client.get(url)                                               # open, but in its own screenshots
        assert r.status_code == 409 and r.json()["code"] == "live_unavailable" and "(error 87)" in r.json()["message"]
        hub.scenes.freezer.excluded = True
        r = client.get(url)
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
        assert Image.open(io.BytesIO(r.content)).size == (1000, 788)       # shrunk to the width asked for
        assert client.get("/api/game/scenes/99/live").status_code == 404


def test_rescan_doesnt_hide_an_overlay_left_out_of_screenshots(hub, monkeypatch):
    monkeypatch.setattr(scene_module, "RESCAN_WAIT", 0)
    hub.scenes.hotkey_pressed()
    hub.scenes.freezer.excluded = True
    hidden = []
    hub.scenes.freezer.hide = lambda: hidden.append(1)
    hub.scenes.rescan()
    assert hidden == [] and len(hub.scenes.items) == 2


def test_rescan_hides_the_overlay_for_the_screenshot(hub, monkeypatch):
    monkeypatch.setattr(scene_module, "RESCAN_WAIT", 0)
    seen = []
    grab = hub.screen.grab
    hub.screen.grab = lambda m: seen.append(hub.scenes.freezer.visible) or grab(m)
    hub.scenes.hotkey_pressed()
    with TestClient(app) as client:
        scene = client.post("/api/game/freeze/rescan").json()["scene"]
    assert scene["id"] == 2 and [s[0] for s in hub.scenes.freezer.shown] == [1, 2]
    assert seen == [False, False] and hub.scenes.freezer.visible             # the overlay wasn't in the picture


def test_scene_monitor_follows_the_setting_or_the_region(hub):
    hub.scenes.capture()
    assert hub.screen.monitor == 1
    hub.save_region("VN", {"monitor": 2, "x": 0.1, "y": 0.7, "w": 0.8, "h": 0.2})
    hub.scenes.capture()
    assert hub.screen.monitor == 2
    hub.set_scene_settings(monitor=1)
    hub.scenes.capture()
    assert hub.screen.monitor == 1


def test_hotkeys_must_differ(hub):
    from app.game import GameError
    with pytest.raises(GameError, match="Visual novel"):
        hub.set_scene_settings(hotkey_combo="ctrl+shift+j")
    with pytest.raises(GameError, match="Scene hotkey"):
        hub.set_hotkey("ctrl+shift+k")


def test_scene_routes(hub):
    with TestClient(app) as client:
        status = client.get("/api/game/status").json()["scene"]
        assert status["hotkey"] == "ctrl+shift+k" and status["freeze"] is True and status["problem"] == ""
        scene = client.post("/api/game/scenes", json={}).json()["scene"]
        assert hub.scenes.freezer.shown == []                                 # from the app: no freeze unless asked
        wait_read(hub, scene["id"])
        assert client.get(scene["image"]).headers["content-type"] == "image/jpeg"
        assert client.get(f"/api/game/scenes/{scene['id']}").json()["scene"]["blocks"][1]["text"] == "次のラウンドに挑む"
        fixed = client.patch(f"/api/game/scenes/{scene['id']}/blocks/3", json={"text": "５ラウンド先に挑む"}).json()["block"]
        assert fixed["status"] == "done" and fixed["edited"] and fixed["sentences"]
        assert len(client.get("/api/game/scenes").json()["scenes"]) == 1
        assert client.post("/api/game/scene-settings", json={"hotkey": "ctrl+alt+k", "freeze": False}).json()["scene"]["hotkey"] == "ctrl+alt+k"
        assert status["background"] == "live"
        r = client.post("/api/game/scene-settings", json={"background": "snapshot"}).json()["scene"]
        assert r["background"] == "snapshot"
        assert client.post("/api/game/scene-settings", json={"background": "blurry"}).status_code == 422
        # The Scene hotkey can be switched off from the app.
        assert client.post("/api/game/sources", json={"scene": False}).json()["sources"]["scene"]["on"] is False
        client.post("/api/game/freeze/close")
        client.delete(f"/api/game/scenes/{scene['id']}")
        assert client.get(f"/api/game/scenes/{scene['id']}").status_code == 404


def test_scene_mode_reports_missing_packages(hub):
    hub.scenes.finder.available = lambda: "the rapidocr_onnxruntime package is not installed"
    from app.game import GameError
    with pytest.raises(GameError, match="rapidocr"):
        hub.scenes.capture()
    assert "rapidocr" in hub.status()["scene"]["problem"]


def test_freeze_window_program_follows_commands(monkeypatch, capsys):
    """The window program itself, with pywebview replaced: open, reuse, move to another monitor, quit."""
    import io
    import json
    import sys
    import types

    from app.game import freeze

    class Event:
        def __init__(self):
            self.handlers = []

        def __iadd__(self, fn):
            self.handlers.append(fn)
            return self

    class Win:
        def __init__(self, kw):
            self.kw, self.calls = kw, []
            self.events = types.SimpleNamespace(shown=Event())

        def load_url(self, url): self.calls.append(("load", url))
        def show(self): self.calls.append("show")
        def hide(self): self.calls.append("hide")
        def destroy(self):
            self.calls.append("destroy")
            fake.windows.remove(self)

    left, main = types.SimpleNamespace(x=-1920, y=0, width=1920, height=1080), types.SimpleNamespace(x=0, y=0, width=2560, height=1440)
    fake, made = types.SimpleNamespace(screens=[main, left], windows=[]), []

    def create_window(title, **kw):
        made.append(Win(kw))
        fake.windows.append(made[-1])
        return made[-1]
    fake.create_window = create_window
    fake.start = lambda func: func()
    monkeypatch.setitem(sys.modules, "webview", fake)
    commands = [{"cmd": "show", "scene": 3, "screen": 1}, {"cmd": "hide"}, {"cmd": "show", "scene": 4, "screen": 1},
                {"cmd": "show", "scene": 5, "screen": 0}, {"cmd": "show", "scene": 6, "screen": 0, "live": True},
                {"cmd": "quit"}]
    monkeypatch.setattr(sys, "stdin", io.StringIO("".join(json.dumps(c) + "\n" for c in commands)))
    freeze.main(8123, exclude=lambda w: (True, 0), watch=False)
    for w in made[1:]:
        for fn in w.events.shown.handlers:
            fn()                                  # pywebview: the window is up; it leaves itself out of screenshots
    anchor, first, second = made
    assert anchor.kw["hidden"] is True
    # Monitors count from the left, like the screenshots: 1 is the main one, 0 the one to its left.
    assert first.kw["url"] == "http://127.0.0.1:8123/#freeze-3" and first.kw["screen"] is main and first.kw["fullscreen"]
    assert "transparent" not in first.kw            # see-through windows came out black on a real PC
    assert first.calls == ["hide", ("load", "http://127.0.0.1:8123/#freeze-4"), "show", "destroy"]
    assert second.kw["screen"] is left and second.kw["url"].endswith("#freeze-5")
    # A live overlay is the same window with "-live" on the page's address.
    assert second.calls == [("load", "http://127.0.0.1:8123/#freeze-6-live"), "show", "destroy"]
    assert fake.windows == []                       # quitting closes everything
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [e["event"] for e in events] == ["shown", "hidden", "shown", "shown", "shown", "excluded", "excluded"]
    assert events[-1] == {"event": "excluded", "ok": True, "error": 0}


def test_every_word_carries_its_meaning():
    items = [i for s in reading.with_meanings(reading.read("あの雰囲気を変えてあげる。先に挑む")) for i in s["items"] if i["t"] == "w"]
    by = {i["s"]: i for i in items}
    assert "atmosphere" in by["雰囲気"]["gloss"] and by["雰囲気"]["head"] == [["雰囲気", "ふんいき"]]
    assert by["変えて"]["head"] == [["変", "か"], ["える", None]] and by["変えて"]["gloss"].startswith("to change")
    assert by["あげる"]["head"] == [["あげる", None]]                    # written in kana, shown in kana
    assert by["先"]["head"] == [["先", "さき"]]                          # the reading the tokenizer heard
    assert by["を"]["gloss"] and by["あの"]["gloss"]                    # particles and common words too


def test_window_program_quits_when_its_server_is_gone():
    from app.game import freeze
    answers = iter([True, False, True, False, False, False])
    quit_calls = []
    freeze.watch_server("http://x/", "b1", lambda: quit_calls.append(1), every=0, misses=3, alive=lambda base, boot: next(answers))
    assert quit_calls == [1]                                  # three misses in a row, not before

    class Opener:
        def __init__(self, body):
            self.body = body

        def open(self, url, timeout):
            if self.body is None:
                raise OSError("connection refused")
            return io.BytesIO(json.dumps(self.body).encode())
    assert freeze.server_alive("http://x/", "b1", Opener({"boot": "b1"})) is True
    assert freeze.server_alive("http://x/", "b1", Opener({"boot": "b2"})) is False   # a restarted server
    assert freeze.server_alive("http://x/", "b1", Opener(None)) is False
    listing = ("4242\tC:\\Python\\python.exe -m app.game.freeze 8000 9a8b7c\n"
               "4243\tC:\\Python\\python.exe -m app\n"                      # the server itself: left alone
               "4244\tpythonw.exe -m app.game.overlay_window 8000\n"         # from the version before
               "garbage line\n")
    run = lambda *a, **k: types.SimpleNamespace(stdout=listing)
    assert freeze.leftover_windows("win32", run) == [4242, 4244]
    assert freeze.leftover_windows("linux", run) == []


def test_status_tells_helper_windows_which_server_this_is():
    assert TestClient(app).get("/api/status").json()["boot"] == config.BOOT


def test_dark_live_frames_fall_back_to_the_snapshot(hub):
    bright = Image.new("RGB", (2000, 1577), (180, 160, 200))
    hub.screen.grab = lambda m: bright
    scene = hub.scenes.capture("button")
    hub.scenes.freezer.visible = hub.scenes.freezer.excluded = True
    assert hub.scenes.live_frame(scene["id"], 800)[:2] == b"\xff\xd8"
    hub.screen.grab = lambda m: Image.new("RGB", (2000, 1577), (12, 12, 12))   # black, or the overlay itself
    from app.game import GameError
    with pytest.raises(GameError) as e:
        hub.scenes.live_frame(scene["id"], 800)
    assert e.value.code == "live_blocked" and e.value.status == 409 and "brightness 12" in e.value.message
    assert "_light" not in scene


def test_window_handle_learns_whether_it_is_left_out_of_screenshots():
    from app.game.freeze import FreezeWindow
    w = FreezeWindow(8123)
    proc = types.SimpleNamespace(stdout=['{"event": "shown"}\n', 'not json\n', '{"event": "excluded", "ok": true}\n'])
    w._listen(proc)
    assert w.excluded is True and w.visible is False       # the program ended, so the window is gone
    w._listen(types.SimpleNamespace(stdout=['{"event": "excluded", "ok": false, "error": 5}\n']))
    assert w.excluded is False and w.exclude_error == 5
