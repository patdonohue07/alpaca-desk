"""The desk's MCP server: the agents' instruments. Run: python -m desk.server (stdio).

Every number that ends up in an order is computed here, deterministically, from Alpaca and Kalshi data. The agents read
these results, write the reasoning and decide whether to escalate; they cannot change a contract, a size or a price.
"""
import datetime as dt
import json
import os

from mcp.server.mcpserver import MCPServer

from . import alpaca_data as ad
from . import config, ledger, playbook, skeptic, snapshot

mcp = MCPServer("alpaca-desk")


def _ticket_view(t):
    c = t["context"]
    keep = ("underlying", "spot", "strike", "expiry", "dte", "bid", "ask", "mid", "iv", "delta", "open_interest", "quote_time",
            "credit_per_contract", "collateral", "candidate_day", "next_candidate", "trend", "risk", "events", "credit", "captured", "opened_by")
    ctx = {k: c[k] for k in keep if k in c}
    if isinstance(ctx.get("risk"), dict):
        ctx["risk"] = {k: v for k, v in ctx["risk"].items() if k != "density_chart"}
    return dict(id=t["id"], kind=t["kind"], rule=t["rule"], on_schedule=t["on_schedule"], demo=t["demo"], status=t["status"],
                order=t["order"], hash=t["hash"][:16], context=ctx, memo=t.get("memo"), skeptic=t.get("skeptic"))


@mcp.tool()
def desk_positioning(symbol: str = "SPY") -> str:
    """Options positioning for one underlying from Alpaca's chain: open-interest walls, estimated dealer gamma and the gamma
    flip, ATM term structure and its shape, 25-delta skew, the option-implied (Breeden-Litzenberger) distribution for the
    expiry nearest 30 days, realized vol, the 200-day trend, and Monte Carlo touch-vs-finish odds for the nearest walls. Read-only."""
    summary, _ = snapshot.positioning(symbol)
    ledger.log("positioning", symbol=symbol, spot=summary.get("spot"))
    return json.dumps(summary, default=str)


@mcp.tool()
def desk_cross_market() -> str:
    """Two markets, one question: how big is the move into the next S&P close? Decodes Kalshi's S&P 500 close ladder (KXINX)
    with the audited C479 recipe and sets it beside SPY options for the same close. In my research the ladder forecast next-day
    volatility better than the VIX, but sizing trades on it lost money, so treat it as a second opinion only. Read-only."""
    out = snapshot.cross_market()
    ledger.log("cross_market", ok=bool((out.get("ladder") or {}).get("ok")))
    return json.dumps(out, default=str)


@mcp.tool()
def desk_events(until: str = "") -> str:
    """Scheduled FOMC, CPI, payrolls and GDP events from Kalshi's open markets, each with the market's own read (most likely
    Fed outcome, or the median of a release ladder), up to `until` (ISO date; default 70 days). Read-only."""
    end = dt.datetime.fromisoformat(until).replace(tzinfo=dt.timezone.utc) if until else None
    return json.dumps(snapshot.events(end), default=str)


@mcp.tool()
def desk_research() -> str:
    """Where the rule came from: the C125 search funnel (105,765 variants to 4 survivors), rule A's evidence and caveats, the
    research method, notable failed tests, and the rule's own live forward test. Read-only."""
    r = snapshot.research_record()
    return json.dumps(dict(rule_a=r["rule_a"], funnel=r["funnel"], ledger=r["ledger"], method=r["method"],
                           kills=[f"{a}: {b} - {c}" for a, b, c in r["kills"][:6]], forward=r["forward"]), default=str)


@mcp.tool()
def desk_scan_board(refresh: bool = False, top: int = 12) -> str:
    """The 110-stock board for C125's other strong survivor (F20_04419: 10-delta puts, >= 60 days, on 110 large US stocks):
    each name's candidate put, spread, open interest, annualized yield, earnings inside the option's life, and which names pass
    the desk's execution checks. Uses the latest saved scan unless refresh=true (about two minutes). Read-only; it never
    creates tickets."""
    from . import scanner
    b = scanner.scan() if refresh or scanner.latest() is None else scanner.latest()
    ok = sorted([r for r in b["rows"] if r.get("status") == "ok"], key=lambda r: -(r.get("yield_ann") or 0))
    fails = {}
    for r in b["rows"]:
        if r.get("status") != "ok":
            fails[r.get("status")] = fails.get(r.get("status"), 0) + 1
    keep = ("symbol", "sector", "spot", "above_ma", "contract", "dte", "strike", "bid", "ask", "spread", "iv", "delta", "oi", "yield_ann", "earnings_inside")
    return json.dumps(dict(as_of=b["as_of"], rule=b["rule"]["id"], names=b["names"], priced=b["priced"], passing=b["passing"], above_ma=b["above_ma"],
                           earnings_source=b["earnings_source"], top=[{k: r.get(k) for k in keep} for r in ok[:top]], failure_counts=fails,
                           note=b["note"]), default=str)


@mcp.tool()
def desk_playbook() -> str:
    """Apply C125 rule A (SPY 10-delta put write, >= 60 days, every 5th trading day, SPY above its 200-day mean, take profit
    at 50%) to today. Returns the decision and, if it calls for a trade, a ticket with the exact order and the scheduled
    events inside the option's life. The rule is frozen code; this tool is the only way a ticket is created."""
    d = playbook.decide(demo=os.environ.get("DESK_ALLOW_DEMO") == "1")
    t = d.pop("ticket", None)
    d["ticket"] = _ticket_view(t) if t else None
    ledger.log("playbook", action=d["action"], reasons=d["reasons"], ticket=t["id"] if t else None)
    return json.dumps(d, default=str)


@mcp.tool()
def desk_ticket(ticket_id: str) -> str:
    """Read one ticket: the frozen order (symbol, side, qty, limit price, client_order_id), its context and review state."""
    t = ledger.load(ticket_id)
    return json.dumps(_ticket_view(t) if t else dict(error=f"no ticket {ticket_id}"), default=str)


@mcp.tool()
def desk_memo(ticket_id: str, memo: str) -> str:
    """Attach the analyst's memo (why the rule fires, what positioning, the cross-market check and the event calendar say
    about the short strike, the main risks) to a ticket."""
    ledger.update(ticket_id, memo=memo[:4000])
    ledger.log("memo", ticket=ticket_id)
    return json.dumps(dict(ok=True))


@mcp.tool()
def desk_gates(ticket_id: str) -> str:
    """Run the deterministic pre-trade gates on a ticket now: paper account, no foreign positions in the underlying, market
    open, ticket age, rule conditions, live spread and quote age, price drift, open interest, implied vol, collateral,
    assignment odds, no stacking, not already sent; plus two information-only checks (scheduled events inside the option's
    life, Kalshi vs options) that cannot block a trade but must be read. Read-only."""
    t = ledger.load(ticket_id)
    if not t:
        return json.dumps(dict(error=f"no ticket {ticket_id}"))
    res = skeptic.check(t, allow_demo=os.environ.get("DESK_ALLOW_DEMO") == "1")
    ledger.update(ticket_id, skeptic=dict((t.get("skeptic") or {}), gates=res["gates"], gates_passed=res["passed"], checked=res["checked"]))
    ledger.log("gates", ticket=ticket_id, passed=res["passed"], failed=[g["name"] for g in res["gates"] if not g["ok"]])
    return json.dumps(res, default=str)


@mcp.tool()
def desk_review(ticket_id: str, recommend: str, concerns: str) -> str:
    """Record the skeptic's verdict on a ticket: recommend is 'proceed' or 'veto'; concerns lists the strongest reasons
    against the trade. The ticket goes to the human only if every blocking gate passed AND the skeptic recommends proceed."""
    t = ledger.load(ticket_id)
    if not t:
        return json.dumps(dict(error=f"no ticket {ticket_id}"))
    sk = t.get("skeptic") or {}
    if "gates_passed" not in sk:
        return json.dumps(dict(error="run desk_gates on this ticket first"))
    rec = recommend.strip().lower()
    if rec not in ("proceed", "veto"):
        return json.dumps(dict(error="recommend must be 'proceed' or 'veto'"))
    ok = sk["gates_passed"] and rec == "proceed"
    sk.update(recommend=rec, concerns=concerns[:3000])
    ledger.update(ticket_id, skeptic=sk, status="skeptic_pass" if ok else "vetoed")
    ledger.log("review", ticket=ticket_id, recommend=rec, gates_passed=sk["gates_passed"], status="skeptic_pass" if ok else "vetoed")
    return json.dumps(dict(ticket=ticket_id, status="skeptic_pass" if ok else "vetoed", gates_passed=sk["gates_passed"], recommend=rec))


@mcp.tool()
def desk_status() -> str:
    """Desk positions opened by its own filled paper orders, today's tickets, and the last journal entries."""
    today = ad.now_et().date().isoformat()
    tickets = [dict(id=t["id"], kind=t["kind"], demo=t["demo"], status=t["status"], contract=t["order"]["symbol"],
                    limit=t["order"]["limit_price"], result=(t.get("result") or {}).get("status")) for t in ledger.tickets(today)]
    pos = [{k: p[k] for k in ("symbol", "qty", "credit", "opened", "ticket")} for p in ledger.open_positions()]
    recent = [f"{j['at'][11:16]} {j['event']}" + (f" {j.get('ticket')}" if j.get("ticket") else "") for j in ledger.journal(10)]
    return json.dumps(dict(open_positions=pos, tickets_today=tickets, recent_journal=recent), default=str)


if __name__ == "__main__":
    config.STATE.mkdir(parents=True, exist_ok=True)
    mcp.run("stdio")
