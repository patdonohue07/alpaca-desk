"""Inline SVG charts in the terminal's palette (black, amber, white, green/red, cyan). Each function returns an <svg> string."""
import io
import math

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

BG, AMB, AMB2, WHT, GRY, DIM, GRN, RED, CYN = "#000000", "#ff9e1b", "#ffc46b", "#ececec", "#8c8c8c", "#262626", "#21c96b", "#ff4b4b", "#38bdf8"
plt.rcParams.update({"svg.fonttype": "none", "font.family": "monospace", "font.size": 9, "axes.edgecolor": DIM, "axes.labelcolor": GRY,
                     "xtick.color": GRY, "ytick.color": GRY, "axes.facecolor": BG, "figure.facecolor": BG, "grid.color": "#1c1c1c",
                     "axes.grid": True, "grid.linewidth": 0.6, "axes.titlecolor": AMB, "axes.titlesize": 9, "axes.titleweight": "bold",
                     "axes.titlelocation": "left", "legend.frameon": False, "legend.fontsize": 8, "legend.labelcolor": GRY})


def _svg(fig):
    b = io.StringIO()
    fig.savefig(b, format="svg", facecolor=BG, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig)
    s = b.getvalue()
    return s[s.index("<svg"):]


def _fig(w=7.6, h=2.6):
    fig, ax = plt.subplots(figsize=(w, h))
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    return fig, ax


def walls(ch, band=0.12):
    S = ch["spot"]
    co = {float(k): v for k, v in ch["call_oi"].items()}
    po = {float(k): v for k, v in ch["put_oi"].items()}
    ks = sorted(k for k in set(co) | set(po) if abs(k / S - 1) <= band)
    fig, ax = _fig()
    ax.bar(ks, [co.get(k, 0) / 1e3 for k in ks], width=0.9, color=GRN, alpha=0.85, label="call OI (k)")
    ax.bar(ks, [-po.get(k, 0) / 1e3 for k in ks], width=0.9, color=RED, alpha=0.85, label="put OI (k)")
    ax.axvline(S, color=WHT, lw=1)
    ax.text(S, ax.get_ylim()[1] * 0.92, f" SPOT {S:.2f}", color=WHT, fontsize=8)
    ax.set_title("OPEN INTEREST BY STRIKE  (calls up, puts down, thousands)")
    ax.legend(loc="lower left")
    return _svg(fig)


def gamma(ch, band=0.12):
    S = ch["spot"]
    g = {float(k): v for k, v in (ch.get("gex") or {}).items()}
    ks = sorted(k for k in g if abs(k / S - 1) <= band)
    fig, ax = _fig()
    ax.bar(ks, [g[k] / 1e9 for k in ks], width=0.9, color=[GRN if g[k] > 0 else RED for k in ks], alpha=0.8)
    ax.set_ylabel("$bn / 1% by strike")
    ax.axvline(S, color=WHT, lw=1)
    p = ch.get("profile")
    if p:
        ax2 = ax.twinx()
        x = np.array(p["x"])
        m = np.abs(x / S - 1) <= band
        ax2.plot(x[m], np.array(p["gex"])[m] / 1e9, color=AMB, lw=1.6)
        ax2.axhline(0, color=DIM, lw=0.8)
        ax2.tick_params(colors=AMB)
        ax2.set_ylabel("total if spot moved here", color=AMB)
        ax2.grid(False)
        for s in ("top",):
            ax2.spines[s].set_visible(False)
    if ch.get("flip"):
        ax.axvline(ch["flip"], color=AMB, ls="--", lw=1)
        ax.text(ch["flip"], ax.get_ylim()[0] * 0.9, f" FLIP {ch['flip']:.1f}", color=AMB, fontsize=8)
    ax.set_title("ESTIMATED DEALER GAMMA  (assumes dealers long calls, short puts)")
    return _svg(fig)


def term(ch, rv20=None, rv90=None):
    t = [(d, v) for _, d, v in ch.get("term") or [] if d >= 1]
    fig, ax = _fig(7.6, 2.4)
    if t:
        ax.plot([d for d, _ in t], [100 * v for _, v in t], color=AMB, lw=1.6, marker="o", ms=3)
    for v, lab, c in ((rv20, "RV20", CYN), (rv90, "RV90", GRY)):
        if v:
            ax.axhline(100 * v, color=c, ls="--", lw=1)
            ax.text(ax.get_xlim()[1], 100 * v, f" {lab} {100 * v:.1f}", color=c, fontsize=8, va="center")
    ax.set_xlabel("days to expiry")
    ax.set_ylabel("ATM implied vol %")
    ax.set_title("ATM TERM STRUCTURE vs REALIZED")
    return _svg(fig)


def density(d, spot, strike=None, title=None):
    K = np.array(d["K"])
    fig, ax = _fig(7.6, 2.5)
    ax.plot(K, d["dens"], color=AMB, lw=1.8, label="option-implied (Breeden-Litzenberger)")
    ax.plot(K, d["logn"], color=WHT, lw=0.9, ls="--", label=f"lognormal at ATM IV {100 * d['atm_iv']:.1f}%")
    ax.axvline(spot, color=WHT, lw=1)
    if strike:
        m = K <= strike
        ax.fill_between(K[m], np.array(d["dens"])[m], color=RED, alpha=0.45, label=f"below {strike:g}")
        ax.axvline(strike, color=RED, lw=1)
    ax.set_yticks([])
    ax.set_title(title or f"IMPLIED DISTRIBUTION  {d['expiry']}")
    ax.legend(loc="upper left")
    return _svg(fig)


def price(closes, ma_n=200):
    d = [c for _, c in closes]
    x = np.arange(len(d))
    fig, ax = _fig(7.6, 2.3)
    ax.plot(x, d, color=WHT, lw=1.2, label="SPY close")
    if len(d) >= ma_n:
        ma = np.convolve(d, np.ones(ma_n) / ma_n, mode="valid")
        ax.plot(x[ma_n - 1:], ma, color=AMB, lw=1.4, label=f"{ma_n}-day mean (rule A filter)")
    step = max(1, len(closes) // 6)
    ax.set_xticks(x[::step])
    ax.set_xticklabels([closes[i][0][2:] for i in range(0, len(closes), step)])
    ax.set_title("SPY vs ITS 200-DAY MEAN  (rule A trades only above it)")
    ax.legend(loc="upper left")
    return _svg(fig)


def funnel(rows):
    fig, ax = plt.subplots(figsize=(7.6, 3.3))
    labs = [r[0] for r in rows][::-1]
    vals = [r[1] for r in rows][::-1]
    y = np.arange(len(rows))
    ax.barh(y, [math.log10(v) for v in vals], color=[AMB if i else GRN for i in range(len(rows))], alpha=0.9)
    for i, v in enumerate(vals):
        ax.text(math.log10(v) + 0.05, i, f"{v:,}", color=WHT, va="center", fontsize=8)
    ax.set_yticks(y)
    ax.set_yticklabels(labs, fontsize=8.5, color=AMB2)
    ax.set_xticks([])
    for s in ("top", "right", "bottom"):
        ax.spines[s].set_visible(False)
    ax.grid(False)
    ax.set_title("C125 SEARCH FUNNEL  (log scale)")
    return _svg(fig)


def ledger(by_area):
    areas = list(by_area)
    fig, ax = plt.subplots(figsize=(7.6, 2.6))
    y = np.arange(len(areas))
    left = np.zeros(len(areas))
    for key, col in (("FAIL", RED), ("PASS", GRN), ("INCONCLUSIVE", AMB), ("INFO", CYN), ("UNLABELED", DIM)):
        v = np.array([by_area[a].get(key, 0) for a in areas], float)
        ax.barh(y, v, left=left, color=col, label=key.lower(), height=0.7)
        left += v
    ax.set_yticks(y)
    ax.set_yticklabels(areas, color=AMB2, fontsize=8)
    ax.invert_yaxis()
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.set_title("458 PREREGISTERED TESTS BY AREA AND VERDICT")
    ax.legend(ncol=5, loc="upper center", bbox_to_anchor=(0.5, -0.1), fontsize=7.5)
    return _svg(fig)


def xmkt(c):
    fig, ax = plt.subplots(figsize=(7.6, 1.6))
    vals = [c["kalshi_move_pct"], c["options_move_pct"]]
    ax.barh([1, 0], vals, color=[CYN, AMB], height=0.55)
    ax.set_yticks([1, 0])
    ax.set_yticklabels(["Kalshi S&P ladder", "SPY options"], color=AMB2)
    for i, v in zip([1, 0], vals):
        ax.text(v, i, f" ±{v:.2f}%", color=WHT, va="center", fontsize=9)
    ax.set_xticks([])
    for s in ("top", "right", "bottom"):
        ax.spines[s].set_visible(False)
    ax.grid(False)
    ax.set_title(f"1-SD MOVE TO THE {c['close_time'][:10]} CLOSE")
    return _svg(fig)


def architecture():
    """The desk's flow as a hand-drawn SVG (no matplotlib): two MCP servers on top, the agent pipeline below."""
    W, H = 1360, 330

    def box(x, y, w, h, title, sub, col=AMB, fill="#0d0d0d", tcol=WHT):
        return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="3" fill="{fill}" stroke="{col}" stroke-width="1.4"/>'
                f'<text x="{x + w / 2}" y="{y + 22}" fill="{tcol}" font-size="14" font-weight="700" text-anchor="middle">{title}</text>'
                + "".join(f'<text x="{x + w / 2}" y="{y + 42 + 16 * i}" fill="{GRY}" font-size="11.5" text-anchor="middle">{line}</text>' for i, line in enumerate(sub)))

    def arrow(x1, y1, x2, y2, col=AMB, label=""):
        mid = f'<text x="{(x1 + x2) / 2}" y="{min(y1, y2) - 6}" fill="{GRY}" font-size="11" text-anchor="middle">{label}</text>' if label else ""
        return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{col}" stroke-width="1.6" marker-end="url(#ah)"/>' + mid

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}"><defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" '
             f'markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="{AMB}"/></marker></defs>',
             box(20, 14, 600, 74, "Alpaca MCP server v2 (official, paper)", ["clock · account · positions · quotes · news · place_option_order"], col=CYN),
             box(740, 14, 600, 74, "desk MCP server (this repo)", ["positioning · Kalshi vs options · events · research", "playbook (rule A) · tickets · gates · review"])]
    y, gap = 200, 34
    spec = [("ANALYST", ["Claude · reads market", "writes the memo"], AMB, "#0d0d0d", 170, True),
            ("PLAYBOOK", ["frozen rule A (code)", "writes ticket + hash"], GRN, "#0d0d0d", 180, False),
            ("SKEPTIC", ["Claude · 14 gates", "proceed or veto"], RED, "#0d0d0d", 160, True),
            ("HUMAN", ["approves y/N", "on the ticket card"], WHT, "#0d0d0d", 150, False),
            ("TRADER", ["Claude · copies the", "ticket, one attempt"], AMB, "#0d0d0d", 170, True),
            ("ORDER GATE", ["code / PreToolUse hook", "exact match or block"], RED, "#1a0505", 190, False),
            ("ALPACA", ["paper account", "PA... only"], CYN, "#0d0d0d", 120, False)]
    x, bus = 10, 150
    parts.append(f'<line x1="20" y1="{bus}" x2="1340" y2="{bus}" stroke="{DIM}" stroke-width="1.2" stroke-dasharray="5 4"/>'
                 f'<text x="680" y="{bus - 8}" fill="{GRY}" font-size="11" text-anchor="middle">MCP tool calls · each agent sees only its own tools</text>')
    for sx in (320, 1040):
        parts.append(f'<line x1="{sx}" y1="88" x2="{sx}" y2="{bus}" stroke="{DIM}" stroke-width="1.2" stroke-dasharray="5 4"/>')
    for k, (t, sub, col, fill, w, agent) in enumerate(spec):
        parts.append(box(x, y, w, 92, t, sub, col=col, fill=fill))
        if agent:
            parts.append(f'<line x1="{x + w / 2}" y1="{y}" x2="{x + w / 2}" y2="{bus}" stroke="{DIM}" stroke-width="1.2" stroke-dasharray="5 4"/>')
        if k < len(spec) - 1:
            parts.append(arrow(x + w + 2, y + 46, x + w + gap - 2, y + 46))
        x += w + gap
    parts.append(f'<text x="20" y="{H - 6}" fill="{GRY}" font-size="11">dashed: tool access (each agent gets only its own tools) · '
                 f'the model never sets a contract, size or price · the gate fails closed</text></svg>')
    return "".join(parts)


def ladder_book(book, title):
    """A Kalshi range ladder: each bucket's bid-ask as a bar; buckets with no bid in grey (they carry zero mass in the decoder)."""
    fig, ax = _fig(7.6, 2.4)
    for lo, b, a in book:
        ax.bar(lo, max(a - b, 0.002), bottom=b, width=18, color=AMB if b > 0 else DIM, alpha=0.9)
        if b > 0:
            ax.plot([lo - 9, lo + 9], [(a + b) / 2] * 2, color=WHT, lw=1)
    ax.set_ylabel("price ($)")
    ax.set_title(title)
    return _svg(fig)
