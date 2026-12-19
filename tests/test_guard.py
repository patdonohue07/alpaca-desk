"""alpaca-guard, driven by a real MCP client, in front of the stand-in Alpaca server."""
import asyncio
import json
import os
import pathlib
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = pathlib.Path(__file__).resolve().parents[1]
ORDER = dict(symbol="SPY270219P00600000", side="sell", qty="1", type="limit", limit_price="2.10", time_in_force="day", position_intent="sell_to_open")


def guard_env(tmp, **extra):
    return dict(PATH=os.environ["PATH"], HOME=os.environ["HOME"], PYTHONPATH=str(ROOT), DESK_STATE=str(tmp), DESK_MOCK="1",
                DESK_ALPACA_CMD=f"{sys.executable} {ROOT / 'tests' / 'fake_alpaca.py'}", **extra)


async def session(tmp, calls, **extra):
    p = StdioServerParameters(command=sys.executable, args=["-m", "agent.guard"], env=guard_env(tmp, **extra), cwd=str(ROOT))
    async with stdio_client(p) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        names = [t.name for t in (await s.list_tools()).tools]
        out = []
        for tool, args in calls:
            res = await s.call_tool(tool, args)
            out.append((bool(res.is_error), "\n".join(getattr(c, "text", "") for c in res.content)))
        return names, out


def approved_ticket(tmp):
    os.environ["DESK_STATE"] = str(tmp)
    import importlib
    import desk.config
    import desk.ledger
    importlib.reload(desk.config)
    importlib.reload(desk.ledger)
    t = desk.ledger.new_ticket("C125-A", "open", ORDER, dict(spot=680), on_schedule=True)
    return desk.ledger.update(t["id"], status="approved")


def test_guard_hides_destructive_tools_and_blocks_free_orders(tmp_path):
    names, out = asyncio.run(session(tmp_path, [("place_option_order", dict(ORDER, client_order_id="my-own")), ("guard_policy", {})]))
    assert "close_all_positions" not in names and "place_option_order" in names and "guard_policy" in names
    assert out[0][0] and "BLOCKED" in out[0][1]
    assert not (tmp_path / "fake_orders.jsonl").exists()


def test_guard_sends_only_the_exact_approved_ticket(tmp_path):
    t = approved_ticket(tmp_path)
    _, out = asyncio.run(session(tmp_path, [("place_option_order", dict(t["order"], limit_price="0.05")), ("place_option_order", dict(t["order"]))]))
    assert out[0][0] and "does not match" in out[0][1]
    assert not out[1][0]
    sent = [json.loads(x) for x in (tmp_path / "fake_orders.jsonl").read_text().splitlines()]
    assert len(sent) == 1 and sent[0]["limit_price"] == t["order"]["limit_price"]


def test_guard_readonly_lists_no_write_tools(tmp_path):
    names, _ = asyncio.run(session(tmp_path, [], GUARD_READONLY="1"))
    assert "place_option_order" not in names and "get_clock" in names
