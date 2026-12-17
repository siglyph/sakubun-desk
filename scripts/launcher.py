#!/usr/bin/env python3
"""Sakubun Desk launcher: sets up whatever is missing, then starts the app and opens the browser.

The double-click files at the top of the project ("Start Sakubun Desk", "Update Sakubun Desk")
make sure Python is installed and then run this. It only uses Python's standard library, because
it runs before anything else is installed.

    python scripts/launcher.py            start (setting up anything missing first)
    python scripts/launcher.py --update   get the newest version, then offer to start
    python scripts/launcher.py --setup    ask the setup questions again, then start

Messages stay in plain ASCII so they print correctly in any Windows console code page.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
VENV = BACKEND / ".venv"
ENV_FILE = ROOT / ".env"
STATE_FILE = ROOT / ".launcher.json"
WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"

REPO = "siglyph/sakubun-desk"
BRANCH = "main"
# Never overwritten or removed by an update: the user's settings, installed packages and data.
SIGNIN_FLAG_NAME = ".claude-signin-needed"      # left by the server when Claude Code's sign-in failed
KEEP = (".env", ".launcher.json", SIGNIN_FLAG_NAME, ".git", "backend/.venv", "backend/data/dict.sqlite", "backend/data/dict.tmp",
        "backend/data/game.json")

CLAUDE_INSTALL = (["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "irm https://claude.ai/install.ps1 | iex"]
                  if WINDOWS else ["bash", "-c", "curl -fsSL https://claude.ai/install.sh | bash"])

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass


class Stop(Exception):
    """Setup cannot continue; the message says why and what to do."""


# ---------- talking to the user ----------
def say(message: str = "") -> None:
    print(message, flush=True)


def step(title: str) -> None:
    say()
    say(f"== {title}")


def ask(question: str, default: bool = True) -> bool:
    hint = "[Y/n]" if default else "[y/N]"
    try:
        answer = input(f"{question} {hint} ").strip().lower()
    except EOFError:
        say()
        return default
    if not answer:
        return default
    return answer[0] in ("y", "\uff59")      # also a full-width y typed with a Japanese keyboard


def pause() -> None:
    if sys.stdin and sys.stdin.isatty():
        try:
            input("Press Enter to close this window.")
        except EOFError:
            pass


# ---------- settings ----------
def read_env() -> dict:
    values = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def setting(key: str, default: str = "") -> str:
    """A setting as the server will see it: the environment first, then .env."""
    return os.environ.get(key) or read_env().get(key) or default


def set_env(key: str, value: str) -> None:
    """Set KEY=value in .env, keeping every other line and comment as it is."""
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    for i, line in enumerate(lines):
        if line.strip().startswith(f"{key}="):
            lines[i] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def ensure_env() -> None:
    if not ENV_FILE.exists():
        example = ROOT / ".env.example"
        if example.exists():
            shutil.copyfile(example, ENV_FILE)
        else:
            ENV_FILE.write_text("", encoding="utf-8")


def load_state() -> dict:
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=1), encoding="utf-8")


# ---------- Python packages ----------
def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if WINDOWS else "bin/python")


def ensure_venv() -> None:
    py = venv_python()
    if py.exists() and subprocess.run([str(py), "-c", "import sys"], capture_output=True).returncode == 0:
        return
    if VENV.exists():
        say("The app's private Python folder is broken (Python was moved or reinstalled). Making a new one.")
        shutil.rmtree(VENV, ignore_errors=True)
    step("Setting up the app's own Python folder")
    result = subprocess.run([sys.executable, "-m", "venv", str(VENV)])
    if result.returncode != 0 or not venv_python().exists():
        hint = " On Debian or Ubuntu install it with: sudo apt install python3-venv" if sys.platform.startswith("linux") else ""
        raise Stop("Python couldn't create a virtual environment." + hint)


def game_enabled() -> bool:
    return setting("SAKUBUN_GAME").lower() in ("1", "true", "on", "yes")


def requirement_files(game: bool) -> list[Path]:
    files = [BACKEND / "requirements.txt"]
    if game:
        files.append(BACKEND / "requirements-game.txt")     # it includes requirements.txt
    return files


def fingerprint(files: list[Path]) -> str:
    h = hashlib.sha256(sys.version.encode())
    for f in files:
        h.update(f.read_bytes())
    return h.hexdigest()


def install_packages(game: bool) -> None:
    """Install the Python packages, again only when the requirement files have changed."""
    files = requirement_files(game)
    marker = VENV / "sakubun-installed.txt"
    want = fingerprint(files)
    if marker.exists() and marker.read_text(encoding="utf-8").strip() == want:
        return
    step("Installing the app's Python packages")
    if game:
        say("This includes Play mode's text reader (PyTorch), a download of several GB. It can take 10 minutes or more.")
    else:
        say("This takes a minute or two the first time.")
    result = subprocess.run([str(venv_python()), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(files[-1])])
    if result.returncode != 0:
        raise Stop("Installing the packages failed (see the messages above). Check the internet connection and try again.")
    marker.write_text(want, encoding="utf-8")


# ---------- GPU build of PyTorch (Play mode on a gaming PC) ----------
# PyTorch from PyPI has no NVIDIA support on Windows, so the text reader runs on the processor. The builds that
# use the graphics card live on PyTorch's own server, one folder per CUDA version. Newest first. The newest
# PyTorch is usually only in the newest folders, so an older driver gets an older (still fine) PyTorch.
TORCH_INDEX = "https://download.pytorch.org/whl/"
TORCH_CUDA = ("cu135", "cu134", "cu132", "cu130", "cu129", "cu128", "cu126", "cu124")


def nvidia_cuda() -> tuple[int, int] | None:
    """The newest CUDA version the NVIDIA driver supports, or None when there is no NVIDIA card."""
    tool = shutil.which("nvidia-smi")
    if not tool:
        return None
    try:
        out = subprocess.run([tool], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", out)
    return (int(m.group(1)), int(m.group(2))) if m else None


def torch_info() -> dict | None:
    """What the app's PyTorch is: its version, the CUDA it was built for, and whether it can use the card."""
    code = ("import json, torch; print(json.dumps({'version': torch.__version__, 'cuda': torch.version.cuda, "
            "'gpu': torch.cuda.is_available()}))")
    result = subprocess.run([str(venv_python()), "-c", code], capture_output=True, text=True)
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None


def cuda_builds(driver: tuple[int, int]) -> list[str]:
    """The CUDA folders the driver can run, newest first (cu128 needs a driver for CUDA 12.8 or newer)."""
    return [tag for tag in TORCH_CUDA if (int(tag[2:-1]), int(tag[-1])) <= driver]


def newest_torch(tag: str) -> str | None:
    """The newest PyTorch in one CUDA folder that suits this Python and system, like '2.14.1+cu126'."""
    result = subprocess.run([str(venv_python()), "-m", "pip", "index", "versions", "torch", "--disable-pip-version-check",
                             "--index-url", TORCH_INDEX + tag], capture_output=True, text=True)
    m = re.match(r"torch \(([^)]+)\)", result.stdout.strip()) if result.returncode == 0 else None
    return m.group(1) if m else None


def setup_gpu(state: dict, force: bool) -> None:
    """On a PC with an NVIDIA card, offer the PyTorch build that reads text on the card (Scene mode needs it)."""
    driver = nvidia_cuda()
    if driver is None:
        return
    info = torch_info()
    if info is None or info["gpu"]:
        return
    if info["cuda"]:
        # It is already a GPU build; the card or driver is the problem, and downloading it again won't help.
        if not state.get("gpu_warned"):
            say("Note: PyTorch can't use the NVIDIA card. Updating the NVIDIA driver usually fixes this.")
            state["gpu_warned"] = True
        return
    answers = state.setdefault("answers", {})
    if "gpu_torch" in answers and not force:
        return
    step("Use the NVIDIA graphics card (optional)")
    say("Play mode is reading text on the processor. The graphics card version of PyTorch reads several")
    say("times faster, which Scene mode needs. It is a download of about 3 GB.")
    yes = ask("Download the graphics card version now?", True)
    answers["gpu_torch"] = yes
    save_state(state)
    if not yes:
        return
    for tag in cuda_builds(driver):
        version = newest_torch(tag)
        if not version:
            continue
        say(f"Installing PyTorch {version} (for CUDA {tag[2:-1]}.{tag[-1]})...")
        # The exact build, so pip can't pick the processor-only one from PyPI instead; PyPI stays available
        # for anything else it needs.
        subprocess.run([str(venv_python()), "-m", "pip", "install", "--disable-pip-version-check", f"torch=={version}",
                        "--index-url", TORCH_INDEX + tag, "--extra-index-url", "https://pypi.org/simple"])
        now = torch_info()
        if now and now["gpu"]:
            say("PyTorch now uses the graphics card.")
            return
    say("Couldn't get a graphics card build of PyTorch working; Play mode keeps using the processor.")
    say("Updating the NVIDIA driver and running Update again may fix this.")


# ---------- Claude Code (the AI features) ----------
def find_claude() -> str | None:
    configured = setting("SAKUBUN_CLAUDE_PATH")
    if configured and Path(configured).is_file():
        return configured
    found = shutil.which("claude")
    if found:
        return found
    # Where Claude Code's installers put it, in case PATH hasn't been refreshed yet.
    candidates = [Path.home() / ".local" / "bin" / ("claude.exe" if WINDOWS else "claude")]
    if WINDOWS and os.environ.get("APPDATA"):
        candidates.append(Path(os.environ["APPDATA"]) / "npm" / "claude.cmd")
    return next((str(c) for c in candidates if c.is_file()), None)


def claude_signed_in(path: str) -> bool | None:
    """True or False from `claude auth status`; None when it can't be told."""
    try:
        run = subprocess.run([path, "auth", "status", "--json"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=60)
        return bool(json.loads(run.stdout).get("loggedIn"))
    except (OSError, ValueError, subprocess.TimeoutExpired, AttributeError):
        return None


def setup_claude(state: dict, setup_pass: bool) -> str | None:
    """Make sure Claude Code is installed and signed in. Returns the folder it is in, if found."""
    if setting("SAKUBUN_AI", "claude-cli").strip().lower() != "claude-cli":
        return None
    declined = set(state.get("declined", []))
    path = find_claude()
    if not path:
        if not setup_pass and "claude_install" in declined:
            say("Note: Claude Code isn't installed, so checks and explanations are off. Run 'Update Sakubun Desk' to set it up.")
            return None
        step("AI features (Claude Code)")
        say("Writing checks, translations and explanations come from Claude, through the Claude Code app")
        say("signed in with your own Claude account. It isn't installed yet. Everything else works without it.")
        if not ask("Install Claude Code now?", True):
            declined.add("claude_install")
            state["declined"] = sorted(declined)
            return None
        if subprocess.run(CLAUDE_INSTALL).returncode != 0:
            say("The Claude Code installer reported a problem. You can install it later from https://code.claude.com/docs/en/setup")
        path = find_claude()
        if not path:
            say("Claude Code still can't be found. Close this window and start Sakubun Desk again.")
            return None
        declined.discard("claude_install")
    signed_in = claude_signed_in(path)
    flag = ROOT / SIGNIN_FLAG_NAME
    expired = flag.exists()            # `auth status` can still say "signed in" after the sign-in has expired
    if expired:
        signed_in = False
        declined.discard("claude_login")
    if signed_in is False:
        if not setup_pass and "claude_login" in declined:
            say("Note: Claude Code isn't signed in, so checks and explanations are off. Run 'Update Sakubun Desk' to sign in.")
        else:
            step("Signing in to Claude")
            if expired:
                say("Claude Code's sign-in has expired, so the AI buttons stopped working.")
            say("A browser window will open. Sign in with your Claude account (the same one as claude.ai).")
            if ask("Sign in now?", True):
                done = subprocess.run([path, "auth", "login", "--claudeai"]).returncode == 0
                if done and claude_signed_in(path):
                    say("Signed in.")
                    declined.discard("claude_login")
                    flag.unlink(missing_ok=True)
                else:
                    say("Not signed in yet. The AI buttons will say so; everything else works.")
            else:
                declined.add("claude_login")
    state["declined"] = sorted(declined)
    return str(Path(path).parent)


# ---------- Play mode ----------
def ask_play_mode(state: dict, force: bool) -> None:
    answers = state.setdefault("answers", {})
    if game_enabled() or ("play_mode" in answers and not force):
        return
    step("Play mode (optional)")
    say("Play mode reads Japanese text from games while you play (a hotkey or button grabs the text")
    say("box, and the line appears in the app). It needs an extra download of several GB.")
    yes = ask("Set up Play mode now?", False)
    answers["play_mode"] = yes
    if yes:
        set_env("SAKUBUN_GAME", "1")


# ---------- desktop shortcut ----------
def desktop_dir() -> Path:
    if sys.platform.startswith("linux") and shutil.which("xdg-user-dir"):
        out = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True).stdout.strip()
        if out:
            return Path(out)
    return Path.home() / "Desktop"


def create_shortcut() -> str:
    """Put a 'Sakubun Desk' launcher on the desktop. Returns where it went."""
    if WINDOWS:
        env = dict(os.environ, SD_TARGET=str(ROOT / "Start Sakubun Desk.bat"), SD_DIR=str(ROOT),
                   SD_ICON=str(ROOT / "scripts" / "icon.ico"))
        script = ("$d=[Environment]::GetFolderPath('Desktop'); $p=Join-Path $d 'Sakubun Desk.lnk';"
                  "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($p); $s.TargetPath=$env:SD_TARGET;"
                  "$s.WorkingDirectory=$env:SD_DIR; $s.IconLocation=$env:SD_ICON; $s.Description='Start Sakubun Desk';"
                  "$s.Save(); Write-Output $p")
        run = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                             capture_output=True, text=True, env=env)
        if run.returncode != 0:
            raise OSError(run.stderr.strip() or "PowerShell couldn't create the shortcut")
        return run.stdout.strip()
    desktop = desktop_dir()
    desktop.mkdir(parents=True, exist_ok=True)
    if MAC:
        link = desktop / "Sakubun Desk.command"
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(ROOT / "Start Sakubun Desk.command")
        return str(link)
    entry = "\n".join([
        "[Desktop Entry]", "Type=Application", "Name=Sakubun Desk", "Comment=Japanese writing and reading practice",
        f'Exec=bash "{ROOT / "Start Sakubun Desk.command"}"', f"Path={ROOT}", f"Icon={ROOT / 'scripts' / 'icon.png'}",
        "Terminal=true", "Categories=Education;", ""])
    apps = Path.home() / ".local" / "share" / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    targets = [desktop / "sakubun-desk.desktop", apps / "sakubun-desk.desktop"]
    for target in targets:
        target.write_text(entry, encoding="utf-8")
        target.chmod(0o755)
        if shutil.which("gio"):              # GNOME asks before running untrusted launchers
            subprocess.run(["gio", "set", str(target), "metadata::trusted", "true"], capture_output=True)
    return str(targets[0])


def ask_shortcut(state: dict, force: bool) -> None:
    answers = state.setdefault("answers", {})
    if "shortcut" in answers and not force:
        return
    step("Desktop shortcut")
    yes = ask("Put a 'Sakubun Desk' shortcut on the desktop?", True)
    answers["shortcut"] = yes
    if yes:
        try:
            say(f"Shortcut created: {create_shortcut()}")
        except OSError as e:
            say(f"Couldn't create the shortcut ({e}). You can still start the app with 'Start Sakubun Desk'.")


# ---------- the web page ----------
def check_page() -> None:
    if (ROOT / "frontend" / "dist" / "index.html").exists():
        return
    npm = shutil.which("npm.cmd" if WINDOWS else "npm")
    if not npm:
        raise Stop("The app's web page (frontend/dist) is missing from this copy. Download the project again, "
                   "or install Node.js and run 'Start Sakubun Desk' again to build it.")
    step("Building the web page")
    for cmd in ([npm, "install"], [npm, "run", "build"]):
        if subprocess.run(cmd, cwd=ROOT / "frontend").returncode != 0:
            raise Stop("Building the web page failed (see the messages above).")


# ---------- running the server ----------
def address() -> tuple[str, int]:
    host = setting("SAKUBUN_HOST", "127.0.0.1")
    try:
        port = int(setting("SAKUBUN_PORT", "8000"))
    except ValueError:
        port = 8000
    return ("127.0.0.1" if host in ("0.0.0.0", "::", "localhost") else host), port


# Requests to the app on this computer must not go through a proxy configured in the system
# settings (some VPN and security apps set one); a proxy would hide a running app.
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))
PORT_TRIES = 20          # if the chosen port is busy, the next ones are tried


def code_version(root: Path = ROOT) -> str:
    """Fingerprint of the app's code on disk. Same as backend/app/version.py, which the running server reports."""
    app = root / "backend" / "app"
    files = sorted(p for p in app.rglob("*.py") if "__pycache__" not in p.parts)
    page = root / "frontend" / "dist" / "index.html"
    if page.exists():
        files.append(page)
    h = hashlib.sha256()
    for p in files:
        h.update(p.relative_to(root).as_posix().encode() + b"\0")
        h.update(p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()[:12]


def app_status(host: str, port: int) -> dict | None:
    """The status a running Sakubun Desk reports, or None if there's no Sakubun Desk on that port."""
    try:
        with _LOCAL.open(f"http://{host}:{port}/api/status", timeout=3) as r:
            status = json.loads(r.read().decode("utf-8"))
            return status if isinstance(status, dict) and "dictionary" in status else None
    except (OSError, ValueError):
        return None


def app_running(host: str, port: int) -> bool:
    return app_status(host, port) is not None


def stop_old_server(host: str, port: int) -> bool:
    """Ask an outdated Sakubun Desk to stop, and wait for the port to come free."""
    try:
        request = urllib.request.Request(f"http://{host}:{port}/api/shutdown", data=b"", method="POST")
        with _LOCAL.open(request, timeout=5):
            pass
    except (OSError, ValueError):
        return False                     # versions before this one can't be asked to stop
    deadline = time.time() + 20
    while time.time() < deadline:
        if not port_taken(host, port):
            return True
        time.sleep(0.5)
    return False


def port_taken(host: str, port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex((host, port)) == 0


def port_owner(port: int) -> str:
    """The name of the program listening on a port, when the system will say; else an empty string."""
    try:
        if WINDOWS:
            script = (f"$c = Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1;"
                      " if ($c) { (Get-Process -Id $c.OwningProcess).ProcessName }")
            cmd = ["powershell", "-NoProfile", "-Command", script]
        elif shutil.which("lsof"):
            cmd = ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fc"]
        else:
            return ""
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    names = [line[1:] if line.startswith("c") else line for line in out.splitlines() if line.strip() and not line.startswith("p")]
    return names[0].strip() if names else ""


def pick_port(host: str, wanted: int) -> tuple[int, bool]:
    """(port, already running): a Sakubun Desk that is already running, else the first free port from `wanted` on."""
    free = None
    for port in range(wanted, wanted + PORT_TRIES):
        if not port_taken(host, port):
            free = port if free is None else free
            continue
        if app_running(host, port):
            return port, True
    if free is None:
        raise Stop(f"Ports {wanted} to {wanted + PORT_TRIES - 1} are all in use. Set a different SAKUBUN_PORT in the .env file.")
    return free, False


def start_server(claude_dir: str | None) -> int:
    host, wanted = address()
    port, running = pick_port(host, wanted)
    url = f"http://{'localhost' if host == '127.0.0.1' else host}:{port}/"
    if running:
        status = app_status(host, port) or {}
        if status.get("version") == code_version():
            say(f"Sakubun Desk is already running. Opening {url}")
            webbrowser.open(url)
            return 0
        # It was started before an update replaced the files: the page would be new and the server old.
        say("An older version of Sakubun Desk is still running. Restarting it with the new version...")
        if not stop_old_server(host, port):
            raise Stop("An older version of Sakubun Desk is still running in another window. Close that window, "
                       "then start Sakubun Desk again.")
    if port != wanted:
        owner = port_owner(wanted)
        say()
        say(f"Port {wanted} is being used by {('another program (' + owner + ')') if owner else 'another program'}, "
            f"so Sakubun Desk will use port {port} this time.")
        say("If you open the app from another device, use the address shown below. To keep one fixed port,")
        say("set SAKUBUN_PORT in the .env file to a free one.")
    step("Starting Sakubun Desk")
    say("The first start takes a little longer while the dictionary is prepared.")
    env = dict(os.environ, PYTHONUTF8="1", SAKUBUN_PORT=str(port))
    if claude_dir:
        env["PATH"] = claude_dir + os.pathsep + env.get("PATH", "")
    server = subprocess.Popen([str(venv_python()), "-m", "app"], cwd=BACKEND, env=env)
    try:
        deadline = time.time() + 300
        while not app_running(host, port):
            if server.poll() is not None:
                raise Stop("The server stopped while starting (see the messages above).")
            if time.time() > deadline:
                raise Stop("The server took too long to start (see the messages above).")
            time.sleep(1)
        say()
        say(f"Sakubun Desk is running at {url}")
        say("Keep this window open while you use it. Close it (or press Ctrl+C) to stop Sakubun Desk.")
        webbrowser.open(url)
        return server.wait()
    except KeyboardInterrupt:
        say("Stopping Sakubun Desk...")
        return 0
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(10)
            except subprocess.TimeoutExpired:
                server.kill()


# ---------- updating ----------
def _kept(rel: str) -> bool:
    return any(rel == k or rel.startswith(k + "/") for k in KEEP)


def zip_url(branch: str) -> str:
    return f"https://github.com/{REPO}/archive/refs/heads/{branch}.zip"


def update_branch() -> str:
    """Which version to download: SAKUBUN_UPDATE_BRANCH if set, else the branch this copy was downloaded
    from (GitHub names the unzipped folder "sakubun-desk-<branch>"), else main."""
    configured = setting("SAKUBUN_UPDATE_BRANCH")
    if configured:
        return configured
    name = ROOT.name
    prefix = REPO.split("/")[1] + "-"
    if name.startswith(prefix) and len(name) > len(prefix) and " " not in name:
        return name[len(prefix):]
    return BRANCH


def update_from_zip(url: str, root: Path = ROOT) -> int:
    """Download the project as a ZIP and bring this copy in line with it. Returns how many files changed."""
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "update.zip"
        say(f"Downloading {url}")
        with urllib.request.urlopen(url, timeout=60) as response, open(archive, "wb") as out:
            shutil.copyfileobj(response, out)
        with zipfile.ZipFile(archive) as z:
            z.extractall(Path(tmp) / "new")
            modes = {info.filename: info.external_attr >> 16 for info in z.infolist()}
        tops = [p for p in (Path(tmp) / "new").iterdir()]
        new_root = tops[0] if len(tops) == 1 and tops[0].is_dir() else Path(tmp) / "new"
        incoming = {p.relative_to(new_root).as_posix(): p for p in new_root.rglob("*") if p.is_file()}
        incoming = {rel: p for rel, p in incoming.items() if not _kept(rel)}
        if "scripts/launcher.py" not in incoming or "backend/app/main.py" not in incoming:
            raise OSError("the download doesn't contain this version of Sakubun Desk, so nothing was changed")
        changed = 0
        for rel, src in incoming.items():
            dest = root / rel
            data = src.read_bytes()
            if dest.is_file() and dest.read_bytes() == data:
                continue                       # unchanged files are left alone (a running .bat must not move)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            mode = modes.get(f"{new_root.name}/{rel}", 0)
            if not WINDOWS and mode & 0o111:
                dest.chmod(dest.stat().st_mode | 0o111)
            changed += 1
        # Files the new version no longer has, in the folders that hold only the app's own code.
        for folder in ("backend/app", "backend/tests", "frontend/dist", "frontend/src", "scripts"):
            for old in list((root / folder).rglob("*")) if (root / folder).exists() else []:
                rel = old.relative_to(root).as_posix()
                if old.is_file() and rel not in incoming and "__pycache__" not in rel and not _kept(rel):
                    old.unlink()
                    changed += 1
        return changed


def update() -> None:
    step("Updating Sakubun Desk")
    if (ROOT / ".git").exists() and shutil.which("git"):
        say("This copy came from Git, so updating with Git.")
        if subprocess.run(["git", "-C", str(ROOT), "pull", "--ff-only"]).returncode != 0:
            raise Stop("Git couldn't update this copy (see the messages above). Files may have been changed by hand.")
        return
    branch = update_branch()
    try:
        try:
            changed = update_from_zip(zip_url(branch))
        except urllib.error.HTTPError as e:
            if e.code != 404 or branch == BRANCH:
                raise
            say(f"The '{branch}' version no longer exists on GitHub; getting the main version instead.")
            changed = update_from_zip(zip_url(BRANCH))
    except OSError as e:
        raise Stop(f"Couldn't update ({e}). Check the internet connection and try again.")
    say(f"Updated {changed} file(s)." if changed else "Already up to date.")


# ---------- main ----------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Set up and start Sakubun Desk.")
    parser.add_argument("--update", action="store_true", help="get the newest version, then offer to start")
    parser.add_argument("--setup", action="store_true", help="ask the setup questions again")
    parser.add_argument("--after-update", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--no-start", action="store_true", help="set up, but don't start the app")
    args = parser.parse_args(argv)
    if not args.after_update:
        say("Sakubun Desk")
    try:
        if args.update:
            update()
            # The update may have changed this launcher, so the rest runs with the new copy.
            return subprocess.call([sys.executable, str(Path(__file__).resolve()), "--after-update"])
        state = load_state()
        setup_pass = args.setup or args.after_update or not state.get("setup_done")
        ensure_env()
        ensure_venv()
        ask_play_mode(state, force=args.setup)
        install_packages(game_enabled())
        if game_enabled():
            setup_gpu(state, force=args.setup)
        claude_dir = setup_claude(state, setup_pass)
        ask_shortcut(state, force=args.setup)
        state["setup_done"] = True
        save_state(state)
        check_page()
        if args.no_start or (args.after_update and not ask("Start Sakubun Desk now?", True)):
            say("Setup finished.")
            return 0
        return start_server(claude_dir)
    except Stop as e:
        say()
        say(f"Problem: {e}")
        pause()
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
