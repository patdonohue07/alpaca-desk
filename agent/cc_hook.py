"""PreToolUse hook for the Claude Code backend: the desk's order gate, enforced by Claude Code before any MCP tool runs.

Claude Code runs this for every mcp__* call and passes the call on stdin. Anything but a clean "allowed" answer is a deny,
including a crash in this script (fail closed)."""
import json
import os
import sys


def decide(event):
    from .gate import Gate
    from .roles import ROLES
    name = event.get("tool_name", "")
    tool = name[len("mcp__"):] if name.startswith("mcp__") else name
    role = ROLES[os.environ["DESK_ROLE"]]
    return Gate(execute=os.environ.get("DESK_EXECUTE") == "1").check(tool, event.get("tool_input") or {}, role.tools)


def main():
    try:
        ok, msg = decide(json.load(sys.stdin))
    except Exception as e:  # noqa: BLE001 - fail closed
        ok, msg = False, f"BLOCKED by the desk's order gate: gate error {type(e).__name__}: {e}"
    if ok:
        return 0
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": msg}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
