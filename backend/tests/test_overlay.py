"""The live overlay, with the screen, pointer, clock, text finder, reader and card window replaced by stand-ins."""
import io
import json
import sys
import types

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import ai, config, reading
from app.game import overlay as ov
from app.game import overlay_window
from app.game import routes as game
from app.game.hub import Hub
from app.main import app

# Text on a 1920x1080 monitor, as (left, top, right, bottom) in screen pixels, each drawn in its own grey.
SPEECH = [(400, 60, 1300, 110), (400, 125, 1100, 175)]          # two lines of one speech
BUTTON = (800, 600, 1100, 645)
TEXTS = {90: "地獄のお酒で酔わせてあげる", 150: "次のラウンドに挑む", 200: "雰囲気を変えて"}


class Screen:
    """A desktop with two monitors: the main one at (0, 0) and one to its left."""

    def __init__(self):
        self.picture = Image.new("RGB", (1920, 1080), "black")
        self.draw(SPEECH, 90)
        self.draw([BUTTON], 150)

    def draw(self, rects, grey):
        d = ImageDraw.Draw(self.picture)
        for r in rects:
            d.rectangle((r[0], r[1], r[2] - 1, r[3] - 1), fill=(grey, grey, grey))

    def available(self):
        return ""

    def monitors(self):
        return [{"id": 1, "width": 1920, "height": 1080, "left": 0, "top": 0},
                {"id": 2, "width": 1920, "height": 1080, "left": -1920, "top": 0}]

    def grab_area(self, left, top, width, height):
        self.origin = (left, top)
        canvas = Image.new("RGB", (width, height), "black")
        canvas.paste(self.picture, (-left, -top))       # the left monitor is empty
        return canvas


class Finder:
    """Finds the drawn rectangles in the grabbed area; text cut by the area's edge is found up to the edge."""
    name = "fake"

    def __init__(self, screen):
        self.screen, self.calls = screen, []

    def available(self):
        return ""

    def find(self, image):
        ox, oy = self.screen.origin
        self.calls.append(image.size)
        found = []
        for r in SPEECH + [BUTTON]:
            l, t = max(0, r[0] - ox), max(0, r[1] - oy)
            rr, b = min(image.width, r[2] - ox), min(image.height, r[3] - oy)
            if rr - l >= 8 and b - t >= 8:
                found.append((l, t, rr, b))
        return found


class Ocr:
    """'Reads' a crop by its most common non-black grey."""
    name, state = "fake", "ready"

    def __init__(self):
        self.calls = 0

    def available(self):
        return ""

    def read(self, image):
        self.calls += 1
        greys = [c for n, c in sorted(image.convert("L").getcolors(1 << 16), reverse=True) if c > 0]
        return TEXTS.get(greys[0], "") if greys else ""


class Window:
    """Records what the card window is told; places the card right below the text, like the real one."""

    def __init__(self):
        self.on_placed, self.shown, self.hidden = None, [], 0

    def problem(self):
        return ""

    def start(self):
        pass

    def stop(self):
        pass

    def show(self, card, rect, monitor):
        self.shown.append((card, rect, monitor))
        self.on_placed(card["seq"], (rect[0], rect[3] + 8, rect[0] + 440, rect[3] + 208))

    def hide(self):
        self.hidden += 1


class Pointer:
    def __init__(self):
        self.at = (0, 0)

    def problem(self):
        return ""

    def __call__(self):
        return self.at


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GAME_ENABLED", True)
    screen = Screen()
    finder, ocr, window, pointer = Finder(screen), Ocr(), Window(), Pointer()
    hub = Hub(screen=screen, engine=ocr, read_clipboard=lambda: "", settings_path=tmp_path / "game.json",
              finder=finder, freezer=types.SimpleNamespace(visible=False, problem=lambda: "", start=lambda: None,
                                                           stop=lambda: None, hide=lambda: None),
              overlay_window=window, pointer=pointer, background=False)
    clock = Clock()
    hub.overlay.clock = clock
    monkeypatch.setattr(game, "hub", hub)
    return types.SimpleNamespace(hub=hub, overlay=hub.overlay, screen=screen, finder=finder, ocr=ocr, window=window,
                                 pointer=pointer, clock=clock)


def rest(rig, x, y, seconds=0.5):
    """Leave the pointer at (x, y) for a while, looking every 40 ms like the real loop."""
    rig.pointer.at = (x, y)
    end = rig.clock.now + seconds
    while rig.clock.now < end:
        rig.overlay.step()
        rig.clock.now += 0.04


def test_resting_on_text_shows_its_card(rig):
    rig.overlay.set_active(True)
    assert rig.overlay.active
    rest(rig, 700, 90, 0.2)                     # not long enough yet
    assert rig.window.shown == [] and rig.ocr.calls == 0
    rest(rig, 702, 91, 0.3)                     # a small wobble still counts as resting
    card, rect, monitor = rig.window.shown[-1]
    # Both lines of the speech were read together, and the card sits under the text on the main monitor.
    assert card["text"] == TEXTS[90] and card["seq"] == 1 and card["english"] is False
    assert rect == (400, 60, 1300, 175) and monitor == (0, 0, 1920, 1080)
    assert [w["base"] for w in card["words"]][:2] == ["地獄", "酒"]
    assert card["sentences"][0]["items"]
    # Each line pointed at also goes into the Play feed, once.
    assert [(l["text"], l["source"]) for l in rig.hub.lines] == [(TEXTS[90], "overlay")]
    rest(rig, 900, 150, 3)                      # moving around on the text: no new reads, no hiding
    assert len(rig.window.shown) == 1 and rig.ocr.calls == 1 and rig.window.hidden == 0


def test_leaving_hides_the_card_and_pointing_again_is_instant(rig):
    rig.overlay.set_active(True)
    rest(rig, 950, 620)
    assert rig.window.shown[-1][0]["text"] == TEXTS[150]
    rest(rig, 1600, 900, 1.0)                   # empty screen: the card goes, and nothing is read there twice
    assert rig.window.hidden == 1 and rig.overlay.shown is None
    finds = len(rig.finder.calls)
    rest(rig, 1600, 900, 2.0)
    assert len(rig.finder.calls) == finds
    rest(rig, 950, 620)                         # back on the button: remembered by its look, not read again
    assert rig.window.shown[-1][0]["text"] == TEXTS[150] and rig.ocr.calls == 1
    assert len(rig.finder.calls) == finds
    assert len(rig.hub.lines) == 1
    rest(rig, 700, 90)                          # another line, then the button again: it moves back to the top
    rest(rig, 1600, 900, 1.0)
    rest(rig, 950, 620)
    assert [l["text"] for l in rig.hub.lines] == [TEXTS[90], TEXTS[150]]


def test_the_card_stays_while_the_pointer_is_on_it(rig):
    rig.overlay.set_active(True)
    rest(rig, 950, 620)
    assert rig.overlay.card_rect == (800, 653, 1240, 853)
    rest(rig, 1000, 700, 2.0)                   # moved down onto the card
    assert rig.window.hidden == 0 and rig.overlay.shown is not None


def test_the_card_follows_text_that_changes(rig):
    rig.overlay.set_active(True)
    rest(rig, 700, 90)
    rig.screen.draw(SPEECH, 200)                # the dialogue moved on
    rest(rig, 700, 90, 1.2)
    assert [c["text"] for c, _, _ in rig.window.shown] == [TEXTS[90], TEXTS[200]]
    assert rig.window.shown[-1][0]["seq"] == 2
    assert [l["text"] for l in rig.hub.lines] == [TEXTS[90], TEXTS[200]]


def test_text_cut_off_by_the_searched_area_is_found_on_the_whole_monitor(rig):
    rig.overlay.set_active(True)
    rest(rig, 450, 90)                          # near the left end of a 900-pixel speech: the area cuts it
    assert rig.window.shown[-1][1] == (400, 60, 1300, 175)
    assert rig.finder.calls[-1] == (1920, 1080)


def test_freeze_frame_and_turning_off_hide_the_card(rig):
    rig.overlay.set_active(True)
    rest(rig, 700, 90)
    rig.hub.scenes.freezer.visible = True
    rest(rig, 700, 90, 0.1)
    assert rig.window.hidden == 1
    rig.hub.scenes.freezer.visible = False
    rest(rig, 950, 620)
    rig.overlay.toggle()
    assert not rig.overlay.active and rig.window.hidden == 2
    shown = len(rig.window.shown)
    rest(rig, 700, 90)
    assert len(rig.window.shown) == shown


def test_overlay_routes_and_settings(rig):
    client = TestClient(app)
    s = client.get("/api/game/status").json()["overlay"]
    assert s == {"problem": "", "hotkey": "ctrl+shift+l", "active": False, "english": False}
    assert client.post("/api/game/overlay", json={"on": True}).json()["overlay"]["active"] is True
    assert client.get("/api/game/overlay/card").json() == {"card": None}
    rest(rig, 950, 620)
    assert client.get("/api/game/overlay/card").json()["card"]["text"] == TEXTS[150]
    r = client.post("/api/game/overlay-settings", json={"hotkey": "ctrl+shift+k"})
    assert r.status_code == 400 and "Scene" in r.json()["message"]
    r = client.post("/api/game/overlay-settings", json={"hotkey": "F9", "english": True}).json()["overlay"]
    assert r["hotkey"] == "f9" and r["english"] is True
    assert client.post("/api/game/hotkey", json={"hotkey": "f9"}).status_code == 400
    # The Scene and overlay hotkeys can be switched off from the app.
    r = client.post("/api/game/sources", json={"scene": False, "overlay": False}).json()["sources"]
    assert r["scene"]["on"] is False and r["overlay"]["on"] is False
    assert client.post("/api/game/overlay", json={"on": False}).json()["overlay"]["active"] is False


def test_overlay_cant_start_without_its_parts(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GAME_ENABLED", True)
    hub = Hub(screen=Screen(), engine=Ocr(), read_clipboard=lambda: "", settings_path=tmp_path / "game.json",
              finder=Finder(Screen()), freezer=types.SimpleNamespace(visible=False, problem=lambda: "x"),
              background=False)
    if sys.platform != "win32":
        assert "Windows" in hub.overlay.problem()
    hub.overlay.set_active(True)
    assert not hub.overlay.active and "can't start" in hub.notice


def test_word_meanings():
    words = reading.meanings(reading.read("あの雰囲気を変えてあげる。ダーリン、先に挑む"))
    by = {w["base"]: w for w in words}
    assert "あの" not in by and by["変える"]["steps"] == ["て-form"]
    assert by["雰囲気"]["head"] == [["雰囲気", "ふんいき"]] and "atmosphere" in by["雰囲気"]["gloss"]
    assert by["あげる"]["head"] == [["あげる", None]]                    # written in kana, shown in kana
    assert by["先"]["head"] == [["先", "さき"]]                          # the reading the tokenizer heard


def test_translation_is_asked_once_per_line(monkeypatch):
    calls = []
    monkeypatch.setattr(ai, "ask", lambda prompt, schema: calls.append(prompt) or {"translation": "Let's change the mood."})
    client = TestClient(app)
    for _ in range(2):
        assert client.post("/api/ai/translate", json={"text": "雰囲気を変えて"}).json() == {"translation": "Let's change the mood."}
    assert len(calls) == 1 and "雰囲気を変えて" in calls[0]


# ---- the card window program ----
def test_card_goes_below_the_text_or_above_it_and_stays_on_screen():
    place = overlay_window.place
    assert place((400, 60, 1300, 175), (0, 0, 1920, 1080), 460, 300) == (400, 183, 460, 300)
    assert place((400, 900, 1300, 950), (0, 0, 1920, 1080), 460, 300) == (400, 592, 460, 300)     # no room below
    assert place((1700, 60, 1900, 100), (0, 0, 1920, 1080), 460, 300) == (1452, 108, 460, 300)    # kept on screen
    assert place((-1500, 60, -1000, 100), (-1920, 0, 0, 1080), 460, 2000)[3] == 1080 - 100 - 16   # too tall: cut


def test_card_window_program_follows_commands(monkeypatch, capsys):
    calls = []

    class Win:
        def __init__(self, kw):
            self.kw = kw
            self.events = types.SimpleNamespace(loaded=types.SimpleNamespace(__iadd__=None))

        def evaluate_js(self, script):
            calls.append(("js", script))
            # the page draws the card and reports its size
            if "sakubunOverlay(" in script:
                card = json.loads(script.split("sakubunOverlay(", 1)[1].rsplit(")", 1)[0])
                self.kw["js_api"].fit(card["seq"], 460, 240)

        def destroy(self):
            fake.windows.remove(self)

    class Events:
        def __init__(self):
            self.loaded = self

        def __iadd__(self, fn):
            return self

    made = []

    def create_window(title, **kw):
        w = Win(kw)
        w.events = Events()
        made.append(w)
        fake.windows.append(w)
        return w

    fake = types.SimpleNamespace(windows=[], create_window=create_window, start=lambda func: func())
    monkeypatch.setitem(sys.modules, "webview", fake)

    class Native:
        @staticmethod
        def handle(win):
            return 42

        @staticmethod
        def show(hwnd, x, y, w, h):
            calls.append(("show", hwnd, x, y, w, h))

        @staticmethod
        def hide(hwnd):
            calls.append(("hide", hwnd))

        @staticmethod
        def foreground():
            return 7

        @staticmethod
        def refocus(hwnd):
            calls.append(("refocus", hwnd))

    card = {"seq": 3, "text": "雰囲気を変えて", "sentences": [], "words": [], "english": False}
    commands = [{"cmd": "show", "card": card, "rect": [800, 600, 1100, 645], "monitor": [0, 0, 1920, 1080]},
                {"cmd": "hide"}, {"cmd": "hide"}, {"cmd": "quit"}]
    monkeypatch.setattr(sys, "stdin", io.StringIO("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in commands)))
    overlay_window.main(8123, native=Native)
    (win,) = made
    assert win.kw["url"] == "http://127.0.0.1:8123/#overlay"
    assert win.kw["focus"] is False and win.kw["hidden"] is True and win.kw["on_top"] is True
    assert calls[0][0] == "js" and "雰囲気を変えて" in calls[0][1]
    assert calls[1] == ("show", 42, 800, 653, 460, 240)
    assert calls[2:] == [("hide", 42)]                     # hiding twice only hides once
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert events[0] == {"event": "placed", "seq": 3, "rect": [800, 653, 1260, 893]}
    assert fake.windows == []


def test_clearing_one_feed_keeps_the_other(rig):
    client = TestClient(app)
    rig.hub.add_line("地獄のお酒で酔わせてあげる", "hotkey")
    rig.hub.add_line("次のラウンドに挑む", "overlay")
    rig.hub.add_line("雰囲気を変えて", "clipboard")
    client.delete("/api/game/lines?keep=overlay")
    assert [l["source"] for l in rig.hub.lines] == ["overlay"]
    rig.hub.add_line("雰囲気を変えて", "clipboard")
    client.delete("/api/game/lines?only=overlay")
    assert [l["source"] for l in rig.hub.lines] == ["clipboard"]
    client.delete("/api/game/lines")
    assert list(rig.hub.lines) == []
