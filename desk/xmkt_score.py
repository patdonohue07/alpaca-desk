"""A live forward record of C479 T6a: every run that can decode the Kalshi S&P ladder logs both forecasts of the move into the
next close (Kalshi's and the options market's). After that close, the realized SPY move scores them with QLIKE, the loss the
research used (lower is better): QLIKE = r^2/s^2 - ln(r^2/s^2) - 1, with r the log move from the measurement to the close
and s the forecast 1-sd move. One day is noise; the record means something after a few dozen closes.
"""
import datetime as dt
import json
import math

from . import alpaca_data as ad
from . import config

LOG = "xmkt_log.jsonl"


def record(compare, spot):
    """Append one measurement (called by snapshot.cross_market when the ladder decodes). One per event per hour."""
    if not compare:
        return None
    p = config.STATE / LOG
    now = ad.now_et()
    rec = dict(measured_at=now.isoformat(timespec="minutes"), event=compare["event"], close_time=compare["close_time"], hours=compare["hours"],
               spot=spot, kalshi_move_pct=compare["kalshi_move_pct"], options_move_pct=compare["options_move_pct"])
    if p.exists():
        for line in p.read_text().splitlines()[-50:]:
            old = json.loads(line)
            if old["event"] == rec["event"] and old["measured_at"][:13] == rec["measured_at"][:13]:
                return None
    with open(p, "a") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def qlike(r, s):
    if not s or s <= 0:
        return None
    x = max(r * r, 1e-12) / (s * s)
    return x - math.log(x) - 1


def score():
    p = config.STATE / LOG
    if not p.exists():
        return dict(n=0, rows=[], note="no measurements yet: the ladder decodes only when its book is deep enough (US market hours)")
    recs = [json.loads(x) for x in p.read_text().splitlines()]
    now = dt.datetime.now(dt.timezone.utc)
    due = [r for r in recs if dt.datetime.fromisoformat(r["close_time"]) < now]
    closes = {}
    if due and not config.MOCK:
        closes = ad.daily_closes("SPY", 30)
    rows = []
    for r in recs:
        day = dt.datetime.fromisoformat(r["close_time"]).astimezone(ad.ET).date().isoformat()
        c = closes.get(day)
        out = dict(r, close_day=day, realized_pct=None, q_kalshi=None, q_options=None)
        if c and r.get("spot"):
            lr = math.log(c / r["spot"])
            out.update(realized_pct=round(100 * lr, 3), q_kalshi=qlike(lr, r["kalshi_move_pct"] / 100), q_options=qlike(lr, r["options_move_pct"] / 100))
        rows.append(out)
    sc = [r for r in rows if r["q_kalshi"] is not None and r["q_options"] is not None]
    mean = lambda xs: sum(xs) / len(xs) if xs else None  # noqa: E731
    return dict(n=len(sc), measured=len(rows), qlike_kalshi=mean([r["q_kalshi"] for r in sc]), qlike_options=mean([r["q_options"] for r in sc]),
                kalshi_better=sum(r["q_kalshi"] < r["q_options"] for r in sc), rows=rows[-12:],
                note="Research (C479 T6a, n 1,246): Kalshi QLIKE 0.137 vs VIX 0.292. This live record starts 2026-12-17.")
