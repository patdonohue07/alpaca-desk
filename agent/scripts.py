"""Scripted plans for --fake runs and tests: the tool sequence a real run should follow, with no model involved.
Each step is f(results_so_far, prompt) -> {"tool": name, "args": {...}} or {"text": "..."}."""
import re


def _tid(prompt):
    m = re.search(r"desk-\d{8}-[0-9a-f]{8}", prompt)
    return m.group(0) if m else None


def _ticket_from(results):
    for r in reversed(results):
        if isinstance(r, dict) and isinstance(r.get("ticket"), dict):
            return r["ticket"]["id"]
    return None


def _order(results):
    for r in reversed(results):
        if isinstance(r, dict) and isinstance(r.get("order"), dict):
            return dict(r["order"])
    return {}


PLANS = {
    "analyst": [
        lambda res, p: {"tool": "alpaca__get_clock"},
        lambda res, p: {"tool": "desk__desk_status"},
        lambda res, p: {"tool": "desk__desk_positioning", "args": {"symbol": "SPY"}},
        lambda res, p: {"tool": "desk__desk_cross_market"},
        lambda res, p: {"tool": "desk__desk_events"},
        lambda res, p: {"tool": "desk__desk_playbook"},
        lambda res, p: ({"tool": "desk__desk_memo", "args": {"ticket_id": _ticket_from(res), "memo": "Scripted memo (offline plumbing test)."}}
                        if _ticket_from(res) else {"text": "No ticket today (scripted)."}),
        lambda res, p: {"text": "Scripted analyst finished."},
    ],
    "skeptic": [
        lambda res, p: {"tool": "desk__desk_gates", "args": {"ticket_id": _tid(p)}},
        lambda res, p: {"tool": "desk__desk_review", "args": {"ticket_id": _tid(p), "recommend": "proceed",
                                                               "concerns": "Scripted: short-put tail risk only (capped by the collateral gate)."}},
        lambda res, p: {"text": "Scripted skeptic finished."},
    ],
    "scout": [
        lambda res, p: {"tool": "desk__desk_scan_board"},
        lambda res, p: {"text": "Scripted scout finished."},
    ],
    "trader": [
        lambda res, p: {"tool": "desk__desk_ticket", "args": {"ticket_id": _tid(p)}},
        lambda res, p: {"tool": "alpaca__place_option_order", "args": _order(res)},
        lambda res, p: {"text": "Scripted trader finished."},
    ],
}
