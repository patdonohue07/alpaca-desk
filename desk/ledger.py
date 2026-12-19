"""Tickets and the journal. A ticket is the only thing an order can be placed from: it freezes the exact order fields and a
hash of them, plus the market context the decision used. The journal is an append-only record of every step."""
import datetime as dt
import hashlib
import json

from . import config
from .alpaca_data import now_et

ORDER_FIELDS = ("symbol", "side", "qty", "type", "limit_price", "time_in_force", "position_intent", "client_order_id")


def _dir(name):
    p = config.STATE / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def order_hash(order):
    return hashlib.sha256(json.dumps({k: str(order.get(k)) for k in ORDER_FIELDS}, sort_keys=True).encode()).hexdigest()


def new_ticket(rule, kind, order, context, on_schedule, demo=False):
    stamp = now_et()
    seed = json.dumps([stamp.isoformat(), order["symbol"], order["side"], kind], sort_keys=True).encode()
    tid = f"{config.CLIENT_PREFIX}{stamp:%Y%m%d}-{hashlib.sha256(seed).hexdigest()[:8]}"
    order = dict(order, client_order_id=tid)
    t = dict(id=tid, created=stamp.isoformat(timespec="seconds"), rule=rule, kind=kind, on_schedule=on_schedule, demo=demo,
             order=order, hash=order_hash(order), context=context, status="proposed", memo=None, skeptic=None, approval=None, result=None)
    save(t)
    log("ticket", ticket=tid, kind=kind, order=order, on_schedule=on_schedule, demo=demo)
    return t


def save(t):
    (_dir("tickets") / f"{t['id']}.json").write_text(json.dumps(t, indent=1, default=str))


def load(tid):
    p = _dir("tickets") / f"{tid}.json"
    return json.loads(p.read_text()) if p.exists() else None


def update(tid, **kw):
    t = load(tid)
    if t is None:
        raise KeyError(tid)
    t.update(kw)
    save(t)
    return t


def tickets(day=None):
    out = [json.loads(p.read_text()) for p in sorted(_dir("tickets").glob("*.json"))]
    return [t for t in out if day is None or t["created"][:10] == day]


def age_minutes(t):
    return (now_et() - dt.datetime.fromisoformat(t["created"])).total_seconds() / 60


def log(event, **kw):
    rec = dict(at=now_et().isoformat(timespec="seconds"), event=event, **kw)
    with open(_dir("") / "journal.jsonl", "a") as f:
        f.write(json.dumps(rec, default=str) + "\n")
    return rec


def journal(n=50):
    p = config.STATE / "journal.jsonl"
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text().splitlines()[-n:]]


def open_positions():
    """Desk positions opened by filled 'open' tickets and not yet closed by a filled 'close' ticket (paper fills only)."""
    out = {}
    for t in tickets():
        res = t.get("result") or {}
        if res.get("status") != "filled":
            continue
        if t["kind"] == "open":
            out[t["order"]["symbol"]] = dict(ticket=t["id"], symbol=t["order"]["symbol"], credit=float(res.get("filled_avg_price") or t["order"]["limit_price"]),
                                             qty=int(t["order"]["qty"]), opened=t["created"], context=t["context"])
        elif t["kind"] == "close":
            out.pop(t["order"]["symbol"], None)
    return list(out.values())
