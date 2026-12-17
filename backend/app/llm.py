"""Where the AI features get their answers.

Every AI feature in the app comes down to one call: send a prompt, get back a JSON object that
matches a schema. A provider is anything that can do that. Which one is used is set by
SAKUBUN_AI in .env:

- "claude-cli" (default): runs the Claude Code command-line tool on this PC, signed in with your
  own Claude account, so requests count against your Claude plan instead of API credits.
- "anthropic-api": calls the Claude API with ANTHROPIC_API_KEY (pay-per-token API credits).

A locally hosted model (Ollama, LM Studio, llama.cpp and the like) is meant to be added here as
another provider: a class with `name`, `label`, `problem()` and `complete_json()`, registered in
PROVIDERS. Nothing else in the app needs to change.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import config


class AIError(Exception):
    def __init__(self, code: str, message: str, status: int = 502):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


SYSTEM = ("You are the language engine of a Japanese learning app. Each message is one task from the app. "
          "Do exactly that task and answer only in the requested structured format.")


def _json_from_text(text: str) -> dict | None:
    """The first JSON object in a reply, also when it is wrapped in a code fence or a sentence."""
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    for candidate in ([fenced.group(1)] if fenced else []) + [text, text[text.find("{"): text.rfind("}") + 1]]:
        try:
            value = json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(value, dict):
            return value
    return None


class ClaudeCLI:
    """Runs `claude -p` (Claude Code in print mode) for each request.

    The prompt goes in on stdin and the answer comes back as one JSON document on stdout. The
    schema is passed with --json-schema, so the reply arrives already validated as
    `structured_output`. The CLI runs in an empty folder with no tools, no MCP servers and no
    saved session, so it only answers the prompt.
    """
    name, label = "claude-cli", "Claude Code (your Claude plan)"
    TIMEOUT = 300
    _workdir: str | None = None
    _slots = threading.BoundedSemaphore(3)        # at most three CLI processes at once

    # ---- finding the program ----
    @staticmethod
    def _locate() -> str | None:
        if config.CLAUDE_PATH:
            return config.CLAUDE_PATH if Path(config.CLAUDE_PATH).is_file() else None
        return shutil.which("claude")

    @staticmethod
    def command(path: str, windows: bool | None = None) -> tuple[list[str], bool]:
        """The program to start, and whether JSON can safely be passed on its command line.

        On Windows an npm install of Claude Code is a `claude.cmd` batch file, and batch files
        mangle quotes in arguments, which would break the JSON schema. In that case run the
        package's cli.js with Node directly. If that cannot be found, the schema goes into the
        prompt instead of onto the command line.
        """
        windows = sys.platform == "win32" if windows is None else windows
        if windows and Path(path).suffix.lower() in (".cmd", ".bat"):
            cli = Path(path).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "cli.js"
            node = shutil.which("node")
            if cli.is_file() and node:
                return [node, str(cli)], True
            return [path], False
        return [path], True

    def problem(self) -> str:
        if not self._locate():
            if config.CLAUDE_PATH:
                return f"SAKUBUN_CLAUDE_PATH points to {config.CLAUDE_PATH}, which doesn’t exist."
            return ("the Claude Code command-line tool wasn’t found on this PC. Install Claude Code, run `claude` once "
                    "in a terminal to sign in with your Claude account, then restart this server.")
        return ""

    # ---- one request ----
    def _cwd(self) -> str:
        if not ClaudeCLI._workdir or not Path(ClaudeCLI._workdir).is_dir():
            ClaudeCLI._workdir = tempfile.mkdtemp(prefix="sakubun-ai-")   # no project files or CLAUDE.md here
        return ClaudeCLI._workdir

    def args(self, schema: dict, model: str = "") -> tuple[list[str], bool]:
        path = self._locate()
        if not path:
            raise AIError("ai_disabled", f"AI features are off: {self.problem()}", 503)
        cmd, schema_on_cli = self.command(path)
        cmd += ["-p", "--output-format", "json", "--no-session-persistence", "--tools", "",
                "--strict-mcp-config", "--disable-slash-commands", "--system-prompt", SYSTEM]
        if model:
            cmd += ["--model", model]
        if config.EFFORT:
            cmd += ["--effort", config.EFFORT]
        if schema_on_cli:
            cmd += ["--json-schema", json.dumps(schema, ensure_ascii=True, separators=(",", ":"))]
        return cmd, schema_on_cli

    @staticmethod
    def _env() -> dict:
        env = dict(os.environ)
        # An API key in the environment (for example left in .env) would make the CLI bill API
        # credits instead of the Claude plan, so it never reaches the CLI.
        for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
            env.pop(key, None)
        return env

    AUTH_SIGNS = ("not logged in", "/login", "log in", "login", "authenticat", "oauth", "session expired", "token expired",
                  "invalid api key", "unauthorized", "401", "credentials")

    @staticmethod
    def _signin_needed(needed: bool) -> None:
        """Leave or clear the note that tells the launcher to open the Claude sign-in page next start."""
        try:
            if needed:
                config.SIGNIN_FLAG.touch()
            elif config.SIGNIN_FLAG.exists():
                config.SIGNIN_FLAG.unlink()
        except OSError:
            pass

    LIMIT_SIGNS = ("usage limit", "rate limit", "limit reached", "limit will reset", "out of usage", "usage credits",
                   "switch to another model", "settings/usage", "weekly limit", "overloaded")

    @classmethod
    def _failure(cls, text: str) -> AIError:
        low = text.lower()
        if any(s in low for s in cls.LIMIT_SIGNS):          # checked first: these messages are specific
            return AIError("rate_limited", "Your Claude plan’s usage limit has been reached"
                           f"{', also for the lighter fallback model' if config.FALLBACK_MODELS else ''}. It resets after a "
                           "few hours (a weekly limit after a few days); claude.ai/settings/usage shows when. "
                           f"Claude Code said: {text.strip()[:200]}", 429)
        if any(s in low for s in cls.AUTH_SIGNS):
            cls._signin_needed(True)
            return AIError("auth", "Claude Code needs you to sign in again (its sign-in has expired or was never finished). "
                           "Close the Sakubun Desk window and start it again: it will open the Claude sign-in page. "
                           "Or run `claude auth login` in a terminal.", 401)
        return AIError("cli_failed", f"Claude Code returned an error: {text.strip()[:300] or 'no details'}")

    # Models whose usage ran out recently, and when; they are skipped for a while instead of failing every request.
    _limited: dict[str, float] = {}
    LIMIT_PAUSE = 30 * 60

    def complete_json(self, prompt: str, schema: dict) -> dict:
        """Ask the main model; if the plan's usage for it has run out, ask the fallback model(s) instead."""
        now = time.time()
        models = [config.MODEL] + [m for m in config.FALLBACK_MODELS if m != config.MODEL]
        ready = [m for m in models if now - ClaudeCLI._limited.get(m, 0) > self.LIMIT_PAUSE] or models[-1:]
        for i, model in enumerate(ready):
            try:
                return self._ask(prompt, schema, model)
            except AIError as e:
                if e.code != "rate_limited" or i == len(ready) - 1:
                    raise
                ClaudeCLI._limited[model] = time.time()
        raise AIError("rate_limited", "Your Claude plan’s usage limit has been reached.", 429)   # not reached

    def _ask(self, prompt: str, schema: dict, model: str) -> dict:
        cmd, schema_on_cli = self.args(schema, model)
        if not schema_on_cli:
            prompt += ("\n\nReply with only one JSON object, no other text, matching this JSON Schema:\n"
                       + json.dumps(schema, ensure_ascii=False))
        with self._slots:
            try:
                run = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                     errors="replace", cwd=self._cwd(), env=self._env(), timeout=self.TIMEOUT)
            except subprocess.TimeoutExpired:
                raise AIError("timeout", "Claude Code took too long to answer. Try again, or try a shorter piece of text.", 504)
            except OSError as e:
                raise AIError("ai_disabled", f"Couldn’t start Claude Code ({e}). Check that it is installed.", 503)

        out = run.stdout.strip()
        doc = (_json_from_text(out.splitlines()[-1]) if out else None) or _json_from_text(out)
        if doc is None or doc.get("type") != "result":
            raise self._failure(run.stderr or run.stdout)
        if doc.get("is_error") or doc.get("subtype") != "success":
            raise self._failure(str(doc.get("result") or doc.get("subtype") or run.stderr))
        self._signin_needed(False)
        if isinstance(doc.get("structured_output"), dict):
            return doc["structured_output"]
        value = _json_from_text(str(doc.get("result", "")))
        if value is None:
            raise AIError("invalid_json", "The answer came back unreadable. Try again.")
        return value


class AnthropicAPI:
    """The Claude API with an API key (billed per token as API credits)."""
    name, label = "anthropic-api", "Claude API (API key)"
    # Models that accept the server-side refusal fallback; on these a declined request is re-run
    # on a fallback model inside the same call instead of failing.
    FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
    _client = None

    @staticmethod
    def _model() -> str:
        return config.MODEL or "claude-opus-5-5"

    def problem(self) -> str:
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return "the anthropic package is not installed (pip install anthropic)."
        if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN") or os.getenv("ANTHROPIC_PROFILE"):
            return ""
        if (Path.home() / ".config" / "anthropic").is_dir():      # `ant auth login` profile
            return ""
        return "no Anthropic API key is set. Add ANTHROPIC_API_KEY to the .env file and restart the server."

    def _get_client(self):
        missing = self.problem()
        if missing:
            raise AIError("ai_disabled", f"AI features are off: {missing}", 503)
        if AnthropicAPI._client is None:
            import anthropic
            headers = {"anthropic-workspace-id": config.WORKSPACE_ID} if config.WORKSPACE_ID else None
            AnthropicAPI._client = anthropic.Anthropic(timeout=180.0, max_retries=1, default_headers=headers)
        return AnthropicAPI._client

    def complete_json(self, prompt: str, schema: dict) -> dict:
        import anthropic
        client = self._get_client()
        model = self._model()
        kwargs = dict(model=model, max_tokens=16000, system=SYSTEM,
                      output_config={"effort": config.EFFORT or "medium", "format": {"type": "json_schema", "schema": schema}},
                      messages=[{"role": "user", "content": prompt}])
        try:
            if model in self.FALLBACK_MODELS:
                response = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
            else:
                response = client.messages.create(**kwargs)
        except anthropic.AuthenticationError:
            raise AIError("auth", "The Anthropic API key was rejected. Check ANTHROPIC_API_KEY in the .env file.")
        except anthropic.PermissionDeniedError:
            raise AIError("auth", "This API key isn’t allowed to use the configured model.")
        except anthropic.NotFoundError:
            raise AIError("config", f"The model “{model}” wasn’t found. Check SAKUBUN_MODEL.")
        except anthropic.RateLimitError:
            raise AIError("rate_limited", "Claude is rate-limiting requests right now. Wait a minute, then try again.", 429)
        except anthropic.BadRequestError as e:
            if "workspace" in str(e.message).lower():
                raise AIError("config", "This API key isn’t tied to a workspace, so the API doesn’t know which one to bill. "
                              "Add ANTHROPIC_WORKSPACE_ID to the .env file, or create a key inside a workspace instead.")
            if "credit balance" in str(e.message).lower():
                raise AIError("config", "The API account has no credits left. Switch SAKUBUN_AI to claude-cli to use your Claude plan.")
            raise AIError("bad_request", f"Claude rejected the request: {e.message}")
        except anthropic.APIStatusError as e:
            raise AIError("upstream", f"Claude returned an error ({e.status_code}). Try again shortly.")
        except anthropic.APIConnectionError:
            raise AIError("network", "Couldn’t reach the Anthropic API. Check this machine’s internet connection.")
        if response.stop_reason == "refusal":
            raise AIError("refused", "Claude declined to work on this text.")
        if response.stop_reason == "max_tokens":
            raise AIError("too_long", "The answer was cut off. Try a shorter piece of text.")
        value = _json_from_text(next((b.text for b in response.content if b.type == "text"), ""))
        if value is None:
            raise AIError("invalid_json", "The answer came back unreadable. Try again.")
        return value


PROVIDERS = {p.name: p for p in (ClaudeCLI, AnthropicAPI)}


def provider():
    cls = PROVIDERS.get(config.AI_PROVIDER)
    if cls is None:
        raise AIError("config", f"SAKUBUN_AI is “{config.AI_PROVIDER}”, which isn’t one of: {', '.join(PROVIDERS)}.", 503)
    return cls()


def status() -> dict:
    """What the app shows about the AI features."""
    try:
        p = provider()
        problem = p.problem()
        return {"enabled": not problem, "provider": p.name, "label": p.label, "model": config.MODEL or "default", "problem": problem}
    except AIError as e:
        return {"enabled": False, "provider": config.AI_PROVIDER, "label": config.AI_PROVIDER, "model": config.MODEL, "problem": e.message}


def complete_json(prompt: str, schema: dict) -> dict:
    return provider().complete_json(prompt, schema)
