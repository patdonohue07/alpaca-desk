"""Settings for the desk. Everything a trade depends on is frozen here, in one place, so a run can be audited."""
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE = pathlib.Path(os.environ.get("DESK_STATE", ROOT / "state"))
MOCK = os.environ.get("DESK_MOCK") == "1"          # synthetic market, no network (tests and offline demos)

DATA_URL = "https://data.alpaca.markets"
TRADE_URL = "https://paper-api.alpaca.markets"     # paper only; there is no setting that points this at live trading
CLIENT_PREFIX = "desk-"                            # every order the desk sends carries this client_order_id prefix
UA = "alpaca-desk/0.1"

# C125 rule A, frozen 2026-11-08 (research_lab claude/c125-fwd-rules.md). The same rule is logged independently,
# without orders, by paper-strategies/optfwd since 2026-11-09.
RULE_A = dict(
    id="C125-A",
    name="SPY 10-delta put write",
    source="C125 finalist F20_02442 (SPX in the backtest; SPY here)",
    underlying="SPY",
    target_delta=0.10,        # sell the put whose |delta| is closest to 0.10
    min_dte=60,               # first expiry at least 60 calendar days out
    cadence=5,                # candidate every 5th trading day ...
    anchor="2026-11-09",      # ... counted from this date
    ma_days=200,              # enter only if SPY closes above its 200-day mean
    take_profit=0.50,         # buy back once 50% of the credit is captured; otherwise hold to expiry
    qty=1,
    backtest="modeled holdout +27 bp of SPX per trade, t 14.6 (Bloomberg data, modeled fills; not live)",
)

# Deterministic skeptic gates. The LLM skeptic can add a veto, but it can never overrule one of these.
GATES = dict(
    max_spread_frac=0.25,     # (ask - bid) / mid
    min_open_interest=100,
    max_quote_age_min=15,
    max_collateral=75_000.0,  # cash-secured put: strike x 100
    max_collateral_frac=0.25, # of options buying power
    iv_range=(0.05, 1.50),
    max_p_finish_itm=0.25,    # risk-neutral P(finish below strike) from the option-implied density
    ticket_ttl_min=20,        # a ticket older than this cannot be executed
)

POSITIONING = dict(max_days=100, strike_band=0.25)   # chain window for walls / gamma / term structure / density
MC_PATHS = 20_000
RISK_FREE_FALLBACK = 0.04


def keyfile():
    """Alpaca paper key file: DESK_KEYS if set, else ~/.alpaca_paper (paper account 1, chosen 2026-12-16). Account 1 also runs
    the bond fund and BILI jobs; the desk only touches its own tickets (client_order_id 'desk-...') and refuses to trade an
    underlying in which the account holds positions it did not open."""
    for p in (os.environ.get("DESK_KEYS"), "~/.alpaca_paper"):
        if p and os.path.exists(os.path.expanduser(p)):
            return os.path.expanduser(p)
    return None


def load_keys():
    p = keyfile()
    if not p:
        raise SystemExit("No Alpaca paper keys: put APCA_API_KEY_ID / APCA_API_SECRET_KEY in ~/.alpaca_paper (or set DESK_KEYS)")
    kv = dict(line.strip().split("=", 1) for line in open(p) if "=" in line and not line.lstrip().startswith("#"))
    key = kv.get("APCA_API_KEY_ID") or kv.get("ALPACA_API_KEY")
    sec = kv.get("APCA_API_SECRET_KEY") or kv.get("ALPACA_SECRET_KEY")
    base = kv.get("APCA_BASE", "")
    if base and "paper-api" not in base:
        raise SystemExit(f"{p} points at {base}: this desk only runs on paper keys")
    return key, sec
