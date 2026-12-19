"""C125 rule A as code: decide whether today calls for opening, closing or nothing, and if so write the ticket.

The language model never chooses the contract, the size or the price. It can only ask this module for today's decision.
"""
import datetime as dt

import numpy as np

from . import alpaca_data as ad
from . import analytics as an
from . import config, kalshi, ledger

R = config.RULE_A


def schedule(today):
    """(is_candidate_day, next_candidate_iso). Every 5th trading day from the anchor, on Alpaca's calendar."""
    days = ad.trading_days(R["anchor"], (today + dt.timedelta(days=40)).isoformat())
    seq = [d for d in days if d >= R["anchor"]]
    cand = [d for i, d in enumerate(seq) if i % R["cadence"] == 0]
    iso = today.isoformat()
    return iso in cand, next((d for d in cand if d > iso), None)


def trend_filter(today):
    closes = {d: c for d, c in ad.daily_closes(R["underlying"], 320).items() if d < today.isoformat()}  # completed sessions only
    ma = an.moving_average(closes, R["ma_days"])
    last_day, last = list(closes.items())[-1]
    return dict(last_close=round(last, 2), last_close_date=last_day, ma=round(ma, 2) if ma else None,
                above=bool(ma and last > ma), rv20=an.realized_vol(closes, 20), rv90=an.realized_vol(closes, 90))


def risk_view(rows, S, contract, today, r):
    """What the desk's analytics say about the short strike: implied density, Monte Carlo touch vs finish, delta."""
    exp, K = contract["exp"], contract["K"]
    dens = an.implied_density(rows, S, exp, today, r)
    days = (exp - today).days
    mc_iv = an.touch_vs_finish(S, K, days, float(contract["iv"]), r, config.MC_PATHS)
    pb = an.prob_below(dens, K) if dens else None
    chart = None
    if dens:
        i = np.linspace(0, len(dens["K"]) - 1, min(240, len(dens["K"]))).astype(int)
        chart = dict(K=dens["K"][i].round(3).tolist(), dens=dens["dens"][i].tolist(), logn=dens["logn"][i].tolist(), expiry=str(exp),
                     atm_iv=dens["atm_iv"], strike=K)
    out = dict(p_finish_below_bl=round(pb, 4) if pb is not None else None, abs_delta=round(abs(contract["delta"]), 4), density_chart=chart,
               mc_implied=dict(p_touch=round(mc_iv["p_touch"], 4), p_finish=round(mc_iv["p_finish"], 4), sigma=round(mc_iv["sigma"], 4),
                               median_max_drawdown=round(mc_iv["median_max_drawdown"], 4)))
    return out


def decide(demo=False):
    """Today's rule A decision. Returns dict(action=open|close|hold|none, reasons=[...], ticket=... or None)."""
    today = ad.now_et().date()
    reasons = []
    is_cand, nxt = schedule(today)
    S = ad.spot(R["underlying"])
    r = ad.risk_free()
    held = [p for p in ledger.open_positions() if p["symbol"].startswith(R["underlying"])]

    if held:  # exit check first: take profit at 50% of the credit, bought back at the ask
        p = held[0]
        q = ad.option_quote(p["symbol"])
        if not q or q["ask"] <= 0:
            return dict(action="hold", reasons=[f"open {p['symbol']}: no usable ask quote right now"], ticket=None)
        captured = (p["credit"] - q["ask"]) / p["credit"]
        if captured >= R["take_profit"]:
            order = dict(symbol=p["symbol"], side="buy", qty=str(p["qty"]), type="limit", limit_price=f"{q['ask']:.2f}",
                         time_in_force="day", position_intent="buy_to_close")
            t = ledger.new_ticket(R["id"], "close", order, dict(spot=S, credit=p["credit"], ask=q["ask"], bid=q["bid"], captured=round(captured, 3),
                                                              quote_time=q.get("quote_time"), opened_by=p["ticket"]), on_schedule=True)
            return dict(action="close", reasons=[f"{captured:.0%} of the {p['credit']:.2f} credit captured (rule: buy back at 50%)"], ticket=t)
        return dict(action="hold", reasons=[f"open {p['symbol']}: {captured:.0%} of credit captured, below the 50% take-profit; hold to expiry"], ticket=None)

    tf = trend_filter(today)
    if not is_cand:
        reasons.append(f"not a candidate day (every {R['cadence']}th trading day from {R['anchor']}); next is {nxt}")
    if not tf["above"]:
        reasons.append(f"SPY {tf['last_close']} is not above its {R['ma_days']}-day mean {tf['ma']}")
    if reasons and not demo:
        return dict(action="none", reasons=reasons, trend=tf, next_candidate=nxt, ticket=None)

    rows = ad.chain(R["underlying"], S, R["min_dte"], R["min_dte"] + 60, 0.35)
    exps = sorted({x["exp"] for x in rows if (x["exp"] - today).days >= R["min_dte"]})
    if not exps:
        return dict(action="none", reasons=reasons + ["no expiry at least 60 days out in the chain"], ticket=None)
    exp = exps[0]
    puts = [x for x in rows if x["exp"] == exp and x["cp"] == "P" and x.get("delta") is not None and x["bid"] > 0 and x["ask"] > x["bid"]]
    if not puts:
        return dict(action="none", reasons=reasons + [f"no quoted puts on {exp}"], ticket=None)
    c = min(puts, key=lambda x: abs(abs(x["delta"]) - R["target_delta"]))
    exp_rows = [x for x in rows if x["exp"] == exp]
    context = dict(underlying=R["underlying"], spot=S, strike=c["K"], expiry=exp.isoformat(), dte=(exp - today).days, bid=c["bid"], ask=c["ask"],
                   mid=round((c["bid"] + c["ask"]) / 2, 3), iv=c["iv"], delta=c["delta"], open_interest=c.get("oi"), quote_time=c.get("quote_time"),
                   credit_per_contract=round(c["bid"] * 100, 2), collateral=round(c["K"] * 100, 2), risk_free=r, trend=tf,
                   candidate_day=is_cand, next_candidate=nxt, risk=risk_view(exp_rows, S, c, today, r), rule=R)
    try:   # scheduled macro events inside the option's life, with Kalshi's read of each (research: C474-C476)
        context["events"] = kalshi.macro_events(dt.datetime.combine(exp, dt.time(21, 0), tzinfo=dt.timezone.utc))
    except Exception as e:  # noqa: BLE001 - informational; never blocks a ticket
        context["events"] = [dict(kind="unavailable", when="", market=str(e)[:120])]
    order = dict(symbol=c["sym"], side="sell", qty=str(R["qty"]), type="limit", limit_price=f"{c['bid']:.2f}", time_in_force="day",
                 position_intent="sell_to_open")
    t = ledger.new_ticket(R["id"], "open", order, context, on_schedule=not reasons, demo=bool(reasons))
    note = ["rule A conditions met"] if not reasons else ["DEMO ticket outside the rule: " + "; ".join(reasons)]
    return dict(action="open", reasons=note, ticket=t)
