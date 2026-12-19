"""One market snapshot per run, shared by the agents' tools and the terminal: positioning, the cross-market check, the event
calendar and the research record. Each piece is saved as JSON in the run folder, with the arrays the charts need."""
import datetime as dt
import json
import os

import numpy as np

from . import alpaca_data as ad
from . import analytics as an
from . import config, kalshi, research


def run_dir():
    p = config.STATE / "runs" / os.environ.get("DESK_RUN_ID", "adhoc")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _save(name, obj):
    (run_dir() / f"{name}.json").write_text(json.dumps(obj, default=str))
    return obj


def load(name, rd=None):
    p = (rd or run_dir()) / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None


def _thin(x, y, n=240):
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) <= n:
        return x.round(4).tolist(), y.tolist()
    i = np.linspace(0, len(x) - 1, n).astype(int)
    return x[i].round(4).tolist(), y[i].tolist()


def positioning(symbol="SPY"):
    """Walls, dealer gamma and flip, term structure and shape, 25-delta skew, implied 30-day distribution, realized vol,
    Monte Carlo touch vs finish for the nearest walls. Returns (summary for the agents, chart data for the terminal)."""
    today = ad.now_et().date()
    S = ad.spot(symbol)
    r = ad.risk_free()
    rows = ad.chain(symbol, S, 0, config.POSITIONING["max_days"], config.POSITIONING["strike_band"])
    if not rows:
        return _save("positioning", dict(error=f"no option chain for {symbol}"))
    w = an.walls(rows, S)
    g = an.gex(rows, S, today, r)
    term = an.term_structure(rows, S, today)
    exps = sorted({x["exp"] for x in rows if (x["exp"] - today).days >= 7})
    e30 = min(exps, key=lambda e: abs((e - today).days - 30)) if exps else None
    dens = an.implied_density(rows, S, e30, today, r) if e30 else None
    closes = ad.daily_closes(symbol, 260)
    dist = None
    if dens:
        pd5, pu5 = an.prob_below(dens, S * 0.95), an.prob_below(dens, S * 1.05)
        dist = dict(expiry=str(e30), days=(e30 - today).days, atm_iv=round(dens["atm_iv"], 4), median=round(dens["median"], 2) if dens["median"] else None,
                    p_down_5pct=round(pd5, 4) if pd5 is not None else None, p_up_5pct=round(1 - pu5, 4) if pu5 is not None else None,
                    strike_range=dens["k_range"])
    mc = {}
    if e30 and term:
        iv30 = min(term, key=lambda t: abs(t[1] - 30))[2]
        for lab, lvl in (("put wall", (w["put_walls"] or [None])[0]), ("call wall", (w["call_walls"] or [None])[0])):
            if lvl:
                res = an.touch_vs_finish(S, lvl, (e30 - today).days, iv30, r, config.MC_PATHS)
                mc[f"{lab} {lvl:g}"] = dict(level=lvl, p_touch=round(res["p_touch"], 4), p_finish=round(res["p_finish"], 4))
    quotes = sorted({x["quote_time"][:16] for x in rows if x.get("quote_time")})
    ma200 = an.moving_average({d: c for d, c in closes.items() if d < today.isoformat()}, 200)
    last_close = [c for d, c in closes.items() if d < today.isoformat()][-1]
    summary = dict(symbol=symbol, spot=S, as_of=ad.now_et().isoformat(timespec="minutes"), contracts=len(rows), latest_quote=quotes[-1:] if quotes else [],
                   walls=dict(calls_above=w["call_walls"], puts_below=w["put_walls"]),
                   dealer_gamma=dict(total_bn_per_1pct=round(g["total"] / 1e9, 3), regime=g["regime"],
                                     flip_price=round(g["flip_price"], 2) if g["flip_price"] else None, flip_cumulative_strike=g["flip_cum"],
                                     caveat="sign assumes dealers are long calls and short puts") if g else None,
                   term_structure=[dict(expiry=str(e), days=d, iv=round(v, 4)) for e, d, v in term[:14]], term_shape=an.term_shape(term),
                   skew_25d_30d=round(an.skew_25d(rows, e30), 4) if e30 and an.skew_25d(rows, e30) is not None else None, implied_30d=dist,
                   realized_vol=dict(rv20=an.realized_vol(closes, 20), rv90=an.realized_vol(closes, 90)),
                   trend=dict(last_close=round(last_close, 2), ma200=round(ma200, 2) if ma200 else None, above=bool(ma200 and last_close > ma200)),
                   monte_carlo_30d=mc, data="Alpaca indicative options feed (free plan); open interest from the prior session")
    chart = dict(spot=S, call_oi={str(k): v for k, v in w["call_oi"].items()}, put_oi={str(k): v for k, v in w["put_oi"].items()},
                 gex={str(k): v for k, v in (g["by_strike"] if g else {}).items()}, profile=g["profile"] if g else None,
                 flip=g["flip_price"] if g else None, term=[(str(e), d, v) for e, d, v in term],
                 closes=list(closes.items())[-260:])
    if dens:
        kx, dy = _thin(dens["K"], dens["dens"])
        _, ly = _thin(dens["K"], dens["logn"])
        chart["density"] = dict(K=kx, dens=dy, logn=ly, expiry=str(e30), atm_iv=dens["atm_iv"])
    _save("positioning_chart", chart)
    _save("_chain_meta", dict(expiries=[str(e) for e in sorted({x["exp"] for x in rows})][:40]))
    return _save("positioning", summary), rows


def cross_market(rows=None, symbol="SPY"):
    """Kalshi S&P close ladder vs the options market for the same close. Research basis in desk.research.XMKT_FACTS."""
    L = kalshi.ladder()
    out = dict(ladder=L, compare=None, research=research.XMKT_FACTS)
    if L and L.get("ok"):
        today = ad.now_et().date()
        S = ad.spot(symbol)
        if rows is None:
            rows = ad.chain(symbol, S, 0, 10, 0.05)
        out["compare"] = kalshi.compare(L, rows, S, today)
        if not config.MOCK:
            from . import xmkt_score
            xmkt_score.record(out["compare"], S)
    return _save("cross_market", out)


def events(until=None):
    """Scheduled FOMC / CPI / payrolls / GDP events from Kalshi, up to `until` (default 70 days)."""
    until = until or dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=70)
    try:
        evs = kalshi.macro_events(until)
        err = None
    except Exception as e:  # noqa: BLE001
        evs, err = [], str(e)[:200]
    return _save("events", dict(until=until.isoformat(), events=evs, error=err, research=research.EVENT_FACTS))


def research_record():
    return _save("research", research.summary())
