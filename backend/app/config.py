"""Settings, read from the environment or a .env file at the repository root."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT / ".env")

HOST = os.getenv("SAKUBUN_HOST", "127.0.0.1")
PORT = int(os.getenv("SAKUBUN_PORT", "8000"))
# A new value each time the server starts, so its helper windows can tell when the server they belong to is gone.
BOOT = uuid.uuid4().hex[:12]
# Which AI answers the AI features: "claude-cli" (Claude Code, your Claude plan) or "anthropic-api".
AI_PROVIDER = os.getenv("SAKUBUN_AI", "claude-cli").strip().lower() or "claude-cli"
# Full path to the claude program, only needed when it is not on PATH.
CLAUDE_PATH = os.getenv("SAKUBUN_CLAUDE_PATH", "").strip()
# Model name or alias (sonnet, opus, haiku). Empty: Claude Code's own default model.
MODEL = os.getenv("SAKUBUN_MODEL", "").strip()
EFFORT = os.getenv("SAKUBUN_EFFORT", "medium").strip()
# Tried in order when the main model reports that the Claude plan's usage for it has run out.
FALLBACK_MODELS = [m.strip() for m in os.getenv("SAKUBUN_FALLBACK_MODEL", "sonnet").split(",") if m.strip()]
# Only needed for an API key that is not tied to one workspace (the API then asks which to bill).
WORKSPACE_ID = os.getenv("ANTHROPIC_WORKSPACE_ID", "").strip()
# Game mode screenshots the PC and reads its clipboard, and the app has no login, so it is off
# unless switched on here.
GAME_ENABLED = os.getenv("SAKUBUN_GAME", "").strip().lower() in ("1", "true", "on", "yes")
GAME_HOTKEY = os.getenv("SAKUBUN_GAME_HOTKEY", "ctrl+shift+j").strip() or "ctrl+shift+j"
SCENE_HOTKEY = os.getenv("SAKUBUN_SCENE_HOTKEY", "ctrl+shift+k").strip() or "ctrl+shift+k"
FRONTEND_DIST = ROOT / "frontend" / "dist"
# Left by the server when Claude Code's sign-in has failed or expired; the launcher sees it on the
# next start and opens the Claude sign-in page.
SIGNIN_FLAG = ROOT / ".claude-signin-needed"

