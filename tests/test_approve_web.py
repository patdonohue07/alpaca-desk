"""The approval card: serves the ticket, and a POST decides it."""
import importlib
import threading
import time
import urllib.request


def test_card_approve_and_reject(tmp_path, monkeypatch):
    monkeypatch.setenv("DESK_STATE", str(tmp_path))
    import desk.config
    import desk.ledger
    importlib.reload(desk.config)
    importlib.reload(desk.ledger)
    import agent.approve_web as aw
    importlib.reload(aw)
    order = dict(symbol="SPY270219P00600000", side="sell", qty="1", type="limit", limit_price="2.10", time_in_force="day", position_intent="sell_to_open")
    t = desk.ledger.new_ticket("C125-A", "open", order, dict(spot=680, strike=600, expiry="2027-02-19", dte=65, credit_per_contract=210, collateral=60000), on_schedule=True)
    ports = []
    real = aw._free_port
    monkeypatch.setattr(aw, "_free_port", lambda: ports.append(real()) or ports[-1])
    for choice, want in (("yes", True), ("no", False)):
        out = {}
        th = threading.Thread(target=lambda: out.setdefault("r", aw.ask(t, open_browser=False)))
        th.start()
        while len(ports) < (1 if choice == "yes" else 2):
            time.sleep(0.05)
        url = f"http://127.0.0.1:{ports[-1]}/"
        for _ in range(50):
            try:
                assert b"APPROVE" in urllib.request.urlopen(url, timeout=2).read()
                break
            except OSError:
                time.sleep(0.1)
        urllib.request.urlopen(urllib.request.Request(url, data=f"d={choice}".encode(), method="POST"), timeout=5).read()
        th.join(10)
        assert out["r"] is want
