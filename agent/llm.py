"""Model access: Claude through the Anthropic API, or a scripted stand-in for offline tests."""
import itertools
import json
import os
from types import SimpleNamespace

MODEL = "claude-opus-5-5"
PRICE = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}  # $ per million tokens in / out


class Claude:
    """Claude Opus 5.5 with adaptive thinking (its default) and per-role effort. Server-side fallbacks are on: if a request is
    declined by a safety classifier, the API retries it on a fallback model inside the same call."""

    def __init__(self, model=MODEL):
        import anthropic
        self.client = anthropic.Anthropic()   # credentials: `ant auth login`, or ANTHROPIC_API_KEY
        self.model = model

    @staticmethod
    def source():
        """Which credential the SDK will use (never the value). An exported key overrides an `ant auth login` sign-in."""
        if os.environ.get("ANTHROPIC_API_KEY"):
            s = "ANTHROPIC_API_KEY from this shell"
        elif os.environ.get("ANTHROPIC_AUTH_TOKEN"):
            s = "ANTHROPIC_AUTH_TOKEN from this shell"
        else:
            s = "your `ant auth login` sign-in"
        return s + (", sent to ANTHROPIC_BASE_URL (not api.anthropic.com)" if os.environ.get("ANTHROPIC_BASE_URL") else "")

    def __call__(self, system, tools, messages, effort, role):
        return self.client.beta.messages.create(
            model=self.model, max_tokens=16000, system=system, tools=tools, messages=messages,
            output_config={"effort": effort}, betas=["server-side-fallback-2026-07-01"], fallbacks="default")


def explain(e):
    """Plain-language reason for an Anthropic API failure, or None if it is not one we recognize."""
    import anthropic
    msg = str(e)
    src = Claude.source()
    if "credit balance is too low" in msg:
        hint = ("" if not os.environ.get("ANTHROPIC_API_KEY") else
                " This run used an ANTHROPIC_API_KEY from the shell (inside Claude Code that is the app's own key); to use your "
                "`ant auth login` sign-in instead, prefix the command with `env -u ANTHROPIC_API_KEY -u ANTHROPIC_BASE_URL`.")
        return (f"The Anthropic organization behind {src} has no API credits.\n"
                "Fix: buy credits in the Console (platform.claude.com > Settings > Billing), or claim the monthly API credits "
                "a Max/Ultra/Team plan includes (claude.ai > Settings > Billing)." + hint)
    if isinstance(e, anthropic.AuthenticationError):
        return f"The API rejected {src} (401). Sign in with `ant auth login`, and make sure no stale ANTHROPIC_API_KEY is exported."
    if isinstance(e, anthropic.PermissionDeniedError):
        return f"{src} is not allowed to use {MODEL} (403)."
    if isinstance(e, anthropic.APIConnectionError):
        return f"Could not reach the Anthropic API ({src})."
    return None


class Scripted:
    """Offline stand-in for Claude. plans[role] is a list of steps; each step is a function of the role's tool results so far
    (list of parsed JSON or text) returning {"tool": name, "args": {...}} or {"text": "..."}. Used by tests and --fake runs."""

    model = "scripted"
    _ids = itertools.count(1)

    def __init__(self, plans):
        self.plans = plans
        self.pos = {}

    def __call__(self, system, tools, messages, effort, role):
        results = []
        for m in messages:
            if m["role"] == "user" and isinstance(m["content"], list):
                for b in m["content"]:
                    try:
                        results.append(json.loads(b["content"]))
                    except (TypeError, ValueError):
                        results.append(b["content"])
        i = self.pos.get(role, 0)
        self.pos[role] = i + 1
        plan = self.plans.get(role, [])
        step = plan[i](results, messages[0]["content"]) if i < len(plan) else {"text": "done"}
        usage = SimpleNamespace(input_tokens=0, output_tokens=0)
        if "tool" in step:
            blk = SimpleNamespace(type="tool_use", id=f"toolu_s{next(self._ids)}", name=step["tool"], input=step.get("args", {}))
            return SimpleNamespace(content=[blk], stop_reason="tool_use", usage=usage, model=self.model)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=step["text"])], stop_reason="end_turn", usage=usage, model=self.model)


def block_dict(b):
    if hasattr(b, "model_dump"):
        return b.model_dump(exclude_none=True)
    return {k: v for k, v in vars(b).items()}


def cost(model, tin, tout):
    pin, pout = PRICE.get(model, (0.0, 0.0))
    return tin / 1e6 * pin + tout / 1e6 * pout
