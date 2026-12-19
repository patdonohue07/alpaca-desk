"""--approve web: a one-ticket approval card on localhost, in the terminal's style. The run waits for Approve or Reject
(or the ticket's time limit). Nothing is reachable from outside this machine (binds 127.0.0.1)."""
import html
import http.server
import socket
import subprocess
import threading
import time

from desk import config, ledger

PAGE = """<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Approve {tid}</title>
<style>@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600;700&display=swap');
body{{background:#000;color:#ff9e1b;font:14px/1.5 'IBM Plex Mono',Menlo,monospace;margin:0;display:flex;justify-content:center}}
.c{{max-width:640px;width:100%;padding:24px}}.logo{{background:#ff9e1b;color:#000;font-weight:700;padding:1px 8px}}
h1{{font-size:18px;color:#ececec;margin:16px 0 6px}}.k{{color:#8c8c8c}}.v{{color:#ececec}}table{{width:100%;border-collapse:collapse;margin:10px 0}}
td{{padding:4px 6px;border-bottom:1px solid #1a1a1a}}.pass{{color:#21c96b;font-weight:700}}.fail{{color:#ff4b4b;font-weight:700}}
.memo{{border-left:2px solid #ff9e1b;padding:6px 10px;color:#ececec;white-space:pre-wrap;font-size:13px}}
.btns{{display:flex;gap:12px;margin-top:18px}}button{{font:inherit;font-weight:700;padding:12px 22px;border:0;cursor:pointer;flex:1}}
.ok{{background:#21c96b;color:#000}}.no{{background:#ff4b4b;color:#000}}.demo{{background:#ff9e1b;color:#000;padding:0 6px;font-weight:700}}</style></head>
<body><div class=c><span class=logo>ALPACA DESK</span> <span class=k>paper order approval</span>
<h1>{intent} {qty} × {symbol} @ {limit}</h1>{demo}
<table><tr><td class=k>strike / expiry</td><td class=v>{strike} / {expiry} ({dte} days)</td></tr>
<tr><td class=k>credit / collateral</td><td class=v>${credit} / ${collateral}</td></tr>
<tr><td class=k>P(finish below) implied / P(touch) MC</td><td class=v>{pbl} / {ptouch}</td></tr>
<tr><td class=k>gates</td><td class=v>{gates}</td></tr><tr><td class=k>skeptic</td><td class=v>{rec}</td></tr></table>
<div class=memo>{concerns}</div>
<form method=post class=btns><button class=ok name=d value=yes>APPROVE (paper)</button><button class=no name=d value=no>REJECT</button></form>
<p class=k>Ticket {tid} · hash {h} · expires {ttl} min after creation · the order gate sends only this exact ticket.</p></div></body></html>"""


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def ask(t, open_browser=True):
    """Serve the card, wait for a decision. Returns True (approve) / False (reject or timeout)."""
    c, sk = t["context"], t.get("skeptic") or {}
    risk = c.get("risk") or {}
    gates = sk.get("gates", [])
    blocking = [g for g in gates if g.get("kind") != "info"]
    gtxt = f"<span class=pass>{sum(g['ok'] for g in blocking)} / {len(blocking)} pass</span>" if blocking else "not run"
    page = PAGE.format(tid=html.escape(t["id"]), intent=html.escape(t["order"]["position_intent"].replace("_", " ").upper()), qty=t["order"]["qty"],
                       symbol=html.escape(t["order"]["symbol"]), limit=t["order"]["limit_price"],
                       demo="<span class=demo>DEMO · OFF-RULE</span>" if t["demo"] else "", strike=c.get("strike"), expiry=c.get("expiry"), dte=c.get("dte"),
                       credit=c.get("credit_per_contract"), collateral=f"{c.get('collateral', 0):,.0f}",
                       pbl=f"{100 * risk['p_finish_below_bl']:.1f}%" if risk.get("p_finish_below_bl") is not None else "—",
                       ptouch=f"{100 * (risk.get('mc_implied') or {}).get('p_touch', 0):.1f}%", gates=gtxt,
                       rec=html.escape((sk.get("recommend") or "—").upper()), concerns=html.escape(sk.get("concerns") or ""),
                       h=t["hash"][:16], ttl=config.GATES["ticket_ttl_min"])
    decision = {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page.encode())

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            decision["d"] = "yes" if b"d=yes" in self.rfile.read(n) else "no"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            msg = "APPROVED. The trader will place this exact ticket on paper." if decision["d"] == "yes" else "REJECTED. Nothing will be sent."
            self.wfile.write(f"<body style='background:#000;color:#ff9e1b;font:16px monospace;padding:30px'>{msg}</body>".encode())

    port = _free_port()
    srv = http.server.HTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    print(f"[desk] approval card: {url}", flush=True)
    if open_browser:
        subprocess.run(["open", url], check=False)
    deadline = time.time() + max(60, (config.GATES["ticket_ttl_min"] - ledger.age_minutes(t)) * 60)
    while "d" not in decision and time.time() < deadline:
        time.sleep(0.5)
    srv.shutdown()
    return decision.get("d") == "yes"
