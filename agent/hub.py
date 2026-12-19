"""Connects to the two MCP servers (Alpaca's official server and the desk's own) and exposes their tools to Claude under
namespaced names: alpaca__get_clock, desk__desk_playbook, ..."""
import contextlib
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from desk import config

ROOT = config.ROOT
ALPACA_TOOLSETS = "account,trading,assets,stock-data,options-data,news"   # no crypto, no watchlists, no locates


def alpaca_params():
    """Alpaca's MCP server, forced into paper mode. DESK_ALPACA_CMD swaps in a stand-in server for offline tests."""
    env = dict(PATH=os.environ.get("PATH", ""), HOME=os.environ.get("HOME", ""), ALPACA_PAPER_TRADE="true", ALPACA_TOOLSETS=ALPACA_TOOLSETS)
    if os.environ.get("DESK_ALPACA_CMD"):
        cmd = os.environ["DESK_ALPACA_CMD"].split()
        env.update({k: v for k, v in os.environ.items() if k.startswith("DESK_")})
        return StdioServerParameters(command=cmd[0], args=cmd[1:], env=env, cwd=str(ROOT))
    key, sec = config.load_keys()
    env.update(ALPACA_API_KEY=key, ALPACA_SECRET_KEY=sec)
    exe = ROOT / ".venv-alpaca" / "bin" / "alpaca-mcp-server"
    return StdioServerParameters(command=str(exe), args=[], env=env)


def desk_params():
    env = dict(PATH=os.environ.get("PATH", ""), HOME=os.environ.get("HOME", ""), PYTHONPATH=str(ROOT))
    env.update({k: v for k, v in os.environ.items() if k.startswith("DESK_")})
    return StdioServerParameters(command=sys.executable, args=["-m", "desk.server"], env=env, cwd=str(ROOT))


class Hub:
    def __init__(self):
        self.sessions, self.schemas = {}, {}
        self._stack = contextlib.AsyncExitStack()

    async def __aenter__(self):
        err = open(config.STATE / "mcp_stderr.log", "a")
        for ns, params in (("alpaca", alpaca_params()), ("desk", desk_params())):
            r, w = await self._stack.enter_async_context(stdio_client(params, errlog=err))
            s = await self._stack.enter_async_context(ClientSession(r, w))
            await s.initialize()
            self.sessions[ns] = s
            for t in (await s.list_tools()).tools:
                self.schemas[f"{ns}__{t.name}"] = dict(name=f"{ns}__{t.name}", description=(t.description or "")[:1500], input_schema=t.input_schema)
        return self

    async def __aexit__(self, *exc):
        await self._stack.aclose()

    def tools(self, allowed):
        missing = [n for n in allowed if n not in self.schemas]
        if missing:
            raise RuntimeError(f"tools not offered by the servers: {missing}")
        return [self.schemas[n] for n in allowed]

    async def call(self, name, args):
        ns, tool = name.split("__", 1)
        res = await self.sessions[ns].call_tool(tool, args or {})
        text = "\n".join(getattr(c, "text", "") for c in res.content)
        return text, bool(res.is_error)


def unwrap(text):
    """Alpaca's server wraps API data as {"_alpaca_mcp_security": ..., "data": ...}; return the data part as a dict."""
    try:
        j = json.loads(text)
    except (TypeError, ValueError):
        return None
    return j.get("data", j) if isinstance(j, dict) else j
