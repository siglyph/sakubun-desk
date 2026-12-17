"""Which build of the app this is.

The launcher works out the same fingerprint from the files on disk. When a server that is already
running reports a different one (an update replaced the files while it ran), the launcher restarts
it instead of reopening the browser on the old version. scripts/launcher.py has a copy of compute()
because it runs before anything can be imported; tests check that the two agree.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent


def compute(root: Path = ROOT) -> str:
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


VERSION = compute()
