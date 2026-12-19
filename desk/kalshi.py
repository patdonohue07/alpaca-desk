"""Kalshi public market data (no account, no key): the S&P 500 close ladder (KXINX) and scheduled macro events.

Why it is here (research, not decoration):
- C479 T6a, after an independent audit: the KXINX ladder's implied move forecast next-day S&P 500 realized volatility
  better than the VIX (QLIKE 0.137 vs 0.292, Diebold-Mariano t 7.5, n 1,246 days). In a joint regression the ladder took
  weight 0.97 and the VIX -0.05. The ladder did NOT forecast direction in any of seven markets.
- C481: using a better volatility forecast to size a trend position lost money. So the desk shows the ladder as a second
  opinion on how big the next move is, next to the options market's own answer, and never trades on it.
- C474-C476: on FOMC, CPI and jobs days the S&P's reaction finished within about five minutes (no follow-through), so
  for a short put the risk is the gap itself. The event list tells the skeptic which gaps sit inside the option's life.

Decoder: the audited C479 v2 recipe (buckets with no bid carry zero mass; probit fit of P(S >= K) on log K; keep r2 > 0.95).
"""
import datetime as dt
import json
import math
import time
import urllib.parse
import urllib.request

import numpy as np
from scipy.stats import norm

from . import config
from .alpaca_data import ET

BASE = "https://api.elections.kalshi.com/trade-api/v2"
EVENT_SERIES = {"KXFEDDECISION": "FOMC decision", "KXCPI": "CPI (m/m)", "KXPAYROLLS": "Payrolls", "KXGDP": "GDP (q/q ann.)"}
HOURS_PER_YEAR = 8766.0


def _get(path, **q):
    url = BASE + path + ("?" + urllib.parse.urlencode(q) if q else "")
    err = ""
    for i in range(3):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": config.UA}), timeout=30).read())
        except Exception as e:  # noqa: BLE001
            err = str(e)[:160]
            time.sleep(1 + 2 * i)
    raise RuntimeError(f"Kalshi GET {path} failed: {err}")


def _px(m, side):
    v = m.get(f"yes_{side}_dollars")
    if v not in (None, ""):
        return float(v)
    c = m.get(f"yes_{side}")
    return float(c) / 100 if c not in (None, "") else 0.0


def _ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def fit(x, p):
    """Weighted probit regression of P(S >= K) on x = log K (C479 v2). Returns (mu, sd, r2, n) in log units, or None."""
    z = norm.ppf(p)
    w = norm.pdf(z) ** 2 / (p * (1 - p))
    b, a = np.polyfit(x, z, 1, w=np.sqrt(w))
    if b >= 0:
        return None
    sd = -1 / b
    mu = a * sd
    den = np.sum(w * (z - np.average(z, weights=w)) ** 2)
    r2 = 1 - np.sum(w * (z - a - b * x) ** 2) / den if den > 0 else float("nan")
    return float(mu), float(sd), float(r2), int(len(x))


def decode(markets):
    """Ladder markets of one event -> fit, or None. Buckets without a bid carry zero mass (the audit fix)."""
    bt = sorted([m for m in markets if m.get("strike_type") == "between" and m.get("floor_strike") is not None], key=lambda m: m["floor_strike"])
    gt = [m for m in markets if m.get("strike_type") == "greater"]
    ls = [m for m in markets if m.get("strike_type") == "less"]
    if len(bt) < 4:
        return dict(ok=False, mass=0.0, reason="fewer than 4 range buckets")
    mid = np.array([(_px(m, "bid") + _px(m, "ask")) / 2 if _px(m, "bid") > 0 else 0.0 for m in bt])
    top_hi = max(m.get("cap_strike") or m["floor_strike"] for m in bt)
    up = [m for m in gt if (m.get("floor_strike") or 0) >= top_hi - 0.02]
    top = (_px(up[0], "bid") + _px(up[0], "ask")) / 2 if up and _px(up[0], "bid") > 0 else 0.0
    bot = (_px(ls[0], "bid") + _px(ls[0], "ask")) / 2 if ls and _px(ls[0], "bid") > 0 else 0.0
    tot = mid.sum() + top + bot
    if not 0.85 <= tot <= 1.35:
        return dict(ok=False, mass=float(tot), reason=f"quoted mass {tot:.2f} outside 0.85-1.35 (thin book: {int((mid == 0).sum())} of {len(bt)} buckets have no bid)")
    P = (top + np.cumsum(mid[::-1])[::-1]) / tot            # P(S >= lower edge of bucket i)
    K = np.array([float(m["floor_strike"]) for m in bt])
    ok = (P >= 0.05) & (P <= 0.95) & (K > 0)
    if ok.sum() < 3:
        return dict(ok=False, mass=float(tot), reason="fewer than 3 usable strikes between 5% and 95%")
    f = fit(np.log(K[ok]), P[ok])
    if f is None or not f[2] > 0.95:
        return dict(ok=False, mass=float(tot), reason=f"fit rejected (r2 {f[2]:.3f} <= 0.95)" if f else "fit rejected (no downward slope)")
    return dict(ok=True, mu=f[0], sd=f[1], r2=f[2], n=f[3], mass=float(tot))


def _mock_ladder():
    close = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=20)).replace(microsecond=0)
    return dict(ok=True, series="KXINX", event="KXINX-MOCK", close_time=close.isoformat(), hours_left=20.0, center=6800.0, sd_log=0.0105,
                move_1sd_pct=1.05, sigma_annual=0.0105 / math.sqrt(20 / HOURS_PER_YEAR), r2=0.99, buckets=20, source="mock")


def ladder(series="KXINX"):
    """The nearest open S&P close ladder, decoded: center, 1-sigma move to the close (%), annualized sigma, fit quality."""
    if config.MOCK:
        return _mock_ladder()
    ms = _get("/markets", series_ticker=series, status="open", limit=1000).get("markets") or []
    now = dt.datetime.now(dt.timezone.utc)
    by = {}
    for m in ms:
        by.setdefault(m["event_ticker"], []).append(m)
    events = sorted(by, key=lambda e: _ts(by[e][0]["close_time"]))
    last = None
    for e in events:
        close = _ts(by[e][0]["close_time"])
        hours = (close - now).total_seconds() / 3600
        if hours <= 0.5:
            continue
        f = decode(by[e])
        book = [(float(m["floor_strike"]), _px(m, "bid"), _px(m, "ask")) for m in sorted(by[e], key=lambda m: m.get("floor_strike") or 0)
                if m.get("strike_type") == "between" and m.get("floor_strike") is not None]
        if not f.get("ok"):
            last = dict(ok=False, series=series, event=e, close_time=close.isoformat(), hours_left=round(hours, 2), reason=f["reason"],
                        mass=round(f["mass"], 3), book=book, source="Kalshi public API")
            continue
        return dict(ok=True, series=series, event=e, close_time=close.isoformat(), hours_left=round(hours, 2), center=round(math.exp(f["mu"]), 1),
                    sd_log=f["sd"], move_1sd_pct=round(100 * f["sd"], 3), sigma_annual=f["sd"] / math.sqrt(hours / HOURS_PER_YEAR),
                    r2=round(f["r2"], 4), mass=round(f["mass"], 3), buckets=len(by[e]), book=book, source="Kalshi public API")
    return last or dict(ok=False, series=series, reason="no open ladder", source="Kalshi public API")


def _ladder_median(markets):
    """Threshold ladders ("Above X"): the level where the market's P(above) crosses 50%."""
    pts = sorted(((float(m["floor_strike"]), (_px(m, "bid") + _px(m, "ask")) / 2) for m in markets
                  if m.get("floor_strike") is not None and _px(m, "ask") > 0), key=lambda t: t[0])
    for (k0, p0), (k1, p1) in zip(pts, pts[1:]):
        if p0 >= 0.5 >= p1 and p0 != p1:
            return k0 + (k1 - k0) * (p0 - 0.5) / (p0 - p1)
    return None


def _mock_events(until):
    base = dt.datetime.now(dt.timezone.utc)
    ev = [("Payrolls", 23, "median 60,000"), ("CPI (m/m)", 28, "median 0.2%"), ("FOMC decision", 42, "Hold 82%"), ("GDP (q/q ann.)", 43, "median 1.9%")]
    return [dict(series="MOCK", kind=k, event=f"MOCK-{i}", when=(base + dt.timedelta(days=d)).isoformat(), market=t, title=k)
            for i, (k, d, t) in enumerate(ev) if base + dt.timedelta(days=d) <= until]


def macro_events(until):
    """Scheduled FOMC / CPI / payrolls / GDP events from now until `until` (aware datetime), with the market's read of each."""
    if config.MOCK:
        return _mock_events(until)
    now = dt.datetime.now(dt.timezone.utc)
    out = []
    for series, kind in EVENT_SERIES.items():
        try:
            evs = _get("/events", series_ticker=series, status="open", limit=20).get("events") or []
        except RuntimeError:
            continue
        for e in evs:
            try:
                full = _get(f"/events/{e['event_ticker']}", with_nested_markets="true")
            except RuntimeError:
                continue
            ms = full.get("markets") or (full.get("event") or {}).get("markets") or []
            if not ms:
                continue
            when = _ts(e.get("strike_date")) or min(_ts(m["close_time"]) for m in ms) + dt.timedelta(minutes=1)
            if not now <= when <= until:
                continue
            if series == "KXFEDDECISION":
                best = max(ms, key=lambda m: (_px(m, "bid") + _px(m, "ask")) / 2)
                read = f"{best.get('yes_sub_title') or best.get('subtitle')} {100 * (_px(best, 'bid') + _px(best, 'ask')) / 2:.0f}%"
            else:
                med = _ladder_median(ms)
                unit = "%" if series != "KXPAYROLLS" else ""
                read = (f"median {med:,.0f}" if series == "KXPAYROLLS" else f"median {med:.2f}{unit}") if med is not None else "thin market"
            out.append(dict(series=series, kind=kind, event=e["event_ticker"], when=when.isoformat(), market=read, title=e.get("title")))
    return sorted(out, key=lambda x: x["when"])


def options_sigma(rows, S, exp, today):
    """ATM implied vol of one option expiry (median of strikes within 2% of spot), annualized."""
    iv = [float(x["iv"]) for x in rows if x["exp"] == exp and x.get("iv") and abs(x["K"] / S - 1) <= 0.02]
    return float(np.median(iv)) if iv else None


def compare(ladder_fit, rows, S, today):
    """Same question, two markets: how big is the move into the ladder's close? Options at the matching SPY expiry vs Kalshi."""
    if not ladder_fit or not ladder_fit.get("ok"):
        return None
    close_day = _ts(ladder_fit["close_time"]).astimezone(ET).date()
    exps = sorted({x["exp"] for x in rows if x["exp"] >= close_day})
    if not exps:
        return None
    exp = exps[0]
    iv = options_sigma(rows, S, exp, today)
    if not iv:
        return None
    hours = ladder_fit["hours_left"]
    opt_move = iv * math.sqrt(hours / HOURS_PER_YEAR) * 100
    ratio = ladder_fit["move_1sd_pct"] / opt_move if opt_move else None
    read = ("options price a bigger move than Kalshi" if ratio and ratio < 0.85 else
            "Kalshi prices a bigger move than options" if ratio and ratio > 1.15 else "the two markets agree")
    return dict(event=ladder_fit["event"], close_time=ladder_fit["close_time"], option_expiry=str(exp), hours=hours,
                kalshi_move_pct=ladder_fit["move_1sd_pct"], options_move_pct=round(opt_move, 3), options_iv=round(iv, 4),
                kalshi_sigma_annual=round(ladder_fit["sigma_annual"], 4), ratio=round(ratio, 3) if ratio else None, read=read,
                same_expiry=exp == close_day, r2=ladder_fit["r2"])
