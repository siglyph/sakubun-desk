"""The overlay: a captured scene shown over the game, full screen, with its text boxes outlined.

Like Steam's overlay, it comes up on a hotkey and takes the mouse and keyboard until it is closed. Behind
the boxes is either the running game, dimmed ("live"), or the picture captured when the hotkey was pressed
("snapshot"). See-through windows came out black on a real PC, so the live game is shown another way: the
window leaves itself out of screenshots (Windows' "exclude from capture", Windows 10 2004 and later), and
the page keeps fetching fresh screenshots of the monitor, which show the game underneath. If Windows
refuses that, the page falls back to the snapshot.

The window is a small separate program (run as `python -m app.game.freeze <port>`) because window
toolkits need the main thread, which the web server already has. It uses pywebview, which on Windows
draws with the Edge WebView2 that comes with Windows 10 and 11, and it shows the app's own page at
/#freeze-<scene id> (with "-live" added for the live kind). It is started in the background and
kept hidden, so the first overlay comes up quickly; the server tells it what to do with one JSON line
per command on its standard input.

Exclusive-fullscreen games may minimize while it is up; borderless windowed works best.
"""
from __future__ import annotations

import base64
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent.parent
HELPERS = ("app.game.freeze", "app.game.overlay_window")    # window programs this app has started, now and before


def leftover_windows(platform: str = sys.platform, run=subprocess.run) -> list[int]:
    """Process ids of overlay window programs still running from an earlier server (Windows only).

    One that outlived its server stays on top of everything, black, showing a scene nobody has any more.
    """
    if platform != "win32":
        return []
    script = ("Get-CimInstance Win32_Process -Filter \"Name LIKE 'python%'\" | "
              "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }")
    try:
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")    # no quoting troubles
        out = run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded], capture_output=True,
                  text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for line in out.splitlines():
        pid, _, command = line.partition("\t")
        if pid.strip().isdigit() and int(pid) != os.getpid() and any(f"-m {h}" in command for h in HELPERS):
            found.append(int(pid))
    return found


class FreezeWindow:
    """The server's handle on the freeze-frame window program."""

    def __init__(self, port: int):
        self.port = port
        self.visible = False
        self.excluded = False                     # the window is left out of screenshots, so the live game can be shown
        self.exclude_error = 0                    # the Windows error code when it couldn't be
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._cleaned = False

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
            if not self._cleaned:                 # once per server: close windows an earlier server left behind
                self._cleaned = True
                for pid in leftover_windows():
                    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            from .. import config
            self._proc = subprocess.Popen([sys.executable, "-m", "app.game.freeze", str(self.port), config.BOOT], cwd=BACKEND,
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                                          creationflags=flags)
            threading.Thread(target=self._listen, args=(self._proc,), daemon=True, name="freeze-events").start()

    def _listen(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout:
            try:
                message = json.loads(line)
                event = message.get("event")
            except (ValueError, AttributeError):
                continue
            if event == "shown":
                self.visible = True
            elif event == "hidden":
                self.visible = False
            elif event == "excluded":
                self.excluded = bool(message.get("ok"))
                self.exclude_error = int(message.get("error") or 0)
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
def _emit(event: str, **details) -> None:
    print(json.dumps({"event": event, **details}), flush=True)


def _foreground():
    """The window that had focus (the game), to give focus back afterwards. Windows only."""
    if sys.platform != "win32":
        return None
    import ctypes
    return ctypes.windll.user32.GetForegroundWindow()


def _exclude_from_capture(win) -> tuple[bool, int]:
    """Leave the window out of screenshots (it stays on the monitor), so screenshots show the game beneath it.
    Returns whether Windows agreed and, if not, its error code (-1: the window couldn't be reached)."""
    if sys.platform != "win32":
        return False, -1
    import ctypes
    try:
        hwnd = int(win.native.Handle.ToInt64())
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        ok = bool(user32.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), 0x11))   # WDA_EXCLUDEFROMCAPTURE
        return ok, 0 if ok else ctypes.get_last_error()
    except Exception:
        return False, -1


def _refocus(hwnd) -> None:
    if hwnd and sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.SetForegroundWindow(hwnd)


def server_alive(base: str, boot: str, opener=None) -> bool:
    """Whether the server that started this program still runs (a restarted server has a new boot id)."""
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))   # local: never via a proxy
    try:
        with opener.open(base + "api/status", timeout=3) as r:
            return not boot or json.loads(r.read().decode("utf-8")).get("boot") == boot
    except (OSError, ValueError):
        return False


def watch_server(base: str, boot: str, quit_program, every: float = 2.0, misses: int = 3, alive=server_alive) -> None:
    """Quit the program once its server has been gone (or replaced) for a few checks in a row."""
    gone = 0
    while True:
        time.sleep(every)
        gone = 0 if alive(base, boot) else gone + 1
        if gone >= misses:
            quit_program()
            return


def main(port: int, exclude=_exclude_from_capture, boot: str = "", watch=True) -> None:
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
                kind = (screen.x, screen.y, screen.width, screen.height)
                win = state["window"]
                if win is None or state["kind"] != kind:
                    if win is not None:
                        win.destroy()
                    # Full screen on the game's monitor, above everything else. Full screen (rather than a window
                    # sized to the monitor) covers the monitor exactly whatever its display scaling is.
                    win = webview.create_window("Sakubun Desk", url=url, screen=screen, fullscreen=True, frameless=True,
                                                easy_drag=False, on_top=True, shadow=False, background_color="#000000",
                                                focus=True)
                    def excluded(w=win):
                        ok, error = exclude(w)
                        _emit("excluded", ok=ok, error=error)
                    win.events.shown += excluded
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
        if watch:
            threading.Timer(3, lambda: os._exit(0)).start()   # in case a window won't close: the program must end

    if watch:
        # Never outlive the server: a window left behind would sit on top of the game, black.
        threading.Thread(target=watch_server, args=(base, boot, lambda: os._exit(0)), daemon=True,
                         name="freeze-watchdog").start()

    # pywebview needs a window before it starts; this one stays hidden and only keeps the program alive.
    webview.create_window("Sakubun Desk (freeze-frame)", html="<html></html>", hidden=True)
    webview.start(commands)


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 8000, boot=sys.argv[2] if len(sys.argv) > 2 else "")
