"""SCAN: C125's other strong survivor, run across the 110-stock universe. Read-only: it builds a board, it never writes tickets.

F20_04419: sell the 10-delta put, first expiry >= 60 days, every 10th trading day, take profit at 50%, on each of 110 large US
stocks. Search n 11,388 +34 bp; validation n 5,906 +41 bp (extended t 4.6); holdout n 5,059 +33 bp (t 5.0, extended t 3.9);
costs doubled +26 bp (t 4.0); entry one day late +37 bp (t 8.3). F20_04469 adds the 200-day filter: holdout +30 bp (extended t 2.9).
Modeled prices, like rule A. The board shows what the rule would sell today and which names fail the desk's execution checks.

python -m desk.scanner            # build the board (about two minutes on the free data plan)
"""
import csv
import datetime as dt
import json
import os
import sys

from . import alpaca_data as ad
from . import analytics as an
from . import config

RULE = dict(id="F20_04419", name="10-delta put, first expiry >= 60 days, every 10th trading day, take profit at 50%, 110 stocks",
            filter_variant="F20_04469 (same, only above the 200-day mean)",
            evidence=[("Search 2012-19", "11,388", "+34 bp", ""), ("Validation 2020-23", "5,906", "+41 bp", "extended t 4.6"),
                      ("Holdout 2023-26", "5,059", "+33 bp", "t 5.0, extended t 3.9"), ("Costs doubled", "", "+26 bp", "t 4.0"),
                      ("Entry one day late", "", "+37 bp", "t 8.3")])

SECTOR = {"AAPL": "IT", "ACN": "IT", "ADBE": "IT", "ADI": "IT", "AMAT": "IT", "AMD": "IT", "AVGO": "IT", "CRM": "IT", "CSCO": "IT", "DELL": "IT",
          "ENPH": "IT", "IBM": "IT", "INTC": "IT", "INTU": "IT", "KLAC": "IT", "LRCX": "IT", "MRVL": "IT", "MSFT": "IT", "MSTR": "IT", "MU": "IT",
          "NOW": "IT", "NVDA": "IT", "ON": "IT", "ORCL": "IT", "PANW": "IT", "PLTR": "IT", "QCOM": "IT", "SMCI": "IT", "TXN": "IT", "WDC": "IT",
          "ABBV": "HC", "ABT": "HC", "ALGN": "HC", "AMGN": "HC", "BSX": "HC", "GILD": "HC", "ISRG": "HC", "JNJ": "HC", "LLY": "HC", "MDT": "HC",
          "MRK": "HC", "MRNA": "HC", "PFE": "HC", "REGN": "HC", "SYK": "HC", "TMO": "HC", "UNH": "HC", "VRTX": "HC", "ZTS": "HC",
          "AFRM": "FIN", "BAC": "FIN", "BLK": "FIN", "BRK.B": "FIN", "CB": "FIN", "COIN": "FIN", "GS": "FIN", "HOOD": "FIN", "JPM": "FIN",
          "MA": "FIN", "SPGI": "FIN", "V": "FIN", "ADP": "IND",
          "AMZN": "CD", "BKNG": "CD", "CHWY": "CD", "DKNG": "CD", "ETSY": "CD", "HD": "CD", "LOW": "CD", "MCD": "CD", "TJX": "CD", "TSLA": "CD",
          "UBER": "IND", "CMCSA": "COM", "DIS": "COM", "GOOGL": "COM", "META": "COM", "NFLX": "COM", "PINS": "COM", "RBLX": "COM", "ROKU": "COM",
          "SNAP": "COM", "T": "COM", "VZ": "COM", "CL": "STAP", "COST": "STAP", "KO": "STAP", "PEP": "STAP", "PG": "STAP", "PM": "STAP", "WMT": "STAP",
          "COP": "EN", "CVX": "EN", "XOM": "EN", "CAT": "IND", "ETN": "IND", "FDX": "IND", "GE": "IND", "HON": "IND", "ITW": "IND", "NSC": "IND",
          "RTX": "IND", "UNP": "IND", "APD": "MAT", "LIN": "MAT", "SHW": "MAT", "DUK": "UTIL", "NEE": "UTIL", "SO": "UTIL", "EQIX": "RE"}

EARNINGS_FILE = os.path.expanduser(os.environ.get("DESK_EARNINGS_FILE", "~/code/paper-strategies/optfwd/earnings_dates.csv"))


def _earnings():
    """Last known earnings date per name, if a local file exists (not shipped with the repo). Projected forward by 91 days."""
    if not os.path.exists(EARNINGS_FILE):
        return None
    last = {}
    with open(EARNINGS_FILE) as f:
        for r in csv.DictReader(f):
            last[r["ticker"]] = max(last.get(r["ticker"], ""), r["date"])
    return last


def _earnings_inside(last, today, expiry):
    if not last:
        return None
    d = dt.date.fromisoformat(last)
    while d < today - dt.timedelta(days=7):
        d += dt.timedelta(days=91)
    return d - dt.timedelta(days=7) <= expiry


def _mock_names():
    return list(SECTOR)[:12]


def scan(names=None, max_names=None):
    today = ad.now_et().date()
    names = names or (_mock_names() if config.MOCK else list(SECTOR))
    if max_names:
        names = names[:max_names]
    earn = _earnings()
    spots = {}
    if config.MOCK:
        spots = {n: 680.0 for n in names}
    else:
        for i in range(0, len(names), 50):
            r = ad._get(config.DATA_URL, "/v2/stocks/snapshots", symbols=",".join(names[i:i + 50]), feed="iex")
            for s, v in r.items():
                p = (v.get("latestTrade") or {}).get("p") or (v.get("dailyBar") or {}).get("c")
                if p:
                    spots[s] = float(p)
    rows, t0 = [], dt.datetime.now()
    for n in names:
        S = spots.get(n)
        row = dict(symbol=n, sector=SECTOR.get(n), spot=S)
        if not S:
            rows.append(dict(row, status="no price"))
            continue
        try:
            closes = ad.daily_closes(n, 230)
            past = {d: c for d, c in closes.items() if d < today.isoformat()}
            ma = an.moving_average(past, 200)
            row.update(above_ma=bool(ma and list(past.values())[-1] > ma), rv20=an.realized_vol(past, 20))
            ch = ad.chain(n, S, 60, 110, 0.35)
        except RuntimeError as e:
            rows.append(dict(row, status=f"data error: {str(e)[:60]}"))
            continue
        puts = [x for x in ch if x["cp"] == "P" and x.get("delta") is not None and x["bid"] > 0 and x["ask"] > x["bid"]
                and (x["exp"] - today).days >= 60]
        if not puts:
            rows.append(dict(row, status="no quoted puts >= 60 days"))
            continue
        exp = min(x["exp"] for x in puts)
        c = min([x for x in puts if x["exp"] == exp], key=lambda x: abs(abs(x["delta"]) - 0.10))
        mid = (c["bid"] + c["ask"]) / 2
        spread = (c["ask"] - c["bid"]) / mid
        inside = _earnings_inside(earn.get(n), today, exp) if earn else None
        checks = dict(spread=spread <= config.GATES["max_spread_frac"], open_interest=(c.get("oi") or 0) >= config.GATES["min_open_interest"],
                      delta=abs(abs(c["delta"]) - 0.10) <= 0.04)
        row.update(contract=c["sym"], expiry=str(exp), dte=(exp - today).days, strike=c["K"], bid=c["bid"], ask=c["ask"], spread=round(spread, 3),
                   iv=c.get("iv"), delta=c["delta"], oi=c.get("oi"), credit=round(c["bid"] * 100, 2), collateral=round(c["K"] * 100, 2),
                   yield_ann=round(c["bid"] / c["K"] * 365 / max((exp - today).days, 1), 4), earnings_inside=inside, checks=checks,
                   status="ok" if all(checks.values()) else "fails: " + ", ".join(k for k, v in checks.items() if not v))
        rows.append(row)
    ok = [r for r in rows if r.get("status") == "ok"]
    board = dict(as_of=ad.now_et().isoformat(timespec="minutes"), rule=RULE, names=len(names), priced=len([r for r in rows if r.get("contract")]),
                 passing=len(ok), above_ma=len([r for r in rows if r.get("above_ma")]),
                 earnings_source="local file, projected +91 days" if earn else "not available (no local earnings file)",
                 seconds=round((dt.datetime.now() - t0).total_seconds()), rows=rows,
                 note="Read-only board. The desk trades rule A only; this shows the same research method scaling to 110 names.")
    d = config.STATE / "scan"
    d.mkdir(parents=True, exist_ok=True)
    (d / "latest.json").write_text(json.dumps(board, default=str, indent=1))
    return board


def latest():
    p = config.STATE / "scan" / "latest.json"
    return json.loads(p.read_text()) if p.exists() else None


if __name__ == "__main__":
    b = scan(max_names=int(sys.argv[1]) if len(sys.argv) > 1 else None)
    print(f"{b['names']} names, {b['priced']} priced, {b['passing']} pass the execution checks, {b['above_ma']} above their 200-day mean, {b['seconds']} s")
