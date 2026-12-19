"""Claude Code backend: the PreToolUse gate hook, the stream-json parser and the clean child environment (no model calls)."""
import json
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
ORDER = dict(symbol="SPY270219P00600000", side="sell", qty="1", type="limit", limit_price="2.10", time_in_force="day", position_intent="sell_to_open")


def hook(tmp, event, role="trader", execute="1"):
    env = dict(os.environ, DESK_STATE=str(tmp), DESK_MOCK="1", DESK_ROLE=role, DESK_EXECUTE=execute, PYTHONPATH=str(ROOT))
    p = subprocess.run([sys.executable, "-m", "agent.cc_hook"], input=json.dumps(event), cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)["hookSpecificOutput"] if p.stdout.strip() else None


@pytest.fixture()
def ticket(tmp_path, monkeypatch):
    monkeypatch.setenv("DESK_STATE", str(tmp_path))
    import importlib
    import desk.config
    import desk.ledger
    importlib.reload(desk.config)
    importlib.reload(desk.ledger)
    t = desk.ledger.new_ticket("C125-A", "open", ORDER, dict(spot=680), on_schedule=True)
    return desk.ledger.update(t["id"], status="approved")


def test_hook_allows_exact_approved_order(tmp_path, ticket):
    assert hook(tmp_path, {"tool_name": "mcp__alpaca__place_option_order", "tool_input": ticket["order"]}) is None


def test_hook_denies_changed_price_and_dry_run(tmp_path, ticket):
    d = hook(tmp_path, {"tool_name": "mcp__alpaca__place_option_order", "tool_input": dict(ticket["order"], limit_price="2.00")})
    assert d["permissionDecision"] == "deny" and "does not match" in d["permissionDecisionReason"]
    d = hook(tmp_path, {"tool_name": "mcp__alpaca__place_option_order", "tool_input": ticket["order"]}, execute="0")
    assert d["permissionDecision"] == "deny" and d["permissionDecisionReason"].startswith("DRY RUN")


def test_hook_denies_destructive_and_out_of_role_tools(tmp_path):
    assert hook(tmp_path, {"tool_name": "mcp__alpaca__close_all_positions", "tool_input": {}})["permissionDecision"] == "deny"
    assert hook(tmp_path, {"tool_name": "mcp__alpaca__get_news", "tool_input": {}}, role="trader")["permissionDecision"] == "deny"
    assert hook(tmp_path, {"tool_name": "mcp__alpaca__get_news", "tool_input": {}}, role="analyst") is None


def test_hook_fails_closed(tmp_path):
    env = dict(os.environ, DESK_STATE=str(tmp_path), DESK_ROLE="no-such-role", PYTHONPATH=str(ROOT))
    p = subprocess.run([sys.executable, "-m", "agent.cc_hook"], input="{not json", cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_parse_stream_json(tmp_path, monkeypatch):
    monkeypatch.setenv("DESK_STATE", str(tmp_path))
    from agent import cc_backend
    lines = [
        {"type": "system", "subtype": "init"},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "Checking the clock."},
                                                      {"type": "tool_use", "id": "t1", "name": "mcp__alpaca__get_clock", "input": {}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "{\"data\":{\"is_open\":true}}"}]}]}},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t2", "name": "mcp__alpaca__place_option_order", "input": ORDER}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t2", "is_error": True,
                                                  "content": "DRY RUN: the order matches approved ticket x exactly"}]}},
        {"type": "result", "subtype": "success", "is_error": False, "result": "Done.", "total_cost_usd": 0.12,
         "usage": {"input_tokens": 100, "cache_read_input_tokens": 50, "output_tokens": 20}},
    ]
    out = cc_backend.parse("trader", "\n".join(json.dumps(x) for x in lines))
    tools = [s for s in out["steps"] if s["kind"] == "tool"]
    assert [s["tool"] for s in tools] == ["alpaca__get_clock", "alpaca__place_option_order"]
    assert not tools[0]["gated"] and tools[1]["gated"]
    assert out["final"] == "Done." and out["usage"] == [150, 20] and out["cost_usd"] == 0.12 and out["error"] is None


def test_child_env_drops_inherited_credentials(monkeypatch):
    from agent import cc_backend
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_SIMPLE", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.setenv(k, "x")
    env = cc_backend.child_env("trader", True)
    assert not any(k in env for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_SIMPLE", "CLAUDE_CODE_SESSION_ID"))
    assert env["DESK_ROLE"] == "trader" and env["DESK_EXECUTE"] == "1"


def test_command_gives_each_role_only_its_tools():
    from agent import cc_backend
    from agent.roles import ROLES
    cmd = cc_backend.command("claude", "trader", "Place ticket x.", "/tmp/cfg.json", "opus")
    allowed = cmd[cmd.index("--allowedTools") + 1].split(",")
    assert allowed == [f"mcp__{t}" for t in ROLES["trader"].tools]
    assert cmd[cmd.index("--tools") + 1] == "" and "--strict-mcp-config" in cmd and cmd[cmd.index("--permission-mode") + 1] == "dontAsk"
    deny = json.loads(cmd[cmd.index("--settings") + 1])["permissions"]["deny"]
    assert "mcp__alpaca__close_all_positions" in deny


def test_parse_unwraps_structured_results(tmp_path, monkeypatch):
    monkeypatch.setenv("DESK_STATE", str(tmp_path))
    from agent import cc_backend
    inner = json.dumps({"symbol": "SPY", "walls": {"calls_above": [750.0], "puts_below": [680.0]}})
    lines = [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "p1", "name": "mcp__desk__desk_positioning", "input": {}}]}},
             {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "p1", "content": json.dumps({"result": inner})}]}}]
    out = cc_backend.parse("analyst", "\n".join(json.dumps(x) for x in lines))
    assert json.loads(out["steps"][0]["result"])["walls"]["puts_below"] == [680.0]
