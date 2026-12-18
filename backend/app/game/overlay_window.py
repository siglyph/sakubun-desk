"""The live overlay's card: a small always-on-top window that shows what the text under the pointer means.

Like the freeze-frame window (freeze.py) it is a separate program, `python -m app.game.overlay_window <port>`,
because window toolkits need the main thread, and the server sends it one JSON line per command. It uses
pywebview (Edge WebView2 on Windows) to show the app's own page at /#overlay, which draws the card.

The card must never take the keyboard from the game, so it is created unable to be activated and is shown
and moved with Windows calls that don't activate it. The page measures the card and calls `fit` (through
pywebview's JavaScript bridge) with its size in screen pixels; the program then puts the window just
below the text it describes, or above it when there is no room below, and tells the server where it went.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import threading
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent.parent
GAP = 8               # pixels between the text and the card


class OverlayWindow:
    """The server's handle on the card window program."""

    def __init__(self, port: int):
        self.port = port
        self.on_placed = None                     # called with (seq, rect) when the card has been put on screen
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def problem(self) -> str:
        if sys.platform != "win32":
            return "the overlay works only when the server runs on Windows"
        if importlib.util.find_spec("webview") is None:
            return "the pywebview package is not installed"
        return ""

    def start(self) -> None:
        with self._lock:
            if self.problem() or (self._proc and self._proc.poll() is None):
                return
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._proc = subprocess.Popen([sys.executable, "-m", "app.game.overlay_window", str(self.port)], cwd=BACKEND,
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                                          creationflags=flags)
            threading.Thread(target=self._listen, args=(self._proc,), daemon=True, name="overlay-events").start()

    def _listen(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("event") == "placed" and self.on_placed:
                self.on_placed(int(event.get("seq", 0)), event.get("rect"))

    def _send(self, command: dict) -> None:
        self.start()
        with self._lock:
            if not self._proc or self._proc.poll() is not None:
                return
            try:
                self._proc.stdin.write(json.dumps(command, ensure_ascii=False) + "\n")
                self._proc.stdin.flush()
            except OSError:
                self._proc = None

    def show(self, card: dict, rect, monitor) -> None:
        self._send({"cmd": "show", "card": card, "rect": list(rect), "monitor": list(monitor) if monitor else None})

    def hide(self) -> None:
        self._send({"cmd": "hide"})

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            try:
                proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                proc.stdin.flush()
                proc.wait(5)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()


# ---------------- the window program ----------------
def _emit(event: dict) -> None:
    print(json.dumps(event), flush=True)


def place(rect, monitor, width: int, height: int) -> tuple[int, int, int, int]:
    """Where the card goes: (x, y, width, height) in screen pixels. Below the text, else above, never off screen."""
    l, t, r, b = rect
    ml, mt, mr, mb = monitor or (l - 2000, t - 2000, r + 2000, b + 2000)
    width = min(width, mr - ml - 2 * GAP)
    below, above = mb - b - 2 * GAP, t - mt - 2 * GAP
    if height <= below or below >= above:
        height = min(height, below)
        y = b + GAP
    else:
        height = min(height, above)
        y = t - GAP - height
    x = min(max(l, ml + GAP), mr - GAP - width)
    return int(x), int(y), int(width), int(max(40, height))


class _Native:
    """The Windows calls that show, move and hide the card without taking the keyboard from the game."""
    HWND_TOPMOST, SWP_NOACTIVATE, SWP_SHOWWINDOW, SW_HIDE, SW_SHOWNOACTIVATE = -1, 0x0010, 0x0040, 0, 4

    @staticmethod
    def handle(win) -> int:
        return int(win.native.Handle.ToInt64())

    @classmethod
    def show(cls, hwnd: int, x: int, y: int, w: int, h: int) -> None:
        import ctypes
        user32 = ctypes.windll.user32
        # ShowWindow tells the window toolkit (and so the web view) that it is visible; SetWindowPos then puts
        # it in place and on top. Neither activates it.
        user32.ShowWindow(hwnd, cls.SW_SHOWNOACTIVATE)
        user32.SetWindowPos(hwnd, cls.HWND_TOPMOST, x, y, w, h, cls.SWP_NOACTIVATE | cls.SWP_SHOWWINDOW)

    @classmethod
    def hide(cls, hwnd: int) -> None:
        import ctypes
        ctypes.windll.user32.ShowWindow(hwnd, cls.SW_HIDE)

    @staticmethod
    def foreground() -> int:
        import ctypes
        return ctypes.windll.user32.GetForegroundWindow()

    @staticmethod
    def refocus(hwnd: int) -> None:
        import ctypes
        if hwnd:
            ctypes.windll.user32.SetForegroundWindow(hwnd)


def _real_pixels() -> None:
    """Count in real pixels on every monitor, like the server's screenshots and pointer, whatever the scaling.
    Must come before pywebview starts, which would otherwise pick a mode that is only right on one monitor."""
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # per-monitor (v2)
        except (AttributeError, OSError):
            pass


def main(port: int, native=_Native) -> None:
    _real_pixels()
    import webview

    state = {"show": None, "fit": None, "visible": False, "placed": None}
    lock = threading.Lock()
    base = f"http://127.0.0.1:{port}/"

    def apply() -> None:
        """Put the card on screen once both the server's text position and the page's size are in."""
        with lock:
            shown, fit = state["show"], state["fit"]
            if not shown or not fit or fit[0] != shown["card"]["seq"]:
                return
            x, y, w, h = place(shown["rect"], shown["monitor"], fit[1], fit[2])
            if state["visible"] and state["placed"] == (fit[0], x, y, w, h):
                return                            # already there
            native.show(native.handle(win), x, y, w, h)
            state["visible"], state["placed"] = True, (fit[0], x, y, w, h)
        _emit({"event": "placed", "seq": fit[0], "rect": [x, y, x + w, y + h]})

    class Bridge:
        """Called by the page (window.pywebview.api.fit) with the card's size in screen pixels."""

        def fit(self, seq, width, height):
            state["fit"] = (int(seq), int(width), int(height))
            apply()
            return True

    def commands() -> None:
        for line in sys.stdin:
            try:
                cmd = json.loads(line)
            except ValueError:
                continue
            action = cmd.get("cmd")
            if action == "show":
                state["show"] = cmd
                # The page draws the card, measures it and calls fit; apply() then places the window.
                win.evaluate_js(f"window.sakubunOverlay && window.sakubunOverlay({json.dumps(cmd['card'], ensure_ascii=False)})")
                apply()
            elif action == "hide":
                with lock:
                    state["show"], state["fit"] = None, None
                    if state["visible"]:
                        native.hide(native.handle(win))
                        state["visible"] = False
                _emit({"event": "hidden"})
            elif action == "quit":
                break
        for w in list(webview.windows):
            w.destroy()

    game = native.foreground()
    # Created hidden and unable to take focus (focus=False); shown later only by native.show.
    win = webview.create_window("Sakubun Desk overlay", url=f"{base}#overlay", js_api=Bridge(), width=460, height=300,
                                frameless=True, easy_drag=False, on_top=True, focus=False, hidden=True,
                                background_color="#FFFFFF")
    # In case creating the window took the focus anyway, hand it back to the game once the page is up.
    win.events.loaded += lambda: native.refocus(game) if native.foreground() != game else None
    webview.start(commands)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 8000)
