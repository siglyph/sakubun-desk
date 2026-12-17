"""The Claude Code provider, run against a stand-in `claude` program that records how it was called."""
import json
import os
import stat
import sys
import textwrap
from pathlib import Path

import pytest

from app import ai, config, llm

SCHEMA = {"type": "object", "properties": {"en": {"type": "string"}}, "required": ["en"], "additionalProperties": False}


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    """Install a fake `claude`. Its behaviour is picked with FAKE_MODE; each call is logged to calls.jsonl."""
    log = tmp_path / "calls.jsonl"
    script = tmp_path / "claude"
    script.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import json, os, sys, time
        prompt = sys.stdin.read()
        with open({str(log)!r}, "a", encoding="utf-8") as f:
            f.write(json.dumps({{"argv": sys.argv[1:], "prompt": prompt, "cwd": os.getcwd(),
                                 "api_key": "ANTHROPIC_API_KEY" in os.environ}}) + "\\n")
        mode = os.environ.get("FAKE_MODE", "ok")
        base = {{"type": "result", "subtype": "success", "is_error": False, "num_turns": 2}}
        if mode == "ok":
            print(json.dumps({{**base, "result": "{{}}", "structured_output": {{"en": "I like cats."}}}}))
        elif mode == "text":
            print(json.dumps({{**base, "result": "Here you go:\\n```json\\n{{\\"en\\": \\"From text.\\"}}\\n```"}}))
        elif mode == "login":
            print(json.dumps({{**base, "is_error": True, "result": "Not logged in · Please run /login"}}))
        elif mode == "expired":
            print(json.dumps({{**base, "is_error": True, "result": "Failed to authenticate: OAuth session expired and could not be refreshed"}}))
        elif mode == "credits-unless-sonnet":
            if "sonnet" in sys.argv:
                print(json.dumps({{**base, "result": "{{}}", "structured_output": {{"en": "From the fallback."}}}}))
            else:
                print(json.dumps({{**base, "is_error": True, "result": "You're out of usage credits. Switch to another model, or manage usage credits at https://claude.ai/settings/usage?from=cc_cli_limit_message, to continue."}}))
        elif mode == "limit":
            print(json.dumps({{**base, "is_error": True, "result": "Claude usage limit reached. Your limit will reset at 5pm."}}))
        elif mode == "crash":
            print("error: unknown option '--json-schema'", file=sys.stderr); sys.exit(1)
        elif mode == "slow":
            time.sleep(5)
    """), encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(config, "AI_PROVIDER", "claude-cli")
    monkeypatch.setattr(config, "CLAUDE_PATH", str(script))
    monkeypatch.setattr(config, "MODEL", "")
    monkeypatch.setattr(config, "EFFORT", "medium")
    monkeypatch.setattr(config, "SIGNIN_FLAG", tmp_path / ".claude-signin-needed")
    monkeypatch.setattr(config, "FALLBACK_MODELS", ["sonnet"])
    monkeypatch.setattr(llm.ClaudeCLI, "_limited", {})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-reach-the-cli")

    def calls():
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    return calls


def test_answer_comes_from_the_cli(fake_claude):
    assert llm.complete_json("猫が好きです。を訳して", SCHEMA) == {"en": "I like cats."}
    call = fake_claude()[0]
    argv = call["argv"]
    assert argv[:3] == ["-p", "--output-format", "json"]
    assert json.loads(argv[argv.index("--json-schema") + 1]) == SCHEMA
    assert argv[argv.index("--tools") + 1] == "" and "--no-session-persistence" in argv and "--strict-mcp-config" in argv
    assert argv[argv.index("--effort") + 1] == "medium" and "--model" not in argv
    assert call["prompt"] == "猫が好きです。を訳して"                         # Japanese goes in on stdin, intact
    assert call["api_key"] is False                                         # the plan is used, not API credits
    assert Path(call["cwd"]).resolve() != Path.cwd().resolve() and "sakubun-ai-" in call["cwd"]


def test_model_setting_is_passed(fake_claude, monkeypatch):
    monkeypatch.setattr(config, "MODEL", "sonnet")
    llm.complete_json("x", SCHEMA)
    argv = fake_claude()[0]["argv"]
    assert argv[argv.index("--model") + 1] == "sonnet"


def test_json_in_the_reply_text_is_accepted(fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "text")
    assert llm.complete_json("x", SCHEMA) == {"en": "From text."}


@pytest.mark.parametrize("mode,code,status", [("login", "auth", 401), ("expired", "auth", 401), ("limit", "rate_limited", 429), ("crash", "cli_failed", 502)])
def test_failures_are_explained(fake_claude, monkeypatch, mode, code, status):
    monkeypatch.setenv("FAKE_MODE", mode)
    with pytest.raises(llm.AIError) as e:
        llm.complete_json("x", SCHEMA)
    assert e.value.code == code and e.value.status == status


def test_out_of_usage_falls_back_to_a_lighter_model(fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "credits-unless-sonnet")
    assert llm.complete_json("x", SCHEMA) == {"en": "From the fallback."}
    first, second = fake_claude()
    assert "--model" not in first["argv"] and second["argv"][second["argv"].index("--model") + 1] == "sonnet"
    llm.complete_json("y", SCHEMA)                               # the exhausted model is skipped for a while
    third = fake_claude()[2]
    assert third["argv"][third["argv"].index("--model") + 1] == "sonnet" and len(fake_claude()) == 3


def test_out_of_usage_everywhere_is_explained(fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "limit")
    with pytest.raises(llm.AIError) as e:
        llm.complete_json("x", SCHEMA)
    assert e.value.code == "rate_limited" and "claude.ai/settings/usage" in e.value.message and len(fake_claude()) == 2
    assert not config.SIGNIN_FLAG.exists()                       # a limit is not a sign-in problem


def test_expired_sign_in_is_flagged_for_the_launcher(fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "expired")
    with pytest.raises(llm.AIError) as e:
        llm.complete_json("x", SCHEMA)
    assert "sign in again" in e.value.message and config.SIGNIN_FLAG.exists()
    monkeypatch.setenv("FAKE_MODE", "ok")                       # signed in again: the note goes away
    llm.complete_json("x", SCHEMA)
    assert not config.SIGNIN_FLAG.exists()


def test_slow_answer_times_out(fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "slow")
    monkeypatch.setattr(llm.ClaudeCLI, "TIMEOUT", 1)
    with pytest.raises(llm.AIError) as e:
        llm.complete_json("x", SCHEMA)
    assert e.value.code == "timeout"


def test_missing_cli_is_reported(monkeypatch):
    monkeypatch.setattr(config, "AI_PROVIDER", "claude-cli")
    monkeypatch.setattr(config, "CLAUDE_PATH", "")
    monkeypatch.setattr(llm.shutil, "which", lambda name: None)
    status = llm.status()
    assert status["enabled"] is False and "wasn’t found" in status["problem"]
    with pytest.raises(llm.AIError) as e:
        llm.complete_json("x", SCHEMA)
    assert e.value.code == "ai_disabled" and e.value.status == 503


def test_unknown_provider(monkeypatch):
    monkeypatch.setattr(config, "AI_PROVIDER", "skynet")
    assert llm.status()["enabled"] is False
    with pytest.raises(llm.AIError):
        llm.complete_json("x", SCHEMA)


def test_windows_npm_install_runs_node_directly(tmp_path, monkeypatch):
    shim = tmp_path / "claude.cmd"
    shim.write_text("@echo off\n")
    monkeypatch.setattr(llm.shutil, "which", lambda name: "C:/node/node.exe" if name == "node" else None)
    # cli.js not found: the schema has to travel in the prompt
    assert llm.ClaudeCLI.command(str(shim), windows=True) == ([str(shim)], False)
    cli = tmp_path / "node_modules" / "@anthropic-ai" / "claude-code" / "cli.js"
    cli.parent.mkdir(parents=True)
    cli.write_text("")
    assert llm.ClaudeCLI.command(str(shim), windows=True) == (["C:/node/node.exe", str(cli)], True)
    assert llm.ClaudeCLI.command("C:/Users/j/.local/bin/claude.exe", windows=True) == (["C:/Users/j/.local/bin/claude.exe"], True)


def test_schema_goes_in_the_prompt_when_the_command_line_cannot_carry_it(fake_claude, monkeypatch):
    monkeypatch.setattr(llm.ClaudeCLI, "command", staticmethod(lambda path, windows=None: ([path], False)))
    llm.complete_json("訳して", SCHEMA)
    call = fake_claude()[0]
    assert "--json-schema" not in call["argv"] and call["prompt"].startswith("訳して") and '"required": ["en"]' in call["prompt"]


def test_app_features_use_the_configured_provider(fake_claude, monkeypatch):
    """An app feature builds its prompt and schema and hands them to the provider."""
    monkeypatch.setenv("FAKE_MODE", "ok")
    monkeypatch.setattr(llm.ClaudeCLI, "complete_json", lambda self, prompt, schema: {
        "answer": "Use たり.", "picks": [{"id": "g1-l11-tari-tari", "why": "Lists actions."}]})
    r = ai.ask_grammar("I do X or Y")
    assert r["picks"][0]["id"] == "g1-l11-tari-tari"
