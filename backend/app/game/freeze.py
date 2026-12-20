"""The overlay: a captured scene shown over the game, full screen, with its text boxes outlined.

Like Steam's overlay, it comes up on a hotkey and takes the mouse and keyboard until it is closed. Behind
the boxes is either the running game, dimmed (a see-through window: "live"), or the captured picture
("snapshot"), which needs no see-through window and so works wherever the window can be shown.

The window is a small separate program (run as `python -m app.game.freeze <port>`) because window
toolkits need the main thread, which the web server already has. It uses pywebview, which on Windows
draws with the Edge WebView2 that comes with Windows 10 and 11, and it shows the app's own page at
/#freeze-<scene id> (with "-live" added for the see-through kind). It is started in the background and
kept hidden, so the first overlay comes up quickly; the server tells it what to do with one JSON line
per command on its standard input.

Exclusive-fullscreen games may minimize while it is up; borderless windowed works best.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import threading
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent.parent


class FreezeWindow:
    """The server's handle on the freeze-frame window program."""

    def __init__(self, port: int):
        self.port = port
        self.visible = False
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def problem(self) -> str:
        if sys.platform != "win32":
            return "freeze-frame works only when the server runs on Windows"
        if importlib.util.find_spec("webview") is None:
            return "the pywebview package is not installed"
        return ""

    def start(self) -> None:
        """Start the window program in the background (hidden), so the first freeze is quick."""
        with self._lock:
            if self.problem() or (self._proc and self._proc.poll() is None):
                return
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._proc = subprocess.Popen([sys.executable, "-m", "app.game.freeze", str(self.port)], cwd=BACKEND,
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                                          creationflags=flags)
            threading.Thread(target=self._listen, args=(self._proc,), daemon=True, name="freeze-events").start()

    def _listen(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout:
            try:
                event = json.loads(line).get("event")
            except (ValueError, AttributeError):
                continue
            if event == "shown":
                self.visible = True
            elif event == "hidden":
                self.visible = False
        self.visible = False

    def _send(self, command: dict) -> None:
        self.start()
        with self._lock:
            if not self._proc or self._proc.poll() is not None:
                return
            try:
                self._proc.stdin.write(json.dumps(command) + "\n")
                self._proc.stdin.flush()
            except OSError:
                self._proc = None

    def show(self, scene_id: int, screen_rank: int, live: bool = False) -> None:
        self.visible = True
        self.start()
        if sys.platform == "win32" and self._proc:
            # Windows only lets the program that got the key press bring a window to the front; that is the
            # server (it owns the hotkey), so it passes the right on to the window program.
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(self._proc.pid)
        self._send({"cmd": "show", "scene": scene_id, "screen": screen_rank, "live": bool(live)})

    def hide(self) -> None:
        self.visible = False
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
def _emit(event: str) -> None:
    print(json.dumps({"event": event}), flush=True)


def _foreground():
    """The window that had focus (the game), to give focus back afterwards. Windows only."""
    if sys.platform != "win32":
        return None
    import ctypes
    return ctypes.windll.user32.GetForegroundWindow()


def _refocus(hwnd) -> None:
    if hwnd and sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.SetForegroundWindow(hwnd)


def main(port: int) -> None:
    import webview

    state = {"window": None, "kind": None, "game": None}
    base = f"http://127.0.0.1:{port}/"

    def screen_for(rank: int):
        screens = sorted(webview.screens, key=lambda s: (s.x, s.y))
        return screens[rank] if 0 <= rank < len(screens) else screens[0]

    def commands() -> None:
        for line in sys.stdin:
            try:
                cmd = json.loads(line)
            except ValueError:
                continue
            action = cmd.get("cmd")
            if action == "show":
                state["game"] = _foreground()
                screen = screen_for(int(cmd.get("screen", 0)))
                live = bool(cmd.get("live"))
                url = f"{base}#freeze-{int(cmd['scene'])}{'-live' if live else ''}"
                kind = (screen.x, screen.y, screen.width, screen.height, live)
                win = state["window"]
                if win is None or state["kind"] != kind:
                    if win is not None:
                        win.destroy()
                    # Full screen on the game's monitor, above everything else. Full screen (rather than a window
                    # sized to the monitor) covers the monitor exactly whatever its display scaling is. A live
                    # overlay is see-through: the page draws only a dimming layer, the boxes and the cards.
                    win = webview.create_window("Sakubun Desk", url=url, screen=screen, fullscreen=True, frameless=True,
                                                easy_drag=False, on_top=True, shadow=False, background_color="#000000",
                                                focus=True, transparent=live)
                    state["window"], state["kind"] = win, kind
                else:
                    win.load_url(url)
                    win.show()
                _emit("shown")
            elif action == "hide":
                if state["window"] is not None:
                    state["window"].hide()
                _refocus(state["game"])
                _emit("hidden")
            elif action == "quit":
                break
        for win in list(webview.windows):
            win.destroy()

    # pywebview needs a window before it starts; this one stays hidden and only keeps the program alive.
    webview.create_window("Sakubun Desk (freeze-frame)", html="<html></html>", hidden=True)
    webview.start(commands)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 8000)
