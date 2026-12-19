"""Analytics against closed-form answers on synthetic Black-Scholes chains."""
import datetime as dt
import math

import numpy as np
from scipy.stats import norm

from desk import analytics as an

TODAY = dt.date(2027, 1, 4)
S, R = 100.0, 0.03


def chain(iv_fn, days=(30, 60, 90), oi_fn=lambda cp, K: 1000):
    rows = []
    for d in days:
        exp = TODAY + dt.timedelta(days=d)
        T = d / 365
        for K in np.arange(60, 141, 1.0):
            for cp in "CP":
                iv = iv_fn(K / S)
                px = float(an.bs_price(cp, S, K, T, R, iv))
                rows.append(dict(sym=f"X{cp}{K}", exp=exp, cp=cp, K=float(K), bid=px * 0.99, ask=px * 1.01, iv=iv,
                                 delta=an.bs_delta(cp, S, K, T, R, iv), gamma=None, oi=oi_fn(cp, K)))
    return rows


def test_density_flat_vol_matches_lognormal():
    rows = chain(lambda m: 0.20)
    exp = TODAY + dt.timedelta(days=60)
    d = an.implied_density(rows, S, exp, TODAY, R)
    T = 60 / 365
    assert d["mass_below_range"] < 0.01 and d["mass_above_range"] < 0.01
    assert abs(np.trapezoid(d["dens"], d["K"]) - 1) < 0.02
    assert abs(d["median"] - S * math.exp((R - 0.02) * T)) / S < 0.005
    for K in (85, 95, 105):
        d2 = (math.log(S / K) + (R - 0.02) * T) / (0.2 * math.sqrt(T))
        assert abs(an.prob_below(d, K) - norm.cdf(-d2)) < 0.02


def test_skew_shows_up_in_density_and_risk_reversal():
    skewed = chain(lambda m: 0.20 + 0.5 * max(0.0, 1 - m))
    flat = chain(lambda m: 0.20)
    exp = TODAY + dt.timedelta(days=60)
    assert abs(an.skew_25d(flat, exp)) < 1e-9
    assert an.skew_25d(skewed, exp) > 0.02
    assert an.prob_below(an.implied_density(skewed, S, exp, TODAY, R), 85) > an.prob_below(an.implied_density(flat, S, exp, TODAY, R), 85)


def test_touch_is_about_twice_finish_without_drift():
    res = an.touch_vs_finish(100, 90, 60, 0.25, r=0.0, paths=40_000, seed=1)
    ratio = res["p_touch"] / res["p_finish"]
    assert 1.6 < ratio < 2.1          # reflection principle gives 2; daily monitoring misses some touches
    assert res["worst5_drawdown"] < res["median_max_drawdown"] <= 0
    assert -0.15 < res["median_max_drawdown"] < -0.02   # 60 days at 25% vol: a typical peak-to-trough of a few percent


def test_gex_sign_and_flip():
    calls_only = chain(lambda m: 0.2, oi_fn=lambda cp, K: 1000 if cp == "C" else 0)
    g = an.gex(calls_only, S, TODAY, R)
    assert g["total"] > 0 and g["flip_price"] is None
    heavy_puts = chain(lambda m: 0.2, oi_fn=lambda cp, K: (3000 if K < 95 else 100) if cp == "P" else (3000 if K > 105 else 100))
    g2 = an.gex(heavy_puts, S, TODAY, R)
    assert g2["flip_price"] is not None and 85 < g2["flip_price"] < 115


def test_walls_and_term_structure():
    rows = chain(lambda m: 0.2, oi_fn=lambda cp, K: 9000 if (cp, K) in (("C", 110.0), ("P", 90.0)) else 100)
    w = an.walls(rows, S)
    assert w["call_walls"][0] == 110.0 or 110.0 in w["call_walls"]
    assert 90.0 in w["put_walls"]
    term = an.term_structure(rows, S, TODAY)
    assert [t[1] for t in term] == [30, 60, 90] and all(abs(t[2] - 0.2) < 1e-9 for t in term)
