"""The double-click launcher (scripts/launcher.py), with installs, downloads and the browser replaced."""
import importlib.util
import json
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("launcher", Path(__file__).resolve().parents[2] / "scripts" / "launcher.py")
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A throwaway project folder and home folder."""
    root = tmp_path / "app"
    (root / "backend").mkdir(parents=True)
    monkeypatch.setattr(launcher, "ROOT", root)
    monkeypatch.setattr(launcher, "BACKEND", root / "backend")
    monkeypatch.setattr(launcher, "VENV", root / "backend" / ".venv")
    monkeypatch.setattr(launcher, "ENV_FILE", root / ".env")
    monkeypatch.setattr(launcher, "STATE_FILE", root / ".launcher.json")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for key in ("SAKUBUN_GAME", "SAKUBUN_AI", "SAKUBUN_CLAUDE_PATH", "SAKUBUN_HOST", "SAKUBUN_PORT"):
        monkeypatch.delenv(key, raising=False)
    return root


def answers(monkeypatch, *replies):
    """Feed typed answers to ask(); fail the test if it asks more often than expected."""
    queue = list(replies)

    def fake_input(prompt):
        if not queue:
            raise AssertionError(f"unexpected question: {prompt}")
        return queue.pop(0)
    monkeypatch.setattr("builtins.input", fake_input)
    return queue


def test_ask_defaults_and_answers(monkeypatch):
    answers(monkeypatch, "", "", "n", "Yes", "\uff59")
    assert launcher.ask("q", True) is True and launcher.ask("q", False) is False
    assert launcher.ask("q", True) is False and launcher.ask("q", False) is True and launcher.ask("q", False) is True
    monkeypatch.setattr("builtins.input", lambda p: (_ for _ in ()).throw(EOFError))
    assert launcher.ask("q", True) is True                       # no keyboard: take the default


def test_env_file_is_edited_in_place(home):
    (home / ".env.example").write_text("# comment\nSAKUBUN_GAME=\nSAKUBUN_PORT=8000\n", encoding="utf-8")
    launcher.ensure_env()
    launcher.set_env("SAKUBUN_GAME", "1")
    launcher.set_env("NEW_KEY", "x")
    assert (home / ".env").read_text(encoding="utf-8") == "# comment\nSAKUBUN_GAME=1\nSAKUBUN_PORT=8000\nNEW_KEY=x\n"
    assert launcher.game_enabled() and launcher.address() == ("127.0.0.1", 8000)


def test_packages_install_only_when_requirements_change(home, monkeypatch):
    (home / "backend" / "requirements.txt").write_text("fastapi\n")
    (home / "backend" / "requirements-game.txt").write_text("-r requirements.txt\nmss\n")
    (launcher.VENV).mkdir(parents=True)
    calls = []
    monkeypatch.setattr(launcher.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or launcher.subprocess.CompletedProcess(cmd, 0))
    launcher.install_packages(game=False)
    launcher.install_packages(game=False)                       # nothing changed: no second install
    assert len(calls) == 1 and calls[0][-1].endswith("requirements.txt")
    launcher.install_packages(game=True)                         # Play mode switched on: its file is installed
    assert len(calls) == 2 and calls[1][-1].endswith("requirements-game.txt")


def test_claude_install_declined_is_not_asked_again(home, monkeypatch):
    monkeypatch.setattr(launcher, "find_claude", lambda: None)
    state = {}
    answers(monkeypatch, "n")
    assert launcher.setup_claude(state, setup_pass=True) is None and state["declined"] == ["claude_install"]
    answers(monkeypatch)                                         # a normal start: only a note, no question
    assert launcher.setup_claude(state, setup_pass=False) is None
    answers(monkeypatch, "n")                                    # Update asks again
    launcher.setup_claude(state, setup_pass=True)


def test_claude_installed_and_signed_in(home, monkeypatch, tmp_path):
    found = iter([None, str(tmp_path / "bin" / "claude")])
    monkeypatch.setattr(launcher, "find_claude", lambda: next(found))
    ran = []
    monkeypatch.setattr(launcher.subprocess, "run", lambda cmd, **kw: ran.append(cmd) or launcher.subprocess.CompletedProcess(cmd, 0))
    logged = iter([False, True])
    monkeypatch.setattr(launcher, "claude_signed_in", lambda path: next(logged))
    answers(monkeypatch, "", "")                                 # install: yes, sign in: yes
    state = {}
    assert launcher.setup_claude(state, setup_pass=True) == str(tmp_path / "bin")
    assert ran[0] == launcher.CLAUDE_INSTALL and ran[1][-3:] == ["auth", "login", "--claudeai"]
    assert state["declined"] == []


def test_expired_sign_in_is_offered_on_the_next_start(home, monkeypatch, tmp_path):
    (home / ".claude-signin-needed").touch()                     # left by the server after a failed request
    monkeypatch.setattr(launcher, "find_claude", lambda: str(tmp_path / "claude"))
    monkeypatch.setattr(launcher, "claude_signed_in", lambda path: True)   # `auth status` still says signed in
    ran = []
    monkeypatch.setattr(launcher.subprocess, "run", lambda cmd, **kw: ran.append(cmd) or launcher.subprocess.CompletedProcess(cmd, 0))
    answers(monkeypatch, "")
    state = {"declined": ["claude_login"]}                       # even after saying no earlier
    launcher.setup_claude(state, setup_pass=False)
    assert ran == [[str(tmp_path / "claude"), "auth", "login", "--claudeai"]]
    assert not (home / ".claude-signin-needed").exists() and state["declined"] == []


def test_other_ai_provider_skips_claude(home, monkeypatch):
    monkeypatch.setenv("SAKUBUN_AI", "anthropic-api")
    monkeypatch.setattr(launcher, "find_claude", lambda: pytest.fail("should not look for Claude Code"))
    assert launcher.setup_claude({}, setup_pass=True) is None


def test_questions_are_asked_once(home, monkeypatch):
    monkeypatch.setattr(launcher, "create_shortcut", lambda: "Desktop/Sakubun Desk")
    state = {}
    answers(monkeypatch, "", "")                                 # Play mode: default no; shortcut: default yes
    launcher.ask_play_mode(state, force=False)
    launcher.ask_shortcut(state, force=False)
    assert state["answers"] == {"play_mode": False, "shortcut": True} and not launcher.game_enabled()
    answers(monkeypatch)
    launcher.ask_play_mode(state, force=False)
    launcher.ask_shortcut(state, force=False)
    answers(monkeypatch, "y")                                    # --setup asks again
    launcher.ask_play_mode(state, force=True)
    assert launcher.game_enabled()


def test_linux_desktop_shortcut(home, monkeypatch, tmp_path):
    monkeypatch.setattr(launcher, "WINDOWS", False)
    monkeypatch.setattr(launcher, "MAC", False)
    monkeypatch.setattr(launcher, "desktop_dir", lambda: tmp_path / "home" / "Desktop")
    path = Path(launcher.create_shortcut())
    text = path.read_text(encoding="utf-8")
    assert path.name == "sakubun-desk.desktop" and "Terminal=true" in text and f'Exec=bash "{home / "Start Sakubun Desk.command"}"' in text
    assert (tmp_path / "home" / ".local" / "share" / "applications" / "sakubun-desk.desktop").exists()


def test_update_from_zip_keeps_the_users_files(home, tmp_path):
    (home / ".env").write_text("SAKUBUN_GAME=1\n")
    (home / "backend" / "data").mkdir()
    (home / "backend" / "data" / "dict.sqlite").write_bytes(b"built dictionary")
    (home / "backend" / "app").mkdir()
    (home / "backend" / "app" / "removed.py").write_text("old")
    (home / "backend" / "app" / "same.py").write_text("same")
    archive = tmp_path / "main.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("sakubun-desk-main/backend/app/same.py", "same")
        z.writestr("sakubun-desk-main/backend/app/new.py", "new")
        z.writestr("sakubun-desk-main/.env", "SHOULD_NOT_REPLACE=1\n")
        z.writestr("sakubun-desk-main/backend/data/dict.sqlite", "should not replace")
        z.writestr("sakubun-desk-main/frontend/dist/index.html", "<html>")
        z.writestr("sakubun-desk-main/backend/app/main.py", "app")
        z.writestr("sakubun-desk-main/scripts/launcher.py", "launcher")
    changed = launcher.update_from_zip(archive.as_uri(), root=home)
    assert changed == 5                                          # 4 files added, removed.py deleted
    assert (home / "backend" / "app" / "new.py").read_text() == "new" and not (home / "backend" / "app" / "removed.py").exists()
    assert (home / ".env").read_text() == "SAKUBUN_GAME=1\n" and (home / "backend" / "data" / "dict.sqlite").read_bytes() == b"built dictionary"
    assert launcher.update_from_zip(archive.as_uri(), root=home) == 0     # second run: already up to date


def test_download_without_the_app_changes_nothing(home, tmp_path):
    (home / "scripts").mkdir()
    (home / "scripts" / "launcher.py").write_text("current")
    archive = tmp_path / "other.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("sakubun-desk-main/README.md", "an older version without the launcher")
    with pytest.raises(OSError, match="nothing was changed"):
        launcher.update_from_zip(archive.as_uri(), root=home)
    assert (home / "scripts" / "launcher.py").read_text() == "current" and not (home / "README.md").exists()


def test_update_follows_the_downloaded_branch(home, monkeypatch, tmp_path):
    monkeypatch.setattr(launcher, "ROOT", tmp_path / "sakubun-desk-cli-ai")
    assert launcher.update_branch() == "cli-ai"
    monkeypatch.setattr(launcher, "ROOT", tmp_path / "sakubun-desk")          # a Git clone or renamed folder
    assert launcher.update_branch() == "main"
    monkeypatch.setenv("SAKUBUN_UPDATE_BRANCH", "game-mode")
    assert launcher.update_branch() == "game-mode"


def test_running_app_is_detected_and_reused(home, monkeypatch):
    class Status(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"dictionary": {"entries": 1}, "version": launcher.code_version()}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    server = HTTPServer(("127.0.0.1", 0), Status)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    monkeypatch.setenv("SAKUBUN_PORT", str(port))
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")                  # a system proxy must not hide the app
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    opened = []
    monkeypatch.setattr(launcher.webbrowser, "open", opened.append)
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda *a, **k: pytest.fail("should not start a second server"))
    try:
        assert launcher.app_running("127.0.0.1", port)
        assert launcher.start_server(None) == 0 and opened == [f"http://localhost:{port}/"]
    finally:
        server.shutdown()


def test_launcher_and_server_fingerprints_agree():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app import version
    assert launcher.code_version() == version.compute() == version.VERSION


def fake_status_server(version, can_stop):
    """A stand-in for a running Sakubun Desk of the given version."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"dictionary": {"entries": 1}, "version": version}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if not can_stop:                                   # older versions had no way to stop
                self.send_response(405)
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok": true}')
            threading.Thread(target=lambda: (server.shutdown(), server.server_close()), daemon=True).start()

        def log_message(self, *a):
            pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_outdated_running_server_is_restarted(home, monkeypatch):
    server = fake_status_server("old-build", can_stop=True)
    port = server.server_address[1]
    monkeypatch.setenv("SAKUBUN_PORT", str(port))
    started = {}

    class FakeServer:
        def poll(self):
            return None

        def wait(self, timeout=None):
            return 0

        def terminate(self):
            pass

    def fake_popen(cmd, cwd, env):
        started["port"] = int(env["SAKUBUN_PORT"])
        return FakeServer()
    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(launcher.webbrowser, "open", lambda url: None)
    real_status = launcher.app_status
    monkeypatch.setattr(launcher, "app_status", lambda h, p: real_status(h, p) if "port" not in started
                        else {"dictionary": {}, "version": launcher.code_version()})
    assert launcher.start_server(None) == 0
    assert started["port"] == port                                 # the new version took over the same port


def test_outdated_server_that_cannot_stop_is_explained(home, monkeypatch):
    server = fake_status_server("old-build", can_stop=False)
    monkeypatch.setenv("SAKUBUN_PORT", str(server.server_address[1]))
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda *a, **k: pytest.fail("must not start a second server"))
    try:
        with pytest.raises(launcher.Stop, match="Close that window"):
            launcher.start_server(None)
    finally:
        server.shutdown()


def test_busy_port_moves_to_the_next_free_one(home, monkeypatch):
    import socket
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        wanted = busy.getsockname()[1]
        monkeypatch.setenv("SAKUBUN_PORT", str(wanted))
        port, running = launcher.pick_port("127.0.0.1", wanted)
        assert port != wanted and not running and not launcher.port_taken("127.0.0.1", port)

        started = {}

        class FakeServer:
            def poll(self):
                return None

            def wait(self, timeout=None):
                return 0

            def terminate(self):
                pass

        def fake_popen(cmd, cwd, env):
            started["port"] = int(env["SAKUBUN_PORT"])
            return FakeServer()
        monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
        monkeypatch.setattr(launcher, "app_running", lambda host, p: p == started.get("port"))
        monkeypatch.setattr(launcher, "port_owner", lambda p: "SomeOtherApp")
        opened = []
        monkeypatch.setattr(launcher.webbrowser, "open", opened.append)
        assert launcher.start_server(None) == 0
        assert started["port"] == port and opened == [f"http://localhost:{port}/"]


def test_every_port_busy_is_explained(home, monkeypatch):
    monkeypatch.setattr(launcher, "port_taken", lambda host, port: True)
    monkeypatch.setattr(launcher, "app_running", lambda host, port: False)
    with pytest.raises(launcher.Stop, match="all in use"):
        launcher.pick_port("127.0.0.1", 8000)


def fake_gpu(monkeypatch, smi: str | None, builds: dict):
    """A PC with (or without) an NVIDIA card. builds maps a CUDA folder to the torch info pip leaves behind."""
    monkeypatch.setattr(launcher.shutil, "which", lambda name: "nvidia-smi" if name == "nvidia-smi" and smi else None)
    state = {"torch": {"version": "2.16.0", "cuda": None, "gpu": False}}
    installs = []

    def run(cmd, **kw):
        class R:
            returncode, stdout = 0, ""
        if cmd[0] == "nvidia-smi":
            R.stdout = smi
        elif "pip" in cmd:
            tag = cmd[cmd.index("--index-url") + 1].rstrip("/").rsplit("/", 1)[-1]
            if "index" in cmd:                      # pip index versions torch: what the folder has
                R.returncode, R.stdout = (0, f"torch (2.14.1+{tag})\nAvailable versions: ...") if tag != "cu129" else (1, "")
            else:
                installs.append((tag, next(a for a in cmd if a.startswith("torch=="))))
                state["torch"] = builds.get(tag, state["torch"])
        else:
            R.stdout = json.dumps(state["torch"])
        return R
    monkeypatch.setattr(launcher.subprocess, "run", run)
    return installs


SMI = "| NVIDIA-SMI 581.42   Driver Version: 581.42   CUDA Version: 13.0 |"


def test_gpu_build_is_offered_and_tries_builds_the_driver_can_run(home, monkeypatch):
    installs = fake_gpu(monkeypatch, SMI, {"cu128": {"version": "2.16.0+cu128", "cuda": "12.8", "gpu": True}})
    answers(monkeypatch, "")
    state = {}
    launcher.setup_gpu(state, force=False)
    # Folders newer than the driver's CUDA 13.0 are skipped; cu130's build doesn't work here, cu129 has none for
    # this Python, and cu128's works.
    assert installs == [("cu130", "torch==2.14.1+cu130"), ("cu128", "torch==2.14.1+cu128")]
    assert state["answers"]["gpu_torch"] is True
    launcher.setup_gpu(state, force=False)          # now on the card: nothing more to do
    assert len(installs) == 2


def test_gpu_build_declined_or_not_needed(home, monkeypatch):
    installs = fake_gpu(monkeypatch, SMI, {})
    answers(monkeypatch, "n")
    state = {}
    launcher.setup_gpu(state, force=False)
    launcher.setup_gpu(state, force=False)          # declined: not asked again
    assert installs == [] and state["answers"]["gpu_torch"] is False
    fake_gpu(monkeypatch, None, {})                 # no NVIDIA card: no question at all
    launcher.setup_gpu({}, force=True)
    assert launcher.cuda_builds((12, 6)) == ["cu126", "cu124"]


def test_gpu_build_already_installed_but_unusable_is_explained(home, monkeypatch, capsys):
    installs = fake_gpu(monkeypatch, SMI, {})
    monkeypatch.setattr(launcher, "torch_info", lambda: {"version": "2.16.0+cu130", "cuda": "13.0", "gpu": False})
    state = {}
    launcher.setup_gpu(state, force=True)
    assert installs == [] and "driver" in capsys.readouterr().out
