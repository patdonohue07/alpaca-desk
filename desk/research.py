"""Where the desk's rule and checks come from: the C-series research program (Sept-Dec 2026), summarized.

Everything here is a summary of my own preregistered tests; numbers are copied from their reports. No third-party data is
included. If the paper-strategies forward logger is on this machine, the C125 forward-test status is read live from it.
"""
import os
import subprocess

LEDGER = dict(
    as_of="2026-12-13",
    catalogued=458, failed=262, passed=31, inconclusive=15, info=23, unlabeled=127,
    areas={"prediction markets": 86, "crypto": 74, "rates & bonds": 67, "prop-firm books": 54, "options": 37, "equities": 31,
           "macro events": 4, "other": 105},
    by_area={"prediction markets": {"FAIL": 54, "PASS": 2, "INCONCLUSIVE": 3, "INFO": 6, "UNLABELED": 21},
             "crypto": {"FAIL": 59, "PASS": 2, "INCONCLUSIVE": 5, "INFO": 1, "UNLABELED": 7},
             "rates & bonds": {"FAIL": 40, "PASS": 17, "INCONCLUSIVE": 3, "INFO": 5, "UNLABELED": 2},
             "prop-firm books": {"FAIL": 13, "PASS": 2, "INFO": 1, "UNLABELED": 38},
             "options": {"FAIL": 24, "PASS": 2, "INCONCLUSIVE": 1, "INFO": 5, "UNLABELED": 5},
             "equities": {"FAIL": 21, "PASS": 2, "INCONCLUSIVE": 3, "INFO": 1, "UNLABELED": 4},
             "macro events": {"FAIL": 4},
             "other": {"FAIL": 47, "PASS": 4, "INFO": 4, "UNLABELED": 50}},
    note="Grouped by keyword from the lab's test catalog. Most of the 31 passes later failed a forward test or an audit.",
)

FUNNEL = [
    ("Variants searched, 20 families (2012-19)", 105_765),
    ("Eligible (30+ trades, 12+ months)", 75_429),
    ("Benjamini-Hochberg q 0.10, beats its always-on twin", 1_880),
    ("Survives placebo (shuffled dates)", 253),
    ("Validation 2020-01 to 2023-06", 66),
    ("Holdout 2023-07 to 2026-08, run once", 28),
    ("Still positive at 2x costs and a 1-day late entry", 11),
    ("t >= 2 under both stresses", 4),
]

RULE_A = dict(
    id="F20_02442", name="SPX 10-delta put, 60 DTE, only above the 200-day mean, every 5th day, take profit at 50%",
    evidence=[("Search 2012-19", "108", "+32 bp", "extended t 13.8"),
              ("Validation 2020-23", "42", "+47 bp", "extended t 14.1; no losing trade; sat out the 2020 crash"),
              ("Holdout 2023-26 (run once)", "43", "+27 bp", "t 14.6; every trade a winner"),
              ("Costs doubled", "43", "+25 bp", "t 13.9"),
              ("Entry one day late", "43", "+29 bp", "t 13.2")],
    caveats=["Option prices in the search were modeled (Black-Scholes on the 30-day implied smile), not traded quotes.",
             "A 10-delta put write wins small and often; 43 winners in a bull market say little about a crash. The 200-day "
             "filter is what kept it out of 2020.",
             "Rough scale: ~14 trades a year x 27 bp is about 3.8% a year on fully cash-secured notional, plus T-bill interest.",
             "An independent audit (Dec 14) re-ran the selection arithmetic and agreed; it could not verify historical fills."],
)

ENGINE_FIXES = ["Theta counted calendar days, giving short-vol strategies free weekend decay; switched to trading-day time.",
                "A fixed $/share commission on split-adjusted prices (NVDA near $3 in 2012) overcharged; switched to 0.65 bp of price.",
                "Short-dated options across earnings were priced at a flat 30-day vol (fake +90 bp straddles); each stock's own "
                "earnings jump variance is now added to options that span the release."]

DID_NOT_WORK = ["Buying calls after a 1% drop (the idea that started C125): search t <= 1.6.",
                "Cross-market signals (credit, rates and FX, CFTC positioning, crypto, Kalshi, supply-chain lead-lag, dispersion): "
                "none reached the strong tier.",
                "Model vs implied probability: three holdout-robust put flies died with a one-day entry lag; the signal decays overnight.",
                "Event vol, vol spikes, skew and trend rules: nothing robust."]

METHOD = ["Every test is preregistered and its plan hashed before the data is opened.",
          "Holdouts are run once; nothing is retuned after a result.",
          "Multiple testing: Benjamini-Hochberg across the whole family, plus placebo runs on shuffled dates.",
          "Best-of-N random null: the best strategy has to beat the best of N random strategies, not zero.",
          "Revisable data (macro releases, Zillow) is re-tested on archived vintages.",
          "Forward tests: killed on day 14 if the mean is at or below zero, decided on day 21, never extended.",
          "Independent audits; when they find a bug, it is fixed, disclosed and the result re-run."]

# Selected results, in my words. Mostly failures: they are the reason the desk is built to refuse trades.
KILLS = [
    ("C452", "Kalshi 15-minute BTC latency bot", "-3.3c a contract, t -4.06 over 515 trades; even zero latency loses (Kalshi lags BTC by under a second)."),
    ("C456", "Buying Kalshi 'favorites' at 90-99c", "the cheap asks were empty books (-47c, t -7.96); real favorites (bid >= 85c) only break even."),
    ("C466", "Public-data models for Kalshi gas and TSA markets", "lose to the market (gas -7.4c, t -19.6; market Brier 0.091 vs model 0.130)."),
    ("C471", "Weather-forecast (NBM) model vs Kalshi temperatures", "-2.7c, t -14 across 113,000 markets: weather traders beat public forecasts."),
    ("C476", "Following through on macro-release surprises", "7 release types, SPY +0.8 bp, t 0.3: reactions finish in about five minutes."),
    ("C477", "Random forest on 274 macro events", "walk-forward 2024-26: SPY -4.5 bp, t -4.3, worse than shuffled labels."),
    ("C478", "Simulated 0DTE options around FOMC", "+307% was an artifact: the simulated options were too cheap on both sides."),
    ("C480", "Stacking 13 index sleeves and 21 crypto families", "every edge vanished under a selection-adjusted null."),
    ("C485", "Backing skilled traders (3,232 vaults)", "luck-adjusted records do rank later results (t 3.1), but the top fifth still loses."),
    ("C237", "Fading new Kalshi listings", "-3.0c, t -7.7 over 14,666 trades: opening prices are calibrated."),
    ("C457", "Truth Social post-count model (a research PASS, +4.8c, t 3.28)", "below zero in its forward test (-0.70c over 78 settled by Dec 16): fails the day-14 kill rule."),
]

EVENT_FACTS = ["C475/C476: the S&P's reaction to CPI, jobs and claims releases finished within about five minutes, with no follow-through.",
               "C474: after a fully priced-in FOMC hold, the post-press-conference move tended to fade (-14.5 bp, t -3): a lead, not a rule."]

XMKT_FACTS = ["C479 T6a (after audit): the Kalshi S&P close ladder forecast next-day realized volatility better than the VIX "
              "(QLIKE 0.137 vs 0.292, DM t 7.5, n 1,246); in a joint regression the ladder took weight 0.97, the VIX -0.05.",
              "C479 T6b: the ladders did not forecast direction in any of seven markets.",
              "C481: sizing a trend position with a better vol forecast lost money. The desk shows the ladder as a second opinion; "
              "it never trades on it."]


def forward_status(repo=os.path.expanduser("~/code/paper-strategies")):
    """C125 rule A's own forward test (log only, real Alpaca quotes since 2026-11-09), if that logger is on this machine."""
    if not os.path.isdir(os.path.join(repo, ".git")):
        return None
    try:
        subprocess.run(["git", "-C", repo, "fetch", "-q", "origin", "+refs/heads/state-optfwd:refs/remotes/origin/state-optfwd"],
                       capture_output=True, timeout=30)
        txt = subprocess.run(["git", "-C", repo, "show", "origin/state-optfwd:summary.md"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    if not txt:
        return None
    lines = txt.splitlines()
    updated = next((x for x in lines if x.startswith("Updated")), "")
    i = next((k for k, x in enumerate(lines) if x.startswith("## A:")), None)
    a = [x.strip("- ").strip() for x in lines[i + 1:i + 4] if x.startswith("- ")] if i is not None else []
    positions = []
    try:   # mark the rule's open forward-test positions at today's quote (buying back at the ask, as the test scores it)
        import json as _json
        st = _json.loads(subprocess.run(["git", "-C", repo, "show", "origin/state-optfwd:state.json"], capture_output=True, text=True, timeout=30).stdout)
        from . import alpaca_data as ad
        for x in st.get("a", []):
            if x.get("status") != "open":
                continue
            q = ad.option_quote(x["sym"]) or {}
            ask = q.get("ask")
            positions.append(dict(contract=x["sym"], entry=x["entry"], spot_at_entry=x.get("S0"), strike=x.get("K"), expiry=x.get("exp"),
                                  credit=x.get("credit_bid"), bid=q.get("bid"), ask=ask, delta=q.get("delta"),
                                  pnl_contract=round((x["credit_bid"] - ask) * 100, 2) if ask else None))
    except Exception:  # noqa: BLE001 - the record is optional
        pass
    return dict(updated=updated, rule_a=a, positions=positions, source="paper-strategies/optfwd (log only, real Alpaca bid/ask)")


def summary():
    return dict(ledger=LEDGER, funnel=FUNNEL, rule_a=RULE_A, engine_fixes=ENGINE_FIXES, did_not_work=DID_NOT_WORK, method=METHOD,
                kills=KILLS, event_facts=EVENT_FACTS, xmkt_facts=XMKT_FACTS, forward=forward_status())
