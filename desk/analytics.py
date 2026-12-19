"""Options positioning analytics, ported from the Bloomberg research stack (stackv2.py / stackplus.py) to Alpaca data.

Inputs are plain option rows (see alpaca_data.chain). Pure functions, no I/O: tests/test_analytics.py checks them
against closed-form answers on synthetic Black-Scholes chains.
"""
import datetime as dt
import math

import numpy as np
from scipy.stats import norm


def years(exp, today):
    return max((exp - today).days, 0) / 365.0


def bs_price(cp, S, K, T, r, sig):
    S, K, T, sig = map(np.asarray, (S, K, T, sig))
    sq = sig * np.sqrt(T)
    d1 = (np.log(S / K) + (r + 0.5 * sig ** 2) * T) / sq
    d2 = d1 - sq
    call = S * norm.cdf(d1) - K * np.exp(-r * T) * norm.cdf(d2)
    return call if cp == "C" else call - S + K * np.exp(-r * T)


def bs_gamma(S, K, T, r, sig):
    S, K, T, sig = map(np.asarray, (S, K, T, sig))
    sq = sig * np.sqrt(T)
    d1 = (np.log(S / K) + (r + 0.5 * sig ** 2) * T) / sq
    return norm.pdf(d1) / (S * sq)


def bs_delta(cp, S, K, T, r, sig):
    sq = sig * math.sqrt(T)
    d1 = (math.log(S / K) + (r + 0.5 * sig ** 2) * T) / sq
    return norm.cdf(d1) if cp == "C" else norm.cdf(d1) - 1


def mid(row):
    b, a = row.get("bid") or 0.0, row.get("ask") or 0.0
    return (a + b) / 2 if a > 0 and b > 0 else None


# ------------------------------------------------------------------------------------------------ walls
def walls(rows, S, n=3):
    """Open interest by strike (all expiries in the window); the n largest call strikes above spot and put strikes below."""
    calls, puts = {}, {}
    for r in rows:
        if r.get("oi"):
            (calls if r["cp"] == "C" else puts)[r["K"]] = (calls if r["cp"] == "C" else puts).get(r["K"], 0) + r["oi"]
    cw = sorted([k for k in calls if k >= S], key=lambda k: -calls[k])[:n]
    pw = sorted([k for k in puts if k <= S], key=lambda k: -puts[k])[:n]
    return dict(call_oi=dict(sorted(calls.items())), put_oi=dict(sorted(puts.items())), call_walls=sorted(cw), put_walls=sorted(pw, reverse=True))


# ------------------------------------------------------------------------------------------------ dealer gamma
def gex(rows, S, today, r=0.04, grid=(0.85, 1.15, 121)):
    """Estimated dealer gamma exposure ($ per 1% move), assuming dealers are long calls and short puts (the usual public
    convention; it is an assumption, not observed positioning).

    flip_cum   : the stackv2 definition - strike nearest spot where the cumulative by-strike GEX changes sign.
    flip_price : the price at which total GEX, re-priced at that hypothetical spot, crosses zero (closest to spot).
    """
    d = [x for x in rows if x.get("oi") and x.get("iv") and x["exp"] > today]
    if not d:
        return None
    K = np.array([x["K"] for x in d])
    T = np.array([years(x["exp"], today) for x in d])
    iv = np.array([float(x["iv"]) for x in d])
    oi = np.array([x["oi"] for x in d], dtype=float)
    sign = np.array([1.0 if x["cp"] == "C" else -1.0 for x in d])
    g_feed = np.array([x["gamma"] if x.get("gamma") is not None else np.nan for x in d], dtype=float)
    g = np.where(np.isfinite(g_feed), g_feed, bs_gamma(S, K, T, r, iv))
    per = sign * g * oi * 100 * S ** 2 * 0.01
    by_strike = {}
    for k, v in zip(K, per):
        by_strike[float(k)] = by_strike.get(float(k), 0.0) + float(v)
    ks = sorted(by_strike)
    cum, flip_cum, run = [], None, 0.0
    for k in ks:
        run += by_strike[k]
        cum.append(run)
    for i in range(1, len(ks)):
        if np.sign(cum[i]) != np.sign(cum[i - 1]) and (flip_cum is None or abs(ks[i] - S) < abs(flip_cum - S)):
            flip_cum = ks[i]
    lo, hi, n = grid
    xs = np.linspace(S * lo, S * hi, n)
    prof = np.array([(sign * bs_gamma(x, K, T, r, iv) * oi * 100 * x ** 2 * 0.01).sum() for x in xs])
    flips = [xs[i - 1] + (xs[i] - xs[i - 1]) * prof[i - 1] / (prof[i - 1] - prof[i]) for i in range(1, n) if np.sign(prof[i]) != np.sign(prof[i - 1])]
    flip_price = float(min(flips, key=lambda f: abs(f - S))) if flips else None
    return dict(by_strike=by_strike, total=float(per.sum()), flip_cum=flip_cum, flip_price=flip_price,
                profile=dict(x=xs.tolist(), gex=prof.tolist()), regime="positive gamma" if per.sum() > 0 else "negative gamma")


# ------------------------------------------------------------------------------------------------ volatility surface
def term_structure(rows, S, today):
    """Median IV of strikes within 5% of spot, per expiry: [(expiry, days, iv)]."""
    by = {}
    for x in rows:
        if x.get("iv") and 0.95 * S <= x["K"] <= 1.05 * S and x["exp"] > today:
            by.setdefault(x["exp"], []).append(float(x["iv"]))
    return [(e, (e - today).days, float(np.median(v))) for e, v in sorted(by.items())]


def term_shape(term):
    """stackv2's labels: humped (event premium mid-curve), upward, or inverted."""
    if len(term) <= 1:
        return ""
    ivs = [t[2] for t in term]
    i = int(np.argmax(ivs))
    if len(term) > 2 and i not in (0, len(term) - 1):
        return f"humped (event premium at {term[i][0]})"
    return "upward" if ivs[-1] > ivs[0] else "inverted"


def skew_25d(rows, exp):
    """25-delta risk reversal proxy: IV(put nearest -0.25 delta) - IV(call nearest +0.25 delta)."""
    d = [x for x in rows if x["exp"] == exp and x.get("iv") and x.get("delta") is not None]
    puts, calls = [x for x in d if x["cp"] == "P"], [x for x in d if x["cp"] == "C"]
    if not puts or not calls:
        return None
    p = min(puts, key=lambda x: abs(x["delta"] + 0.25))
    c = min(calls, key=lambda x: abs(x["delta"] - 0.25))
    return float(p["iv"] - c["iv"])


# ------------------------------------------------------------------------------------------------ implied distribution
def implied_density(rows, S, exp, today, r=0.04, deg=3):
    """Breeden-Litzenberger, as in stackv2.implied_density: fit the OTM smile in log-moneyness (quadratic when <= 45 days),
    price calls on a fine strike grid, and read the distribution off the call curve:
        P(S_T < K) = 1 + e^{rT} dC/dK,   density = e^{rT} d2C/dK2.
    Only inside the quoted strike range: no extrapolated wings. Mass outside the range shows up as cdf[0] and 1 - cdf[-1]."""
    d = [x for x in rows if x["exp"] == exp and x.get("iv") and ((x["cp"] == "P" and x["K"] < S) or (x["cp"] == "C" and x["K"] >= S))]
    smile = {}
    for x in d:
        smile.setdefault(x["K"], []).append(float(x["iv"]))
    ks = np.array(sorted(smile))
    ivs = np.array([np.median(smile[k]) for k in ks])
    T = years(exp, today)
    if len(ks) < 5 or T <= 0:
        return None
    deg = min(deg if T > 45 / 365 else 2, len(ks) - 2)
    xk = np.log(ks / S)
    coef = np.polyfit(xk, ivs, deg)
    K = np.linspace(ks.min(), ks.max(), 2500)
    iv_K = np.clip(np.polyval(coef, np.log(K / S)), 0.03, 2.5)
    C = bs_price("C", S, K, T, r, iv_K)
    dC = np.gradient(C, K)
    cdf = np.maximum.accumulate(np.clip(1 + np.exp(r * T) * dC, 0.0, 1.0))
    dens = np.clip(np.exp(r * T) * np.gradient(dC, K), 0, None)
    atm = ivs[(ks > S * 0.95) & (ks < S * 1.05)]
    s_atm = float(np.median(atm)) if len(atm) else float(np.median(ivs))
    mu, st = math.log(S) + (r - 0.5 * s_atm ** 2) * T, s_atm * math.sqrt(T)
    logn = norm.pdf(np.log(K), mu, st) / K
    med = float(np.interp(0.5, cdf, K)) if cdf[0] < 0.5 < cdf[-1] else None
    return dict(K=K, dens=dens, cdf=cdf, logn=logn, T=T, atm_iv=s_atm, n_strikes=len(ks), expiry=exp, median=med,
                mass_below_range=float(cdf[0]), mass_above_range=float(1 - cdf[-1]), k_range=(float(ks.min()), float(ks.max())))


def prob_below(dens, level):
    """Risk-neutral P(S_T < level) from an implied_density result; None outside the quoted strike range."""
    if not dens or not dens["k_range"][0] <= level <= dens["k_range"][1]:
        return None
    return float(np.interp(level, dens["K"], dens["cdf"]))


# ------------------------------------------------------------------------------------------------ Monte Carlo
def touch_vs_finish(S, level, days, sigma, r=0.04, paths=20_000, seed=7):
    """GBM at volatility sigma, daily steps (stackplus.montecarlo): P(touch level before expiry) and P(finish beyond it).
    For a level below spot, 'beyond' means below."""
    steps = max(int(days), 1)
    rng = np.random.default_rng(seed)
    dt_ = 1 / 365
    z = rng.standard_normal((paths, steps))
    logp = np.log(S) + np.cumsum((r - 0.5 * sigma ** 2) * dt_ + sigma * math.sqrt(dt_) * z, axis=1)
    below = level < S
    if below:
        touch = (logp.min(axis=1) <= math.log(level)).mean()
        finish = (logp[:, -1] <= math.log(level)).mean()
    else:
        touch = (logp.max(axis=1) >= math.log(level)).mean()
        finish = (logp[:, -1] >= math.log(level)).mean()
    peak = np.maximum.accumulate(np.concatenate([np.full((paths, 1), math.log(S)), logp], axis=1), axis=1)[:, 1:]
    dd = np.exp(logp - peak) - 1
    return dict(p_touch=float(touch), p_finish=float(finish), sigma=sigma, days=steps, paths=paths,
                median_max_drawdown=float(np.median(dd.min(axis=1))), worst5_drawdown=float(np.percentile(dd.min(axis=1), 5)))


# ------------------------------------------------------------------------------------------------ prices
def realized_vol(closes, n):
    c = np.array(list(closes.values()) if isinstance(closes, dict) else closes, dtype=float)
    if len(c) < n + 1:
        return None
    lr = np.diff(np.log(c[-(n + 1):]))
    return float(lr.std(ddof=1) * math.sqrt(252))


def moving_average(closes, n):
    c = list(closes.values()) if isinstance(closes, dict) else list(closes)
    return float(np.mean(c[-n:])) if len(c) >= n else None


def iso(d):
    return d.isoformat() if isinstance(d, (dt.date, dt.datetime)) else d
