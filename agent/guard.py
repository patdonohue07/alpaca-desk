"""alpaca-guard: an MCP proxy in front of Alpaca's official MCP server, for any MCP client (Claude Desktop, Cursor, your own agent).

Point the client at this server instead of at Alpaca's:
- paper only: the upstream server is started with ALPACA_PAPER_TRADE=true, and the guard refuses to start unless the account
  number begins with PA;
- destructive tools are not even listed (close_all_positions, cancel_all_orders, update_account_config, stock and crypto
  orders, replace, exercise);
- place_option_order goes through only for an approved desk ticket copied field by field (the same gate the desk uses);
- GUARD_READONLY=1 lists only read tools; GUARD_DRY_RUN=1 checks orders against tickets but never sends them.

Claude Desktop config (claude_desktop_config.json):
  {"mcpServers": {"alpaca-guard": {"command": "<repo>/.venv/bin/python", "args": ["-m", "agent.guard"],
                                    "env": {"PYTHONPATH": "<repo>"}}}}
Paper keys come from ~/.alpaca_paper (or DESK_KEYS), as for the desk.
"""
import asyncio
import os
import sys

import mcp.server.stdio
import mcp_types as types
from mcp import ClientSession
from mcp.client.stdio import stdio_client
from mcp.server.lowlevel import Server

from desk import config, ledger

from .gate import NEVER, ORDER_TOOL, Gate
from .hub import alpaca_params, unwrap

WRITE = {"place_option_order", "place_stock_order", "place_crypto_order", "cancel_order_by_id", "cancel_all_orders", "replace_order_by_id",
         "close_position", "close_all_positions", "exercise_options_position", "do_not_exercise_options_position", "update_account_config",
         "create_watchlist", "update_watchlist_by_id", "delete_watchlist_by_id", "add_asset_to_watchlist_by_id", "remove_asset_from_watchlist_by_id"}

POLICY = ("alpaca-guard policy: paper account only; destructive tools hidden; place_option_order accepted only when client_order_id "
          "names a desk ticket approved by a human and every order field matches it exactly")


def _text(msg, err=True):
    return types.CallToolResult(content=[types.TextContent(type="text", text=msg)], is_error=err)


async def serve():
    config.STATE.mkdir(parents=True, exist_ok=True)
    errlog = open(config.STATE / "guard_stderr.log", "a")
    async with stdio_client(alpaca_params(), errlog=errlog) as (r, w), ClientSession(r, w) as up:
        await up.initialize()
        acct = unwrap((await up.call_tool("get_account_info", {})).content[0].text) or {}
        if not str(acct.get("account_number", "")).startswith("PA"):
            sys.exit("alpaca-guard: refusing to start, the Alpaca account is not a paper account")
        readonly = os.environ.get("GUARD_READONLY") == "1"
        upstream = (await up.list_tools()).tools
        exposed = [t for t in upstream if f"alpaca__{t.name}" not in NEVER and not (readonly and t.name in WRITE)]
        allowed = {f"alpaca__{t.name}" for t in exposed}
        gate = Gate(execute=os.environ.get("GUARD_DRY_RUN") != "1")
        policy_tool = types.Tool(name="guard_policy", description="Describe what this guard allows and blocks.",
                                 input_schema={"type": "object", "properties": {}})

        async def on_list_tools(ctx, params):
            return types.ListToolsResult(tools=[policy_tool] + exposed)

        async def on_call_tool(ctx, params):
            if params.name == "guard_policy":
                return _text(POLICY + (" (read-only mode)" if readonly else "") + f"; {len(exposed)} of {len(upstream)} Alpaca tools exposed", err=False)
            name, args = f"alpaca__{params.name}", dict(params.arguments or {})
            ok, msg = gate.check(name, args, allowed)
            if not ok:
                ledger.log("guard_block", tool=params.name, why=msg[:200])
                return _text(msg, err=not msg.startswith("DRY RUN"))
            res = await up.call_tool(params.name, args)
            if name == ORDER_TOOL:
                o = unwrap("\n".join(getattr(c, "text", "") for c in res.content)) or {}
                ledger.update(args["client_order_id"], status="sent", result=dict(status=o.get("status", "sent"), order_id=o.get("id"), via="alpaca-guard"))
                ledger.log("order_sent", ticket=args["client_order_id"], status=o.get("status"), via="alpaca-guard")
            return res

        server = Server("alpaca-guard", on_list_tools=on_list_tools, on_call_tool=on_call_tool)
        async with mcp.server.stdio.stdio_server() as (rs, ws):
            await server.run(rs, ws, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(serve())
