"""Run each agent through Claude Code on the user's Claude plan, instead of the Anthropic API.

Same roles, same prompts, same two MCP servers. Each role is one headless `claude -p` session with no built-in tools, only its
own MCP tools allowed (--permission-mode dontAsk denies everything else), and the order gate as a PreToolUse hook. Destructive
Alpaca tools are also on the settings deny list."""
import glob
import json
import os
import shlex
import subprocess
import sys

from desk import config, ledger

from .gate import NEVER, ORDER_TOOL
from .hub import alpaca_params, desk_params, unwrap
from .roles import ROLES

MODEL = "opus"   # Claude Code alias for the latest Opus on the user's plan


def find_bin():
    """DESK_CLAUDE_BIN, else `claude` on PATH, else the newest Claude Code bundled with the Claude desktop app."""
    if os.environ.get("DESK_CLAUDE_BIN"):
        return os.environ["DESK_CLAUDE_BIN"]
    from shutil import which
    if which("claude"):
        return which("claude")
    found = glob.glob(os.path.expanduser("~/Library/Application Support/Claude/claude-code/*/*/claude.app/Contents/MacOS/claude"))
    key = lambda p: [int(x) if x.isdigit() else 0 for x in p.split("/claude-code/")[1].split("/")[0].split(".")]  # noqa: E731
    return max(found, key=key) if found else None


def child_env(role, execute):
    """A clean environment: no inherited API key or desktop-app session variables, so Claude Code uses its own login."""
    keep = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR", "SHELL", "TERM")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update({k: v for k, v in os.environ.items() if k.startswith("DESK_")})
    env.update(DESK_ROLE=role, DESK_EXECUTE="1" if execute else "0", PYTHONPATH=str(config.ROOT))
    return env


def auth_status(binary):
    p = subprocess.run([binary, "auth", "status"], env=child_env("analyst", False), capture_output=True, text=True, timeout=60)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {"loggedIn": False, "raw": (p.stdout + p.stderr)[-300:]}


def _server(params):
    s = dict(type="stdio", command=params.command, args=list(params.args or []), env=dict(params.env or {}))
    return s


def write_mcp_config(path):
    cfg = {"mcpServers": {"alpaca": _server(alpaca_params()), "desk": _server(desk_params())}}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # holds the paper keys: owner-only, deleted after the run
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f)


def settings():
    hook = f"cd {shlex.quote(str(config.ROOT))} && {shlex.quote(sys.executable)} -m agent.cc_hook"
    return {"hooks": {"PreToolUse": [{"matcher": "mcp__.*", "hooks": [{"type": "command", "command": hook, "timeout": 60}]}]},
            "permissions": {"deny": [f"mcp__{t}" for t in sorted(NEVER)]}}


def command(binary, role, prompt, cfg_path, model):
    spec = ROLES[role]
    return [binary, "-p", prompt, "--system-prompt", spec.system, "--tools", "", "--allowedTools", ",".join(f"mcp__{t}" for t in spec.tools),
            "--permission-mode", "dontAsk", "--mcp-config", str(cfg_path), "--strict-mcp-config", "--settings", json.dumps(settings()),
            "--setting-sources", "", "--output-format", "stream-json", "--verbose", "--max-turns", "14", "--model", model,
            "--effort", spec.effort, "--no-session-persistence"]


def _text(content):
    """Tool-result text. Claude Code passes an MCP tool's structured output as {"result": "<text>"}; unwrap it so both
    backends record the same thing."""
    text = content if isinstance(content, str) else "\n".join(c.get("text", "") for c in content or [] if isinstance(c, dict))
    try:
        j = json.loads(text)
    except (TypeError, ValueError):
        return text
    return j["result"] if isinstance(j, dict) and set(j) == {"result"} and isinstance(j["result"], str) else text


def parse(role, stdout):
    """Turn Claude Code's stream-json into the same shape the API runner produces, and record any order that was sent."""
    out = dict(role=role, steps=[], final="", usage=[0, 0], stop=None, cost_usd=0.0, error=None)
    pending = {}
    for line in stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "assistant":
            for b in (ev.get("message") or {}).get("content") or []:
                if b.get("type") == "text" and b.get("text", "").strip():
                    out["steps"].append(dict(kind="say", text=b["text"]))
                    out["final"] = b["text"]
                elif b.get("type") == "tool_use":
                    name = b["name"][len("mcp__"):] if b["name"].startswith("mcp__") else b["name"]
                    step = dict(kind="tool", tool=name, args=b.get("input") or {}, result="", error=False, gated=False)
                    pending[b["id"]] = step
                    out["steps"].append(step)
        elif ev.get("type") == "user":
            for b in (ev.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in pending:
                    s = pending.pop(b["tool_use_id"])
                    text = _text(b.get("content"))
                    s.update(result=text[:2500], error=bool(b.get("is_error")),
                             gated="BLOCKED by the desk's order gate" in text or text.lstrip().startswith("DRY RUN") or "DRY RUN:" in text)
                    if s["tool"] == ORDER_TOOL and not s["gated"] and not s["error"]:
                        o = unwrap(text) or {}
                        tid = s["args"].get("client_order_id")
                        if tid and ledger.load(tid):
                            ledger.update(tid, status="sent", result=dict(status=o.get("status", "sent"), order_id=o.get("id"), raw=text[:800]))
                            ledger.log("order_sent", ticket=tid, status=o.get("status"), via="claude-code")
        elif ev.get("type") == "result":
            u = ev.get("usage") or {}
            out["usage"] = [int(u.get("input_tokens", 0)) + int(u.get("cache_read_input_tokens", 0)) + int(u.get("cache_creation_input_tokens", 0)),
                            int(u.get("output_tokens", 0))]
            out["cost_usd"] = float(ev.get("total_cost_usd") or 0)
            out["seconds"] = round((ev.get("duration_ms") or 0) / 1000, 1)
            out["stop"] = ev.get("subtype")
            if ev.get("is_error"):
                out["error"] = str(ev.get("result") or ev.get("subtype"))[:400]
            elif ev.get("result"):
                out["final"] = ev["result"]
    return out


def run_role(role, prompt, model=MODEL, execute=False, timeout=900):
    binary = find_bin()
    run_dir = config.STATE / "runs" / os.environ.get("DESK_RUN_ID", "adhoc")
    run_dir.mkdir(parents=True, exist_ok=True)
    cfg = run_dir / f"mcp-{role}.json"
    write_mcp_config(cfg)
    try:
        p = subprocess.run(command(binary, role, prompt, cfg, model), env=child_env(role, execute), cwd=str(config.ROOT),
                           capture_output=True, text=True, timeout=timeout)
    finally:
        cfg.unlink(missing_ok=True)
    out = parse(role, p.stdout)
    if p.returncode and not out["error"] and not out["steps"]:
        out["error"] = (p.stderr or p.stdout)[-400:]
    return out
