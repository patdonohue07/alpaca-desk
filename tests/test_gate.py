"""The order gate: only an approved ticket, copied exactly, gets through."""
import importlib

import pytest


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DESK_STATE", str(tmp_path))
    monkeypatch.setenv("DESK_MOCK", "1")
    import desk.config
    importlib.reload(desk.config)
    import desk.ledger
    importlib.reload(desk.ledger)
    import agent.gate
    importlib.reload(agent.gate)
    return desk.ledger, agent.gate


ORDER = dict(symbol="SPY270219P00600000", side="sell", qty="1", type="limit", limit_price="2.10", time_in_force="day", position_intent="sell_to_open")
ROLE = ["alpaca__place_option_order", "desk__desk_ticket"]


def make(ledger, status="approved"):
    t = ledger.new_ticket("C125-A", "open", ORDER, dict(spot=680), on_schedule=True)
    return ledger.update(t["id"], status=status)


def test_exact_copy_of_approved_ticket_passes(env):
    ledger, gate = env
    t = make(ledger)
    ok, msg = gate.Gate(execute=True).check(gate.ORDER_TOOL, dict(t["order"]), ROLE)
    assert ok and msg == ""


def test_dry_run_never_sends(env):
    ledger, gate = env
    t = make(ledger)
    ok, msg = gate.Gate(execute=False).check(gate.ORDER_TOOL, dict(t["order"]), ROLE)
    assert not ok and msg.startswith("DRY RUN")
    assert ledger.load(t["id"])["status"] == "dry_run"


@pytest.mark.parametrize("change", [dict(limit_price="2.05"), dict(qty="2"), dict(side="buy"), dict(type="market"), dict(symbol="SPY270219P00590000")])
def test_any_changed_field_is_blocked(env, change):
    ledger, gate = env
    t = make(ledger)
    ok, msg = gate.Gate(execute=True).check(gate.ORDER_TOOL, dict(t["order"], **change), ROLE)
    assert not ok and "does not match" in msg


def test_unapproved_unknown_and_extra_fields_are_blocked(env):
    ledger, gate = env
    t = make(ledger, status="skeptic_pass")
    g = gate.Gate(execute=True)
    assert not g.check(gate.ORDER_TOOL, dict(t["order"]), ROLE)[0]
    assert not g.check(gate.ORDER_TOOL, dict(ORDER, client_order_id="my-own-id"), ROLE)[0]
    t2 = make(ledger)
    assert not g.check(gate.ORDER_TOOL, dict(t2["order"], stop_price="1.00", extra="x"), ROLE)[0]
    assert not g.check(gate.ORDER_TOOL, dict(t2["order"], legs=[{"symbol": "X", "ratio_qty": "1"}]), ROLE)[0]


def test_destructive_and_out_of_role_tools_are_blocked(env):
    _, gate = env
    g = gate.Gate(execute=True)
    assert not g.check("alpaca__close_all_positions", {}, ROLE + ["alpaca__close_all_positions"])[0]
    assert not g.check("alpaca__get_news", {}, ROLE)[0]
    assert g.check("desk__desk_ticket", {"ticket_id": "x"}, ROLE)[0]


def test_expired_ticket_is_blocked(env, monkeypatch):
    ledger, gate = env
    t = make(ledger)
    monkeypatch.setattr(ledger, "age_minutes", lambda _t: 999)
    ok, msg = gate.Gate(execute=True).check(gate.ORDER_TOOL, dict(t["order"]), ROLE)
    assert not ok and "expired" in msg
