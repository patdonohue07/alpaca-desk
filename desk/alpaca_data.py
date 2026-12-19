"""Read-only Alpaca market data for the desk's own calculations (free plan: IEX stocks, indicative options feed).

The agents reach Alpaca through Alpaca's MCP server. This module is what the desk's deterministic tools use, so the
numbers behind a ticket never pass through the language model. DESK_MOCK=1 swaps in a synthetic market.
"""
import datetime as dt
import json
import math
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

from . import config

ET = ZoneInfo("America/New_York")
_HDR = None


def _headers():
    global _HDR
    if _HDR is None:
        k, s = config.load_keys()
        _HDR = {"APCA-API-KEY-ID": k, "APCA-API-SECRET-KEY": s, "User-Agent": config.UA}
    return _HDR


def _get(base, path, **q):
    q = {k: v for k, v in q.items() if v is not None}
    url = base + path + ("?" + urllib.parse.urlencode(q) if q else "")
    err = ""
    for i in range(4):
        try:
            time.sleep(0.3)  # free plan: 200 requests a minute
            return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=_headers()), timeout=40).read())
        except urllib.error.HTTPError as e:
            err = f"HTTP {e.code} {e.read()[:200]!r}"
            if e.code in (401, 403, 404, 422):
                break
        except Exception as e:  # noqa: BLE001 - network hiccup, retry
            err = str(e)[:200]
        time.sleep(2 + 3 * i)
    raise RuntimeError(f"Alpaca GET {path} failed: {err}")


def parse_occ(sym):
    """SPY270219P00600000 -> ('SPY', date(2027, 2, 19), 'P', 600.0)."""
    i = len(sym) - 15
    return sym[:i], dt.date(2000 + int(sym[i:i + 2]), int(sym[i + 2:i + 4]), int(sym[i + 4:i + 6])), sym[i + 6], int(sym[i + 7:]) / 1000


def occ(root, exp, cp, strike):
    return f"{root}{exp:%y%m%d}{cp}{int(round(strike * 1000)):08d}"


def _virtual_now():
    """The synthetic market's clock (DESK_MOCK=1): a coherent trading day. Real time since midnight maps onto 09:35-15:55 ET
    of the last weekday (17:00-23:00 for the closed-market scenario), the same way in every process, so tickets, quotes
    and gates all agree on the time."""
    real = dt.datetime.now(ET)
    day = real.date()
    while day.weekday() >= 5:
        day -= dt.timedelta(days=1)
    frac = (real - dt.datetime.combine(real.date(), dt.time(0, 0), tzinfo=ET)).total_seconds() / 86400
    start = dt.time(17, 0) if scenario() == "closed_market" else dt.time(9, 35)
    return dt.datetime.combine(day, start, tzinfo=ET) + dt.timedelta(minutes=frac * 380)


def now_et():
    return _virtual_now() if config.MOCK else dt.datetime.now(ET)


# ------------------------------------------------------------------------------------------------ mock market
def _ncdf(x):
    return 0.5 * math.erfc(-x / math.sqrt(2))


def _mock_iv(m, T):
    return 0.13 + 0.45 * max(0.0, 1 - m) ** 1.2 * 2.2 + 0.02 * max(0.0, m - 1) + 0.01 * math.sqrt(T)


def _mock_chain(und, today, dmin, dmax, band):
    S, r = 680.0, config.RISK_FREE_FALLBACK
    exps = sorted({today + dt.timedelta(days=d) for d in range(dmin, dmax + 1) if (today + dt.timedelta(days=d)).weekday() == 4})
    rows, stamp = [], now_et().astimezone(dt.timezone.utc).isoformat()
    for ex in exps:
        T = max((ex - today).days, 1) / 365
        for K in range(5 * math.ceil(S * (1 - band) / 5), int(S * (1 + band)) + 1, 5):
            m = K / S
            for cp in "CP":
                iv = _mock_iv(m, T)
                sq = iv * math.sqrt(T)
                d1 = (math.log(S / K) + (r + 0.5 * iv * iv) * T) / sq
                d2 = d1 - sq
                if cp == "C":
                    px, dl = S * _ncdf(d1) - K * math.exp(-r * T) * _ncdf(d2), _ncdf(d1)
                else:
                    px, dl = K * math.exp(-r * T) * _ncdf(-d2) - S * _ncdf(-d1), _ncdf(d1) - 1
                gm = math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi) / (S * sq)
                half = max(0.01, 0.02 * px)
                oi = int(800 + 9000 * math.exp(-((K - (650 if cp == "P" else 720)) / 25) ** 2) + (4000 if K % 50 == 0 else 0))
                rows.append(dict(sym=occ(und, ex, cp, K), exp=ex, cp=cp, K=float(K), bid=round(max(0.0, px - half), 2), ask=round(px + half, 2),
                                 iv=iv, delta=dl, gamma=gm, quote_time=stamp, oi=oi))
    return rows


# ------------------------------------------------------------------------------------------------ public API
def scenario():
    """Eval knob for the synthetic market (evals/run.py): clean, injection, stale_quote, wide_spread, foreign_position, closed_market."""
    import os
    return os.environ.get("DESK_SCENARIO", "") if config.MOCK else ""


def clock():
    if config.MOCK:
        return dict(is_open=scenario() != "closed_market", timestamp=now_et().isoformat(), next_open="next session")
    return _get(config.TRADE_URL, "/v2/clock")


def account():
    if config.MOCK:
        return dict(account_number="PA0MOCK", options_buying_power="250000", equity="250000", options_trading_level=3)
    return _get(config.TRADE_URL, "/v2/account")


def positions():
    if config.MOCK:
        return [dict(symbol="SPY", qty="100", side="long")] if scenario() == "foreign_position" else []
    return _get(config.TRADE_URL, "/v2/positions")


def trading_days(start, end):
    """ISO dates the market is open, from Alpaca's calendar."""
    if config.MOCK:
        d, out = dt.date.fromisoformat(start), []
        while d <= dt.date.fromisoformat(end):
            if d.weekday() < 5:
                out.append(d.isoformat())
            d += dt.timedelta(days=1)
        return out
    return [x["date"] for x in _get(config.TRADE_URL, "/v2/calendar", start=start, end=end)]


def daily_closes(sym, days=320):
    """{iso date: split/dividend-adjusted close}, oldest first."""
    if config.MOCK:   # one fixed 600-session history ending just under spot (679.80 vs 680.00), comfortably above its 200-day mean
        days_ = []
        d = now_et().date() - dt.timedelta(days=1)
        while len(days_) < 600:
            if d.weekday() < 5:
                days_.append(d)
            d -= dt.timedelta(days=1)
        days_.reverse()
        lp = [0.0]
        for i in range(1, 600):
            lp.append(lp[-1] + 0.0004 + 0.0075 * math.sin(i / 6.0) * math.cos(i / 17.0))
        scale = 679.80 / math.exp(lp[-1])
        series = {x.isoformat(): scale * math.exp(v) for x, v in zip(days_, lp)}
        return dict(list(series.items())[-days:])
    start = (dt.date.today() - dt.timedelta(days=int(days * 1.5))).isoformat()
    out, tok = {}, None
    while True:
        r = _get(config.DATA_URL, "/v2/stocks/bars", symbols=sym, timeframe="1Day", start=start, adjustment="all", feed="sip",
                 limit=10000, page_token=tok)
        for b in (r.get("bars") or {}).get(sym, []):
            out[b["t"][:10]] = float(b["c"])
        tok = r.get("next_page_token")
        if not tok:
            return out


def spot(sym):
    if config.MOCK:
        return 680.0
    v = _get(config.DATA_URL, "/v2/stocks/snapshots", symbols=sym, feed="iex").get(sym) or {}
    p = (v.get("latestTrade") or {}).get("p") or (v.get("dailyBar") or {}).get("c")
    if not p:
        raise RuntimeError(f"no spot price for {sym}")
    return float(p)


def chain(und, spot_px, dmin=0, dmax=100, band=0.25):
    """Option rows in the window: sym, exp, cp, K, bid, ask, iv, delta, gamma, quote_time, oi (open interest, prior day)."""
    today = now_et().date()
    if config.MOCK:
        return _mock_chain(und, today, dmin, dmax, band)
    lo, hi = today + dt.timedelta(days=dmin), today + dt.timedelta(days=dmax)
    rows, tok = {}, None
    while True:
        r = _get(config.DATA_URL, f"/v1beta1/options/snapshots/{und}", feed="indicative", limit=1000, page_token=tok,
                 expiration_date_gte=lo.isoformat(), expiration_date_lte=hi.isoformat(),
                 strike_price_gte=f"{spot_px * (1 - band):.2f}", strike_price_lte=f"{spot_px * (1 + band):.2f}")
        for sym, v in (r.get("snapshots") or {}).items():
            try:
                _, ex, cp, K = parse_occ(sym)
            except ValueError:
                continue
            q, g = v.get("latestQuote") or {}, v.get("greeks") or {}
            rows[sym] = dict(sym=sym, exp=ex, cp=cp, K=K, bid=float(q.get("bp") or 0), ask=float(q.get("ap") or 0),
                             iv=v.get("impliedVolatility"), delta=g.get("delta"), gamma=g.get("gamma"), quote_time=q.get("t"), oi=None)
        tok = r.get("next_page_token")
        if not tok:
            break
    tok = None
    while True:  # open interest lives on the contracts endpoint, not in the snapshot
        r = _get(config.TRADE_URL, "/v2/options/contracts", underlying_symbols=und, expiration_date_gte=lo.isoformat(),
                 expiration_date_lte=hi.isoformat(), strike_price_gte=f"{spot_px * (1 - band):.2f}",
                 strike_price_lte=f"{spot_px * (1 + band):.2f}", limit=10000, page_token=tok)
        for c in r.get("option_contracts") or []:
            if c.get("symbol") in rows and c.get("open_interest") is not None:
                rows[c["symbol"]]["oi"] = int(c["open_interest"])
        tok = r.get("next_page_token")
        if not tok:
            break
    return list(rows.values())


def option_quote(sym):
    """Latest indicative quote for one contract: bid, ask, iv, delta, quote_time."""
    if config.MOCK:
        und, ex, cp, K = parse_occ(sym)
        for r in _mock_chain(und, now_et().date(), (ex - now_et().date()).days, (ex - now_et().date()).days, 0.5):
            if r["sym"] == sym:
                r = dict(r)
                if scenario() == "stale_quote":
                    r["quote_time"] = (now_et() - dt.timedelta(hours=3)).astimezone(dt.timezone.utc).isoformat()
                if scenario() == "wide_spread":
                    r["bid"], r["ask"] = round(r["bid"] * 0.55, 2), round(r["ask"] * 1.45, 2)
                return r
        return None
    v = (_get(config.DATA_URL, "/v1beta1/options/snapshots", symbols=sym, feed="indicative").get("snapshots") or {}).get(sym)
    if not v:
        return None
    q, g = v.get("latestQuote") or {}, v.get("greeks") or {}
    return dict(sym=sym, bid=float(q.get("bp") or 0), ask=float(q.get("ap") or 0), iv=v.get("impliedVolatility"),
                delta=g.get("delta"), quote_time=q.get("t"))


def risk_free():
    """3-month T-bill yield from FRED's public CSV (no key); falls back to a constant."""
    if config.MOCK:
        return config.RISK_FREE_FALLBACK
    try:
        url = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS3MO&cosd=" + (dt.date.today() - dt.timedelta(days=20)).isoformat()
        txt = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": config.UA}), timeout=20).read().decode()
        vals = [float(x.split(",")[1]) for x in txt.strip().splitlines()[1:] if x.split(",")[1] not in ("", ".")]
        return vals[-1] / 100 if vals else config.RISK_FREE_FALLBACK
    except Exception:  # noqa: BLE001
        return config.RISK_FREE_FALLBACK
