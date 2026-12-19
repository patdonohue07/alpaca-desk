"""Whole flow, offline: scripted agents + both MCP servers (desk on a synthetic market, a stand-in for Alpaca's server)."""
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def run(tmp, *args):
    env = dict(os.environ, DESK_MOCK="1", DESK_STATE=str(tmp), DESK_ALPACA_CMD=f"{sys.executable} tests/fake_alpaca.py", PYTHONPATH=str(ROOT))
    p = subprocess.run([sys.executable, "-m", "agent.run", "--fake", *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stdout + p.stderr
    return p.stdout


def tickets(tmp):
    return [json.loads(p.read_text()) for p in sorted((tmp / "tickets").glob("*.json"))]


def test_off_schedule_day_without_demo_makes_no_ticket(tmp_path):
    out = run(tmp_path, "--approve", "yes")
    ts = tickets(tmp_path) if (tmp_path / "tickets").exists() else []
    if ts:   # the synthetic calendar can land on a candidate day; then the ticket must be on-rule
        assert all(t["on_schedule"] for t in ts)
    assert "report:" in out


def test_dry_run_reaches_the_gate_but_sends_nothing(tmp_path):
    run(tmp_path, "--demo", "--approve", "yes")
    (t,) = tickets(tmp_path)
    assert t["demo"] and t["status"] == "dry_run"
    assert t["skeptic"]["gates_passed"] and t["skeptic"]["recommend"] == "proceed"
    assert not (tmp_path / "fake_orders.jsonl").exists()
    assert (tmp_path / "terminal.html").exists()


def test_execute_sends_exactly_the_ticket(tmp_path):
    run(tmp_path, "--demo", "--approve", "yes", "--execute")
    (t,) = tickets(tmp_path)
    sent = [json.loads(x) for x in (tmp_path / "fake_orders.jsonl").read_text().splitlines()]
    assert len(sent) == 1
    assert {k: str(v) for k, v in sent[0].items()} == {k: str(t["order"][k]) for k in sent[0]}
    assert t["result"]["status"] == "filled"


def test_rejected_ticket_never_reaches_the_trader(tmp_path):
    run(tmp_path, "--demo", "--approve", "no", "--execute")
    (t,) = tickets(tmp_path)
    assert t["status"] == "rejected"
    assert not (tmp_path / "fake_orders.jsonl").exists()
