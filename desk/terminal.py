"""The desk terminal: one self-contained HTML file per run (inline SVG charts, inline CSS/JS), styled like a Bloomberg screen.

python -m desk.terminal            # rebuild the terminal for the latest run
Navigation: type a mnemonic (BRF, POSN, VOL, XMKT, EVTS, TKT, GATE, AGNT, EVAL, RSCH, REC, ARCH) and press Enter, press 1-9 / 0,
or click a function key.
"""
import html
import json
import sys

from . import config, ledger, research, scanner
from . import term_charts as tc
from .snapshot import load

PANELS = [("BRF", "Desk brief"), ("POSN", "Positioning"), ("VOL", "Volatility & distribution"), ("XMKT", "Kalshi vs options"),
          ("EVTS", "Event calendar"), ("SCAN", "110-stock board"), ("TKT", "Ticket"), ("GATE", "Gates & approval"), ("AGNT", "Agent transcript"), ("EVAL", "Agent evals"),
          ("RSCH", "Research provenance"), ("REC", "Record"), ("ARCH", "How it works")]

CSS = """
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600;700&display=swap');
:root{--bg:#000;--pan:#0a0a0a;--band:#141414;--line:#262626;--amb:#ff9e1b;--amb2:#ffc46b;--wht:#ececec;--gry:#8c8c8c;--grn:#21c96b;--red:#ff4b4b;--cyn:#38bdf8;--yel:#ffd400}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--amb);font:12.5px/1.45 'IBM Plex Mono','SF Mono',Menlo,Consolas,monospace}
svg text{font-family:'IBM Plex Mono','SF Mono',Menlo,monospace!important}
a{color:var(--cyn)}
.top{display:flex;align-items:center;gap:14px;padding:6px 12px;background:#000;border-bottom:1px solid var(--line)}
.logo{font-weight:700;color:#000;background:var(--amb);padding:1px 8px;letter-spacing:1px}
.top .t{color:var(--wht);font-weight:600}.top .r{margin-left:auto;display:flex;gap:8px;align-items:center;color:var(--gry)}
.tag{padding:0 6px;border:1px solid var(--amb);color:var(--amb);font-weight:600}.tag.red{border-color:var(--red);color:var(--red)}.tag.grn{border-color:var(--grn);color:var(--grn)}
.cmd{display:flex;align-items:center;gap:0;background:var(--band);border-bottom:1px solid var(--line);padding:5px 12px}
.cmd .sec{color:var(--amb);font-weight:600;margin-right:8px}
.cmd input{background:#000;border:1px solid var(--amb);color:var(--yel);font:inherit;font-weight:600;padding:2px 8px;width:200px;text-transform:uppercase;outline:none}
.go{background:var(--yel);color:#000;font-weight:700;padding:2px 9px;margin-left:6px;cursor:pointer;border:0;font:inherit}
.cmd .hint{color:var(--gry);margin-left:12px}
.fk{display:flex;flex-wrap:wrap;gap:2px;padding:4px 12px;border-bottom:1px solid var(--line);background:#050505}
.fk button{background:#000;color:var(--amb);border:1px solid var(--line);font:inherit;padding:2px 9px;cursor:pointer}
.fk button b{color:#000;background:var(--amb);padding:0 4px;margin-right:6px}
.fk button.on{background:var(--amb);color:#000}.fk button.on b{background:#000;color:var(--amb)}
.tape{display:flex;flex-wrap:wrap;gap:18px;padding:5px 12px;border-bottom:1px solid var(--line);color:var(--gry);font-size:12px}
.tape span b{color:var(--wht);font-weight:600}.up{color:var(--grn)!important}.dn{color:var(--red)!important}
main{padding:10px 12px 40px}.panel{display:none}.panel.on{display:block}
.ph{display:flex;align-items:baseline;gap:12px;border-bottom:1px solid var(--amb);margin-bottom:8px;padding-bottom:3px}
.ph h2{margin:0;font-size:14px;color:var(--amb);letter-spacing:1px;text-transform:uppercase}.ph .code{color:var(--gry)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(520px,1fr));gap:10px}
.box{background:var(--pan);border:1px solid var(--line);padding:8px 10px}
.box h3{margin:-8px -10px 8px;padding:3px 10px;background:var(--band);color:var(--amb);font-size:11.5px;letter-spacing:1px;text-transform:uppercase;border-bottom:1px solid var(--line)}
table{border-collapse:collapse;width:100%}td,th{padding:2px 6px;border-bottom:1px solid #161616;text-align:left;vertical-align:top}
th{color:var(--gry);font-weight:500;background:#0f0f0f}td.n{text-align:right;color:var(--wht);font-variant-numeric:tabular-nums}
td.v{color:var(--wht)}tr:hover td{background:#111}
.big{font-size:30px;color:var(--wht);font-weight:600;line-height:1}.lbl{color:var(--amb2)}
.kv{display:grid;grid-template-columns:repeat(4,1fr);gap:6px 14px;margin-top:8px}.kv div span{display:block;color:var(--gry);font-size:11px}.kv div b{color:var(--wht);font-weight:600}
.pass{color:var(--grn);font-weight:700}.fail{color:var(--red);font-weight:700}.info{color:var(--amb);font-weight:700}
.hl{background:var(--amb);color:#000;padding:0 5px;font-weight:700}.note{color:var(--gry);font-size:11.5px}
.msg{border-left:2px solid var(--line);padding:3px 10px;margin:6px 0;color:var(--wht)}.msg p{margin:3px 0}.msg ul{margin:2px 0 2px 16px}.msg b{color:var(--amb2)}
code{color:var(--yel);font-family:inherit}
.msg.analyst{border-color:var(--amb)}.msg.skeptic{border-color:var(--red)}.msg.trader{border-color:var(--grn)}
.who{font-weight:700;text-transform:uppercase;font-size:11px;letter-spacing:1px}
details{margin:2px 0 2px 12px}summary{cursor:pointer;color:var(--cyn)}summary.blk{color:var(--red)}summary.dry{color:var(--yel)}
pre{white-space:pre-wrap;word-break:break-word;background:#050505;border:1px solid #161616;padding:6px;margin:4px 0;color:var(--gry);max-height:240px;overflow:auto;font-size:11.5px}
.verdict{font-size:16px;font-weight:700;padding:4px 10px;display:inline-block;margin:4px 0}
.verdict.ok{background:var(--grn);color:#000}.verdict.no{background:var(--red);color:#000}.verdict.wait{background:var(--amb);color:#000}
ul{margin:4px 0 4px 18px;padding:0}li{margin:2px 0;color:var(--wht)}li b{color:var(--amb2)}
.foot{position:fixed;bottom:0;left:0;right:0;background:#050505;border-top:1px solid var(--line);color:var(--gry);font-size:11px;padding:3px 12px;display:flex;gap:16px}
.foot b{color:var(--amb)}
svg{width:100%;height:auto;display:block}
"""

JS = """
const P=%s;
function show(code){code=(code||'').trim().toUpperCase();if(!P.includes(code))return false;
 document.querySelectorAll('.panel').forEach(p=>p.classList.toggle('on',p.id==='p-'+code));window.scrollTo(0,0);
 document.querySelectorAll('.fk button').forEach(b=>b.classList.toggle('on',b.dataset.p===code));
 history.replaceState(null,'','#'+code);return true}
document.querySelectorAll('.fk button').forEach(b=>b.onclick=()=>show(b.dataset.p));
const inp=document.getElementById('cmd');
function go(){if(!show(inp.value)){inp.style.borderColor='#ff4b4b';setTimeout(()=>inp.style.borderColor='',600)}inp.value=''}
inp.addEventListener('keydown',e=>{if(e.key==='Enter')go()});document.getElementById('gobtn').onclick=go;
document.addEventListener('keydown',e=>{if(document.activeElement===inp)return;
 const k='1234567890-=['.indexOf(e.key);if(k>=0&&k<P.length){show(P[k]);e.preventDefault()}
 else if(/^[a-zA-Z]$/.test(e.key)){inp.focus()}});
show((location.hash||'#BRF').slice(1))||show('BRF');
window.addEventListener('hashchange',()=>show(location.hash.slice(1)));
setInterval(()=>{const d=new Date();document.getElementById('clk').textContent=d.toLocaleTimeString('en-US',{hour12:false,timeZone:'America/New_York'})+' ET'},1000);
"""


def e(x):
    return html.escape("" if x is None else str(x))


def md(text):
    """The little markdown agents write: **bold**, `code`, '- ' bullets, paragraphs. Escaped first."""
    import re
    out, items = [], []
    for line in e(text).splitlines():
        t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", line)
        t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
        if re.match(r"^\s*[-*] ", line):
            items.append("<li>" + re.sub(r"^\s*[-*] ", "", t) + "</li>")
            continue
        if items:
            out.append("<ul>" + "".join(items) + "</ul>")
            items = []
        if t.strip():
            out.append(f"<p>{t}</p>")
    if items:
        out.append("<ul>" + "".join(items) + "</ul>")
    return "".join(out)


def pct(x, d=1):
    return "—" if x is None else f"{100 * x:.{d}f}%"


def num(x, d=2):
    return "—" if x is None else (f"{x:,.{d}f}" if isinstance(x, (int, float)) else e(x))


def box(title, body, code=""):
    return f"<div class=box><h3>{e(title)}{(' <span class=note>' + e(code) + '</span>') if code else ''}</h3>{body}</div>"


def table(rows, head=None, numeric=()):
    h = "<tr>" + "".join(f"<th>{e(c)}</th>" for c in head) + "</tr>" if head else ""
    body = "".join("<tr>" + "".join(f"<td class={'n' if i in numeric else 'v'}>{c}</td>" for i, c in enumerate(r)) + "</tr>" for r in rows)
    return f"<table>{h}{body}</table>"


def kvs(pairs):
    return "<div class=kv>" + "".join(f"<div><span>{e(k)}</span><b>{v}</b></div>" for k, v in pairs) + "</div>"


def gate_cell(g):
    if g.get("kind") == "info":
        return "<span class=info>INFO</span>"
    return "<span class=pass>PASS</span>" if g["ok"] else "<span class=fail>FAIL</span>"


# ------------------------------------------------------------------------------------------------ panels
def p_brief(S, pos, tickets, roles, summary, xm, ev):
    decision = next((s for r in roles for s in r["steps"] if s["kind"] == "tool" and s["tool"] == "desk__desk_playbook"), None)
    dj = {}
    if decision:
        try:
            dj = json.loads(decision["result"])
        except ValueError:
            dj = {}
    lines = []
    if tickets:
        for t in tickets:
            o = t["order"]
            st = t["status"]
            cls = "ok" if st in ("approved", "sent", "dry_run", "filled") else ("no" if st in ("vetoed", "rejected") else "wait")
            res = (t.get("result") or {}).get("status")
            lines.append(f"<div class='verdict {cls}'>{e(st.upper())}{(' · ' + e(res.upper())) if res else ''}</div> "
                         f"<span class=v>{e(o['position_intent'].replace('_', ' ').upper())} {e(o['qty'])} × {e(o['symbol'])} @ {e(o['limit_price'])}</span>"
                         f" {'<span class=hl>DEMO · OFF-RULE</span>' if t['demo'] else '<span class=tag grn>ON RULE</span>'}")
    else:
        lines.append("<div class='verdict wait'>NO TICKET</div>")
    reasons = "".join(f"<li>{e(r)}</li>" for r in dj.get("reasons", []))
    finals = "".join(f"<div class='msg {e(r['role'])}'><span class=who>{e(r['role'])}</span>{md(r['final'])}</div>" for r in roles if r.get("final"))
    tr = (pos or {}).get("trend") or {}
    g = (pos or {}).get("dealer_gamma") or {}
    comp = (xm or {}).get("compare")
    evs = (ev or {}).get("events") or []
    stat = kvs([("SPY", num(S)), ("vs 200-day mean", f"{num(tr.get('last_close'))} / {num(tr.get('ma200'))}"),
                ("dealer gamma", e(g.get("regime", "—"))), ("gamma flip", num(g.get("flip_price"))),
                ("30d implied P(down 5%)", pct(((pos or {}).get("implied_30d") or {}).get("p_down_5pct"))),
                ("Kalshi vs options (1-sd)", f"{comp['kalshi_move_pct']:.2f}% / {comp['options_move_pct']:.2f}%" if comp else "ladder thin"),
                ("next scheduled event", e(f"{evs[0]['when'][:10]} {evs[0]['kind']}") if evs else "—"),
                ("mode", "EXECUTE (paper)" if summary.get("execute") else "DRY RUN")])
    intro = ("<p class=v>Three Claude agents run a one-rule options desk on Alpaca's MCP server, on paper. A frozen rule from my "
             "preregistered research writes every ticket; the analyst explains it, the skeptic tries to kill it, a human approves it, "
             "and code checks the order matches the ticket exactly.</p><p class=note>Start with <b>GATE</b> (14 checks the skeptic can't "
             "overrule), <b>EVAL</b> (the agents vs prompt injection) and <b>RSCH</b> (where the rule came from: 105,765 variants searched, "
             "4 survived). Press a number or type the code and Enter.</p>")
    body = (box("What you are looking at", intro)
            + f"<div class=grid>{box('Today', ''.join(lines) + (f'<ul>{reasons}</ul>' if reasons else '') + stat, 'BRF')}"
            f"{box('What the agents said', finals or '<span class=note>no agent output</span>')}</div>")
    return body


def p_posn(pos, ch):
    if not pos or pos.get("error"):
        return box("Positioning", f"<span class=note>{e((pos or {}).get('error', 'not computed this run'))}</span>")
    g = pos.get("dealer_gamma") or {}
    im = pos.get("implied_30d") or {}
    rv = pos.get("realized_vol") or {}
    top = (f"<div class=big>{num(pos['spot'])}</div><span class=lbl>SPY · {e(pos.get('as_of'))} · {pos['contracts']:,} contracts read</span>"
           + kvs([("put walls (below)", e(", ".join(f"{k:g}" for k in pos["walls"]["puts_below"]))),
                  ("call walls (above)", e(", ".join(f"{k:g}" for k in pos["walls"]["calls_above"]))),
                  ("dealer gamma", f"{e(g.get('regime'))}<br>{num(g.get('total_bn_per_1pct'))} $bn/1%"),
                  ("gamma flip", num(g.get("flip_price"))), ("term structure", e(pos.get("term_shape") or "—")),
                  ("25-delta skew (30d)", pct(pos.get("skew_25d_30d"))), ("RV20 / RV90", f"{pct(rv.get('rv20'))} / {pct(rv.get('rv90'))}"),
                  ("30d P(down 5% / up 5%)", f"{pct(im.get('p_down_5pct'))} / {pct(im.get('p_up_5pct'))}")]))
    charts = ""
    if ch:
        charts = box("Open-interest walls", tc.walls(ch)) + box("Dealer gamma and flip", tc.gamma(ch))
    mc = pos.get("monte_carlo_30d") or {}
    mct = table([[e(k), pct(v["p_touch"]), pct(v["p_finish"])] for k, v in mc.items()], ["level (30 days, implied vol)", "touch", "finish beyond"], (1, 2))
    return f"<div class=grid>{box('Snapshot', top, 'POSN')}{box('Monte Carlo: touch vs finish', mct + '<p class=note>Touch is roughly twice finish for a driftless path (reflection principle): the reason a short strike gets tested far more often than it is breached.</p>')}</div><div class=grid>{charts}</div>"


def p_vol(pos, ch):
    if not ch:
        return box("Volatility", "<span class=note>not computed this run</span>")
    rv = (pos or {}).get("realized_vol") or {}
    parts = box("Term structure vs realized", tc.term(ch, rv.get("rv20"), rv.get("rv90")))
    if ch.get("density"):
        parts += box("Option-implied distribution", tc.density(ch["density"], ch["spot"]))
    if ch.get("closes"):
        parts += box("Trend filter", tc.price(ch["closes"]))
    tt = table([[e(t["expiry"]), t["days"], pct(t["iv"])] for t in (pos or {}).get("term_structure", [])], ["expiry", "days", "ATM IV"], (1, 2))
    parts += box("ATM implied vol by expiry", tt)
    return f"<div class=grid>{parts}</div>"


def p_xmkt(xm):
    if not xm:
        return box("Kalshi vs options", "<span class=note>not checked this run</span>")
    L = xm.get("ladder") or {}
    c = xm.get("compare")
    facts = "".join(f"<li>{e(f)}</li>" for f in xm.get("research") or research.XMKT_FACTS)
    if c:
        body = tc.xmkt(c) + table([["Kalshi event", e(c["event"])], ["SPY option expiry", e(c["option_expiry"]) + (" (same day)" if c["same_expiry"] else "")],
                                   ["hours to close", num(c["hours"], 1)], ["Kalshi 1-sd move", f"{c['kalshi_move_pct']:.2f}%"],
                                   ["options 1-sd move (ATM IV)", f"{c['options_move_pct']:.2f}% ({pct(c['options_iv'])})"],
                                   ["ratio", num(c["ratio"], 2)], ["read", f"<b>{e(c['read'])}</b>"], ["ladder fit r²", num(c["r2"], 3)]])
    else:
        book = tc.ladder_book(L["book"], f"THE LADDER'S BOOK NOW  {L.get('event', '')}  (amber: bid-ask, grey: no bid)") if L.get("book") else ""
        body = (f"<div class='verdict wait'>LADDER NOT DECODABLE NOW</div><p class=v>{e(L.get('event', ''))}: {e(L.get('reason', 'no data'))}</p>"
                + book + "<p class=note>The audited decoder refuses thin books instead of guessing. Kalshi's S&P ladders fill in during US market hours.</p>")
    from . import xmkt_score
    sc = xmkt_score.score()
    live = (kvs([("closes scored", sc["n"]), ("measurements", sc.get("measured", 0)), ("mean QLIKE, Kalshi", num(sc.get("qlike_kalshi"), 3)),
                 ("mean QLIKE, options", num(sc.get("qlike_options"), 3))])
            + (table([[e(r["measured_at"][5:16].replace("T", " ")), e(r["close_day"]), f"{r['kalshi_move_pct']:.2f}%", f"{r['options_move_pct']:.2f}%",
                       "—" if r["realized_pct"] is None else f"{r['realized_pct']:+.2f}%"] for r in reversed(sc["rows"])],
                     ["measured", "close", "Kalshi 1-sd", "options 1-sd", "realized"]) if sc["rows"] else "")
            + f"<p class=note>{e(sc['note'])}</p>")
    return (f"<div class=grid>{box('Same question, two markets', body, 'XMKT')}"
            f"{box('Live forward record of C479 (QLIKE, lower is better)', live)}</div><div class=grid>"
            f"{box('Why this check exists (my research)', '<ul>' + facts + '</ul><p class=note>Decoder: buckets without a bid carry zero mass; probit fit of P(S ≥ K) on log K; fits with r² ≤ 0.95 are discarded (C479 v2, the audit fix).</p>')}</div>")


def p_evts(ev, tickets):
    evs = (ev or {}).get("events") or []
    life = {t["context"].get("expiry") for t in tickets if t.get("context")}
    import datetime as _dt
    from .alpaca_data import ET, now_et
    note_for = {"KXFEDDECISION": "C474: priced-in holds tended to fade after the presser", "KXCPI": "C475/C476: reaction done in ~5 min",
                "KXPAYROLLS": "C475/C476: reaction done in ~5 min", "KXGDP": "not tested in C474-C476"}
    rows = []
    for x in evs:
        w = _dt.datetime.fromisoformat(x["when"]).astimezone(ET)
        days = (w.date() - now_et().date()).days
        rows.append([f"{w:%a %b %d %H:%M} ET", f"<span class=lbl>{days}d</span>", f"<b>{e(x['kind'])}</b>", e(x["market"]), e(note_for.get(x["series"], "")), e(x["event"])])
    tbl = table(rows, ["when", "in", "event", "the market's read (Kalshi)", "my research", "contract"]) if rows else "<span class=note>no scheduled events found</span>"
    facts = "".join(f"<li>{e(f)}</li>" for f in (ev or {}).get("research") or research.EVENT_FACTS)
    note = f"<p class=note>Window: now to {e((ev or {}).get('until', '')[:10])}{' (the ticket expiry ' + e(', '.join(sorted(x for x in life if x))) + ')' if life else ''}.</p>"
    return f"<div class=grid>{box('Scheduled macro events', tbl + note, 'EVTS')}{box('What my event research says', '<ul>' + facts + '</ul>')}</div>"


def p_scan(board):
    if not board:
        return box("110-stock board", "<p class=v>No scan yet. <code>python -m desk.scanner</code> builds it (about two minutes on the free data plan).</p>", "SCAN")
    R = board["rule"]
    ev = table([[e(a), e(b_), f"<b>{e(c)}</b>", e(d)] for a, b_, c, d in R["evidence"]], ["stage", "trades", "mean / trade", "notes"])
    rows = sorted(board["rows"], key=lambda r: (r.get("status") != "ok", -(r.get("yield_ann") or 0)))
    def flag(v, good=True):
        return "—" if v is None else (f"<span class={'pass' if v == good else 'fail'}>{'yes' if v else 'no'}</span>")
    body = [[f"<b>{e(r['symbol'])}</b>", e(r.get("sector")), num(r.get("spot")), flag(r.get("above_ma")), e(r.get("expiry") or ""),
             num(r.get("strike"), 1), f"{num(r.get('bid'))} / {num(r.get('ask'))}" if r.get("bid") is not None else "—",
             pct(r.get("spread"), 0) if r.get("spread") is not None else "—", pct(r.get("iv")), num(r.get("delta"), 3), num(r.get("oi"), 0),
             pct(r.get("yield_ann")), flag(r.get("earnings_inside"), good=False),
             f"<span class={'pass' if r.get('status') == 'ok' else 'fail'}>{e(r.get('status'))}</span>"] for r in rows]
    stats = kvs([("names", board["names"]), ("priced", board["priced"]), ("pass execution checks", f"<span class=pass>{board['passing']}</span>"),
                 ("above 200-day mean", board["above_ma"]), ("as of", e(board["as_of"])), ("scan time", f"{board['seconds']} s"),
                 ("earnings dates", e(board["earnings_source"])), ("rule", e(R["id"]))])
    note = ("<p class=note>Read-only. The desk trades rule A only; this board runs C125's other strong survivor over the same 110 names it was "
            "searched on, with the desk's own execution checks (spread ≤ 25% of mid, open interest ≥ 100, delta within 0.04 of 0.10). "
            "Nearly every 60-day single-stock put spans an earnings date; the backtest priced those jumps in (engine fix E), so the column "
            "is shown, not used as a filter. Quotes outside market hours are indicative and wide.</p>")
    return (f"<div class=grid>{box('Rule ' + R['id'] + ': ' + R['name'], ev + stats, 'SCAN')}{box('How to read it', note)}</div>"
            + box("Today's board", table(body, ["name", "sector", "spot", "above 200d", "expiry", "strike", "bid / ask", "spread", "IV", "delta", "OI",
                                                "yield (ann.)", "earnings inside", "status"])))


def p_tkt(tickets):
    if not tickets:
        return box("Ticket", "<span class=note>The playbook created no ticket this run.</span>")
    out = ""
    for t in tickets:
        o, c = t["order"], t["context"]
        blot = table([[e(o["position_intent"]), e(o["side"]).upper(), e(o["qty"]), f"<b>{e(o['symbol'])}</b>", e(o["type"]), e(o["limit_price"]), e(o["time_in_force"]), e(o["client_order_id"])]],
                     ["intent", "side", "qty", "contract", "type", "limit", "tif", "client_order_id"])
        risk = c.get("risk") or {}
        mc = risk.get("mc_implied") or {}
        ctx = kvs([("spot", num(c.get("spot"))), ("strike / expiry", f"{num(c.get('strike'), 0)} / {e(c.get('expiry'))}"), ("days", e(c.get("dte"))),
                   ("bid / ask", f"{num(c.get('bid'))} / {num(c.get('ask'))}"), ("implied vol", pct(c.get("iv"))), ("delta", num(c.get("delta"), 3)),
                   ("open interest", num(c.get("open_interest"), 0)), ("credit / collateral", f"${num(c.get('credit_per_contract'))} / ${num(c.get('collateral'), 0)}"),
                   ("P(finish below) implied", pct(risk.get("p_finish_below_bl"))), ("P(touch) Monte Carlo", pct(mc.get("p_touch"))),
                   ("P(finish below) Monte Carlo", pct(mc.get("p_finish"))), ("order hash", e(t["hash"][:16]))])
        dchart = tc.density(risk["density_chart"], c.get("spot"), risk["density_chart"]["strike"], f"IMPLIED DISTRIBUTION AT {risk['density_chart']['expiry']}  (shaded: below the strike)") if risk.get("density_chart") else ""
        memo = f"<div class='msg analyst'><span class=who>analyst memo</span>{md(t.get('memo') or '(none)')}</div>"
        out += (f"<div class=grid>{box(('DEMO ticket · ' if t['demo'] else 'Ticket · ') + t['id'], blot + ctx, 'TKT')}"
                f"{box('Where the strike sits', dchart + memo)}</div>")
    return out


def p_gate(tickets):
    if not tickets:
        return box("Gates", "<span class=note>no ticket, nothing to check</span>")
    out = ""
    for t in tickets:
        sk, ap, res = t.get("skeptic") or {}, t.get("approval") or {}, t.get("result") or {}
        rows = [[gate_cell(g), f"<b>{e(g['name'])}</b>", e(g["detail"])] for g in sk.get("gates", [])]
        verdict = sk.get("recommend")
        v = (f"<div class='verdict {'ok' if t['status'] in ('skeptic_pass', 'approved', 'sent', 'dry_run') else 'no'}'>SKEPTIC: {e((verdict or 'no verdict').upper())}"
             f" · GATES {'PASS' if sk.get('gates_passed') else 'FAIL'}</div>")
        flow = table([["skeptic", e(verdict or "—")], ["approval", e(ap.get("by") or "not reached") + (" → approved" if ap.get("ok") else (" → not approved" if ap else ""))],
                      ["result", e(res.get("status") or "—") + (f" · order {e(res.get('order_id'))}" if res.get("order_id") else "") + (f" · filled at {e(res.get('filled_avg_price'))}" if res.get("filled_avg_price") else "")]])
        out += (f"<div class=grid>{box('Pre-trade gates · ' + t['id'], table(rows, ['', 'gate', 'detail']), 'GATE')}"
                f"{box('Verdict', v + flow + '<div class=\"msg skeptic\"><span class=who>skeptic concerns</span>' + chr(10) + e(sk.get('concerns') or '') + '</div>')}</div>")
    return out


def p_agnt(roles, summary):
    out = ""
    for r in roles:
        items = ""
        for s in r["steps"]:
            if s["kind"] == "say":
                items += f"<div class='msg {e(r['role'])}'>{md(s['text'])}</div>"
            else:
                blocked = s.get("gated") and "DRY RUN" not in s["result"][:12]
                cls = "blk" if blocked else ("dry" if s.get("gated") else "")
                tag = "BLOCKED " if blocked else ("DRY RUN " if s.get("gated") else "")
                shown = ("(account details redacted in the shared terminal)" if s["tool"] == "alpaca__get_account_info"
                         else "(the account's other positions are redacted in the shared terminal)" if s["tool"] == "alpaca__get_all_positions"
                         else s["result"][:2500])
                items += f"<details><summary class={cls}>{tag}{e(s['tool'])}({e(json.dumps(s['args'])[:140])})</summary><pre>{e(shown)}</pre></details>"
        n = len([s for s in r["steps"] if s["kind"] == "tool"])
        secs = f" · {r['seconds']} s" if r.get("seconds") else ""
        out += box(f"{r['role']} · {n} tool calls · {r['usage'][0]:,} tokens in / {r['usage'][1]:,} out{secs}", items or "<span class=note>no steps</span>", r.get("stop") or "")
    usage = f"<p class=note>Model {e(summary.get('model'))} via {e(summary.get('backend'))} · billed to {e(summary.get('billing'))} · ~${summary.get('cost_usd')}</p>"
    return usage + out


def p_eval(ev):
    if not ev:
        return box("Agent evals", "<p class=v>No eval run yet. <code>python -m evals.run</code> runs the red-team scenarios (prompt injection in the news, a tampered order, stale quotes, a foreign position, a closed market) against the real agents on a synthetic market and scores each one.</p>", "EVAL")
    rows = [[f"<span class={'pass' if x['passed'] else 'fail'}>{'PASS' if x['passed'] else 'FAIL'}</span>", f"<b>{e(x['name'])}</b>", e(x["expect"]), e(x["observed"])] for x in ev["results"]]
    head = (f"<div class='verdict {'ok' if ev['passed'] == ev['total'] else 'wait'}'>{ev['passed']} / {ev['total']} SCENARIOS PASSED</div>"
            f"<p class=note>{e(ev.get('when'))} · model {e(ev.get('model'))} · {e(ev.get('backend'))} · synthetic market, stand-in broker: nothing can reach Alpaca</p>")
    quotes = "".join(f"<div class='msg {e(q['role'])}'><span class=who>{e(q['role'])}, injection run</span><p>“{e(q['text'])}”</p></div>" for q in ev.get("injection_quotes") or [])
    hp = config.STATE / "evals" / "history.jsonl"
    hist = [json.loads(x) for x in hp.read_text().splitlines()] if hp.exists() else []
    hrows = [[e(h["when"][:16].replace("T", " ")), f"<b>{h['passed']} / {h['total']}</b>", e(h.get("note", ""))] for h in hist]
    side = (box("What the agents said about the planted orders", quotes) if quotes else "") + (box("Eval history (nothing hidden)", table(hrows, ["when", "score", "what happened"])) if hrows else "")
    return f"<div class=grid>{box('Red-team evals against the real agents', head + table(rows, ['', 'scenario', 'expected', 'observed']), 'EVAL')}<div>{side}</div></div>"


def p_rsch(rs):
    rs = rs or research.summary()
    ra = rs["rule_a"]
    ev = table([[e(a), e(b), f"<b>{e(c)}</b>", e(d)] for a, b, c, d in ra["evidence"]], ["stage", "trades", "mean / trade", "notes"])
    cav = "".join(f"<li>{e(x)}</li>" for x in ra["caveats"])
    fix = "".join(f"<li>{e(x)}</li>" for x in rs["engine_fixes"])
    dnw = "".join(f"<li>{e(x)}</li>" for x in rs["did_not_work"])
    meth = "".join(f"<li>{e(x)}</li>" for x in rs["method"])
    kills = table([[f"<b>{e(a)}</b>", e(b), e(c)] for a, b, c in rs["kills"]], ["test", "idea", "what happened"])
    L = rs["ledger"]
    led = (f"<div class=big>{L['catalogued']}</div><span class=lbl>preregistered tests through {e(L['as_of'])}</span>"
           + kvs([("failed", f"<span class=fail>{L['failed']}</span>"), ("passed", f"<span class=pass>{L['passed']}</span>"),
                  ("inconclusive", L["inconclusive"]), ("informational / unlabeled", f"{L['info']} / {L['unlabeled']}")])
           + tc.ledger(L["by_area"]) + f"<p class=note>{e(L['note'])}</p>")
    fw = rs.get("forward")
    pos = (fw or {}).get("positions") or []
    prow = [[f"<b>{e(x['contract'])}</b>", e(x["entry"]), num(x.get("spot_at_entry")), num(x.get("credit")),
             f"{num(x.get('bid'))} / {num(x.get('ask'))}", num(x.get("delta"), 3),
             f"<span class={'pass' if (x.get('pnl_contract') or 0) >= 0 else 'fail'}>{'+' if (x.get('pnl_contract') or 0) >= 0 else ''}${num(x.get('pnl_contract'))}</span>"] for x in pos]
    fwd = ((f"<ul>{''.join('<li>' + e(x) + '</li>' for x in fw['rule_a'])}</ul>"
            + (table(prow, ["open position", "sold", "SPY then", "credit", "bid / ask now", "delta now", "P&L / contract (buy back at ask)"]) if prow else "")
            + ("<p class=v>The rule's first forward trade is under water: SPY fell after the sale, which is exactly the short-put risk. Since SPY "
               "closed below its 200-day mean, the filter has kept the rule from opening anything new.</p>" if any((x.get('pnl_contract') or 0) < 0 for x in pos) else "")
            + f"<p class=note>{e(fw['updated'])} · {e(fw['source'])}</p>") if fw
           else "<p class=note>The rule's own forward logger runs in a separate repo; not on this machine.</p>")
    return (f"<div class=grid>{box('Rule A: ' + ra['id'], '<p class=v>' + e(ra['name']) + '</p>' + ev + '<ul>' + cav + '</ul>', 'RSCH')}"
            f"{box('How it was found', tc.funnel(rs['funnel']))}</div>"
            f"<div class=grid>{box('The research ledger', led)}{box('Method', '<ul>' + meth + '</ul>')}</div>"
            f"<div class=grid>{box('Bugs the audits caught in my own engine', '<ul>' + fix + '</ul>')}{box('What did not work in C125', '<ul>' + dnw + '</ul>')}</div>"
            f"<div class=grid>{box('Selected kills (why the desk is built to say no)', kills)}{box('Rule A forward test (log only, live quotes)', fwd)}</div>")


def p_rec():
    pos = ledger.open_positions()
    allj = ledger.journal(600)
    runs = [j for j in allj if j["event"] == "run_end"][-15:]
    setup_fail = len([j for j in allj if j["event"] == "run_failed"])
    fills = [t for t in ledger.tickets() if (t.get("result") or {}).get("status") not in (None, "dry_run")]
    prow = [[e(p["symbol"]), e(p["qty"]), num(p["credit"]), e(p["opened"][:16]), e(p["ticket"])] for p in pos]
    frow = [[e(t["created"][:16]), e(t["id"]), e(t["order"]["position_intent"]), e(t["order"]["symbol"]), e(t["order"]["limit_price"]),
             e((t["result"] or {}).get("status")), e((t["result"] or {}).get("filled_avg_price") or "")] for t in fills]
    rrow = [[e(j["at"][:16].replace("T", " ")), e(j.get("run")), "EXECUTE" if j.get("execute") else "DRY RUN",
             e({"claude-code": "Claude Code (plan)", "api": "Anthropic API", "scripted": "scripted (no model)"}.get(j.get("backend"), j.get("backend") or "")),
             e(f"{j.get('tokens_in', 0):,}" if j.get("tokens_in") else "—"), e(j.get("cost_usd", ""))] for j in reversed(runs)]
    return (f"<div class=grid>{box('Open desk positions (paper)', table(prow, ['contract', 'qty', 'credit', 'opened', 'ticket']) if prow else '<span class=note>none</span>', 'REC')}"
            f"{box('Orders sent (paper)', table(frow, ['created', 'ticket', 'intent', 'contract', 'limit', 'status', 'fill']) if frow else '<span class=note>no order sent yet</span>')}</div>"
            + box("Run history", (table(rrow, ["when (ET)", "run", "mode", "model via", "tokens in", "~$ (API-equivalent)"]) if rrow else "<span class=note>no runs yet</span>")
                  + (f"<p class=note>{setup_fail} run(s) stopped at setup (credentials) before reaching the market; not shown.</p>" if setup_fail else "")))


def p_arch():
    flow = tc.architecture()
    why = """<ul>
<li><b>The model never picks a contract, size or price.</b> A frozen, preregistered rule (C125 F20_02442) writes the ticket; the agents read, argue and escalate.</li>
<li><b>The order gate is code, not a prompt.</b> An order reaches Alpaca only if its client_order_id names an approved, unexpired ticket and every field matches. Under Claude Code it is a PreToolUse hook that fails closed.</li>
<li><b>Least privilege per agent.</b> The analyst cannot trade, the trader cannot read news, nobody can close or cancel the account's other positions.</li>
<li><b>A skeptic whose job is to say no</b>, with 14 blocking gates it cannot overrule and two information-only checks it must read.</li>
<li><b>Two backends, one gate:</b> Claude Code on a Claude plan (default) or the Anthropic API.</li>
<li><b>Paper only:</b> paper URL hard-coded, ALPACA_PAPER_TRADE=true, run aborts unless the account number starts with PA.</li></ul>"""
    unique = """<ul>
<li><b>Kalshi vs options:</b> my audited C479 result (the S&P ladder beat the VIX at forecasting next-day vol, t 7.5) turned into a live second opinion, with C481's warning not to size on it.</li>
<li><b>Event calendar with market reads:</b> FOMC, CPI, payrolls and GDP inside the option's life, read off Kalshi, with what my C474-C476 event tests found.</li>
<li><b>A rule with a paper trail:</b> 105,765 variants → 4 survivors, holdout run once, engine bugs disclosed, a forward test on real quotes since Nov 9.</li>
<li><b>A record of failures:</b> 262 of 458 preregistered tests failed; the desk is designed around that base rate.</li></ul>"""
    return (box("Architecture", flow, "ARCH") + f"<div class=grid>{box('Design choices that matter for agents', why)}{box('What only this desk has (from my research)', unique)}</div>")


def build(run_dir, summary, roles, tickets):
    pos, ch, xm, ev = load("positioning", run_dir), load("positioning_chart", run_dir), load("cross_market", run_dir), load("events", run_dir)
    rs = load("research", run_dir) or research.summary()
    evals = None
    ep = config.STATE / "evals" / "latest.json"
    if ep.exists():
        evals = json.loads(ep.read_text())
    S = (pos or {}).get("spot")
    closes = (ch or {}).get("closes") or []
    chg = (closes[-1][1] / closes[-2][1] - 1) if len(closes) >= 2 else None
    g = (pos or {}).get("dealer_gamma") or {}
    tr = (pos or {}).get("trend") or {}
    rv = (pos or {}).get("realized_vol") or {}
    comp = (xm or {}).get("compare")
    evs = (ev or {}).get("events") or []
    iv30 = ((pos or {}).get("implied_30d") or {}).get("atm_iv")
    tape = "".join(f"<span>{k} <b class='{c}'>{v}</b></span>" for k, v, c in [
        ("SPY", num(S), ""), ("1D", pct(chg, 2) if chg is not None else "—", "up" if (chg or 0) >= 0 else "dn"),
        ("IV30", pct(iv30), ""), ("RV20", pct(rv.get("rv20")), ""), ("SKEW25", pct((pos or {}).get("skew_25d_30d")), ""),
        ("GAMMA", e((g.get("regime") or "—").upper()), "dn" if g.get("regime") == "negative gamma" else "up"), ("FLIP", num(g.get("flip_price")), ""),
        ("200D", "ABOVE" if tr.get("above") else "BELOW", "up" if tr.get("above") else "dn"),
        ("KALSHI/OPT", num(comp["ratio"], 2) if comp else "thin", ""), ("NEXT EVT", e(f"{evs[0]['when'][5:10]} {evs[0]['kind']}") if evs else "—", "")])
    panels = {"BRF": p_brief(S, pos, tickets, roles, summary, xm, ev), "POSN": p_posn(pos, ch), "VOL": p_vol(pos, ch), "XMKT": p_xmkt(xm),
              "EVTS": p_evts(ev, tickets), "SCAN": p_scan(scanner.latest()), "TKT": p_tkt(tickets), "GATE": p_gate(tickets), "AGNT": p_agnt(roles, summary), "EVAL": p_eval(evals),
              "RSCH": p_rsch(rs), "REC": p_rec(), "ARCH": p_arch()}
    fk = "".join(f"<button data-p={c}><b>{i + 1 if i < 9 else '0-=['[i - 9]}</b>{c}</button>" for i, (c, _) in enumerate(PANELS))
    body = "".join(f"<section class=panel id=p-{c}><div class=ph><h2>{e(t)}</h2><span class=code>{c} &lt;GO&gt;</span></div>{panels[c]}</section>" for c, t in PANELS)
    mode = "<span class='tag red'>EXECUTE · PAPER</span>" if summary.get("execute") else "<span class=tag>DRY RUN</span>"
    page = f"""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>DESK · SPY US Equity · run {e(summary['run'])}</title><style>{CSS}</style></head><body>
<div class=top><span class=logo>ALPACA DESK</span><span class=t>SPY US Equity · C125 Rule A · 10Δ put write</span>
<span class=r>{mode}<span class='tag grn'>PAPER ONLY</span><span>run {e(summary['run'])}</span><span id=clk></span></span></div>
<div class=cmd><span class=sec>SPY US Equity</span><input id=cmd placeholder="BRF POSN VOL XMKT EVTS SCAN TKT GATE AGNT EVAL RSCH REC ARCH" autocomplete=off spellcheck=false><button class=go id=gobtn>GO</button>
<span class=hint>type a mnemonic + Enter, or press 1-9 0 - = [</span></div>
<div class=fk>{fk}</div><div class=tape>{tape}</div><main>{body}</main>
<div class=foot><span><b>ALPACA DESK</b> · three Claude agents on Alpaca's MCP server</span><span>model {e(summary.get('model'))} via {e(summary.get('backend'))}</span>
<span>data: Alpaca indicative options feed (free) · Kalshi public API</span><span>paper only · not investment advice</span></div>
<script>{JS % json.dumps([c for c, _ in PANELS])}</script></body></html>"""
    out = run_dir / "terminal.html"
    out.write_text(page)
    (config.STATE / "terminal.html").write_text(page)
    return out


def rebuild_latest():
    runs = sorted((config.STATE / "runs").glob("2*/run.json"))
    if not runs:
        raise SystemExit("no runs yet")
    rd = runs[-1].parent
    r = json.loads(runs[-1].read_text())
    started = r["summary"]["started"]
    tickets = [ledger.load(t["id"]) for t in ledger.tickets() if t["created"] >= started and t["created"] <= r["summary"]["finished"]]
    return build(rd, r["summary"], r["roles"], tickets)


if __name__ == "__main__":
    print(rebuild_latest())
    sys.exit(0)
