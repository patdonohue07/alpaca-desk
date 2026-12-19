"""The 110-stock board on the synthetic market: every name priced, checks applied, nothing written but the board."""
import importlib


def test_scan_board_offline(tmp_path, monkeypatch):
    monkeypatch.setenv("DESK_STATE", str(tmp_path))
    monkeypatch.setenv("DESK_MOCK", "1")
    monkeypatch.setenv("DESK_EARNINGS_FILE", str(tmp_path / "none.csv"))
    import desk.config
    importlib.reload(desk.config)
    import desk.alpaca_data
    importlib.reload(desk.alpaca_data)
    import desk.scanner
    importlib.reload(desk.scanner)
    b = desk.scanner.scan()
    assert b["names"] == 12 and b["priced"] == 12
    assert all(abs(abs(r["delta"]) - 0.10) < 0.05 and r["dte"] >= 60 for r in b["rows"] if r.get("contract"))
    assert b["earnings_source"].startswith("not available")
    assert (tmp_path / "scan" / "latest.json").exists() and not (tmp_path / "tickets").exists()
