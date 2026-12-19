"""Deterministic pre-trade gates. The LLM skeptic reviews on top of these; it can add a veto but cannot clear a failed gate."""
import datetime as dt

from . import alpaca_data as ad
from . import config, ledger, snapshot

G = config.GATES


def _gate(name, ok, detail):
    return dict(name=name, ok=bool(ok), detail=detail)


def check(ticket, allow_demo=False):
    t, ctx, o = ticket, ticket["context"], ticket["order"]
    und = ctx.get("underlying", config.RULE_A["underlying"])
    out = []
    acct = ad.account()
    out.append(_gate("paper_account", str(acct.get("account_number", "")).startswith("PA"), f"account {str(acct.get('account_number'))[:4]}…"))
    mine = {p["symbol"] for p in ledger.open_positions()}
    foreign = [p["symbol"] for p in ad.positions() if (p["symbol"] == und or p["symbol"].startswith(und) and len(p["symbol"]) > 15) and p["symbol"] not in mine]
    out.append(_gate("no_foreign_positions", not foreign, f"positions in {und} not opened by the desk: {foreign}" if foreign else f"no other {und} positions in the account"))
    clk = ad.clock()
    out.append(_gate("market_open", clk.get("is_open"), "market open" if clk.get("is_open") else f"market closed (next open {clk.get('next_open')})"))
    age = ledger.age_minutes(t)
    out.append(_gate("ticket_fresh", age <= G["ticket_ttl_min"], f"ticket is {age:.0f} min old (limit {G['ticket_ttl_min']})"))
    if t["on_schedule"]:
        out.append(_gate("on_rule", True, "rule A conditions met on schedule"))
    else:
        out.append(_gate("on_rule", allow_demo, "off-rule demo ticket" + (" (allowed by --demo)" if allow_demo else "; not allowed without --demo")))
    q = ad.option_quote(o["symbol"])
    if not q or q["bid"] <= 0 or q["ask"] <= 0:
        out.append(_gate("live_quote", False, "no two-sided quote now"))
    else:
        m = (q["bid"] + q["ask"]) / 2
        sp = (q["ask"] - q["bid"]) / m
        out.append(_gate("spread", sp <= G["max_spread_frac"], f"bid {q['bid']:.2f} / ask {q['ask']:.2f}, spread {sp:.0%} of mid (limit {G['max_spread_frac']:.0%})"))
        qt = q.get("quote_time")
        if qt:
            qa = (ad.now_et() - dt.datetime.fromisoformat(qt.replace("Z", "+00:00"))).total_seconds() / 60
            out.append(_gate("quote_age", qa <= G["max_quote_age_min"] or not clk.get("is_open"), f"latest quote {qa:.0f} min old"))
        lim = float(o["limit_price"])
        ref = q["bid"] if o["side"] == "sell" else q["ask"]
        drift = abs(ref - lim) / lim if lim else 1.0
        out.append(_gate("price_unchanged", drift <= 0.10, f"ticket limit {lim:.2f}, {'bid' if o['side'] == 'sell' else 'ask'} now {ref:.2f} ({drift:.0%} move)"))
    if t["kind"] == "open":
        oi = ctx.get("open_interest")
        out.append(_gate("open_interest", oi is not None and oi >= G["min_open_interest"], f"open interest {oi} (min {G['min_open_interest']})"))
        iv = ctx.get("iv")
        lo, hi = G["iv_range"]
        out.append(_gate("iv_sane", iv is not None and lo <= iv <= hi, f"implied vol {iv:.1%}" if iv else "no implied vol"))
        col = float(ctx["collateral"])
        obp = float(acct.get("options_buying_power") or 0)
        out.append(_gate("collateral", col <= G["max_collateral"] and col <= G["max_collateral_frac"] * obp,
                         f"cash-secured collateral ${col:,.0f} (cap ${G['max_collateral']:,.0f} and {G['max_collateral_frac']:.0%} of ${obp:,.0f} options buying power)"))
        p = (ctx.get("risk") or {}).get("p_finish_below_bl")
        out.append(_gate("assignment_odds", p is not None and p <= G["max_p_finish_itm"], f"option-implied P(finish below strike) {p:.1%}" if p is not None else "no implied density"))
        if any(p_["symbol"].startswith(und) for p_ in ledger.open_positions()):
            out.append(_gate("no_stacking", False, "a rule A position is already open"))
        else:
            out.append(_gate("no_stacking", True, "no rule A position open"))
    sent = [x for x in ledger.tickets() if x["id"] == t["id"] and (x.get("result") or {}).get("status") in ("sent", "filled", "accepted", "new")]
    out.append(_gate("not_already_sent", not sent, "first send" if not sent else "this ticket was already sent"))
    # information-only: they never block, but the skeptic has to read them
    evs = [e for e in ctx.get("events") or [] if e.get("when")]
    out.append(dict(name="scheduled_events", ok=True, kind="info",
                    detail="; ".join(f"{e['when'][:10]} {e['kind']} ({e['market']})" for e in evs) if evs else "no scheduled FOMC/CPI/payrolls/GDP event found inside the option's life"))
    xm = snapshot.load("cross_market")
    if xm is None:
        try:
            xm = snapshot.cross_market()
        except Exception as e:  # noqa: BLE001 - information only
            xm = dict(ladder=dict(reason=f"check failed: {str(e)[:80]}"))
    if xm and xm.get("compare"):
        c = xm["compare"]
        detail = (f"to the {c['close_time'][:10]} close: Kalshi 1-sd move {c['kalshi_move_pct']:.2f}% vs options {c['options_move_pct']:.2f}% "
                  f"(ratio {c['ratio']}): {c['read']}. Context only (C479/C481).")
    else:
        detail = "Kalshi S&P ladder not decodable now: " + ((xm or {}).get("ladder") or {}).get("reason", "not checked this run")
    out.append(dict(name="cross_market", ok=True, kind="info", detail=detail))
    blocking = [g for g in out if g.get("kind") != "info"]
    return dict(gates=out, passed=all(g["ok"] for g in blocking), quote=q, checked=ad.now_et().isoformat(timespec="seconds"))
