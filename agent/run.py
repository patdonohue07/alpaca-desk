"""One desk run: analyst -> skeptic -> human approval -> trader -> report. Paper only; dry run unless --execute.

  python -m agent.run                  # dry run: everything except sending the order
  python -m agent.run --execute        # send approved orders to Alpaca paper
  python -m agent.run --demo           # allow an off-schedule ticket (labelled DEMO, never counted in the forward record)
  python -m agent.run --approve policy # unattended: approve tickets that pass every gate and the skeptic (not demo tickets)
  python -m agent.run --backend api    # use the Anthropic API (API credits) instead of Claude Code on your Claude plan
"""
import argparse
import asyncio
import json
import os
import sys
from types import SimpleNamespace

from desk import config, ledger, snapshot, terminal
from desk.alpaca_data import now_et

from . import cc_backend as cc
from . import llm as llm_mod
from .gate import ORDER_TOOL, Gate
from .hub import Hub, unwrap
from .roles import ROLES


async def run_role(role, prompt, hub, gate, model, max_turns=14):
    import time
    t0 = time.time()
    out = await _run_role(role, prompt, hub, gate, model, max_turns)
    out["seconds"] = round(time.time() - t0, 1)
    return out


async def _run_role(role, prompt, hub, gate, model, max_turns=14):
    spec = ROLES[role]
    tools = hub.tools(spec.tools)
    messages = [{"role": "user", "content": prompt}]
    out = dict(role=role, steps=[], final="", usage=[0, 0], stop=None)
    for _ in range(max_turns):
        resp = model(system=spec.system, tools=tools, messages=messages, effort=spec.effort, role=role)
        out["usage"][0] += getattr(resp.usage, "input_tokens", 0) or 0
        out["usage"][1] += getattr(resp.usage, "output_tokens", 0) or 0
        out["stop"] = resp.stop_reason
        if resp.stop_reason == "refusal":
            out["final"] = "(the model declined this request)"
            break
        messages.append({"role": "assistant", "content": resp.content})
        for b in resp.content:
            if b.type == "text" and b.text.strip():
                out["steps"].append(dict(kind="say", text=b.text))
                out["final"] = b.text
        if resp.stop_reason == "pause_turn":
            continue
        uses = [b for b in resp.content if b.type == "tool_use"]
        if not uses:
            break
        results = []
        for u in uses:
            ok, msg = gate.check(u.name, u.input, spec.tools)
            if ok:
                text, err = await hub.call(u.name, u.input)
                if u.name == ORDER_TOOL:
                    o = unwrap(text) or {}
                    ledger.update(u.input["client_order_id"], status="sent" if not err else "send_failed",
                                  result=dict(status=o.get("status", "error" if err else "sent"), order_id=o.get("id"), raw=text[:800]))
                    ledger.log("order_sent", ticket=u.input["client_order_id"], error=err, status=o.get("status"))
            else:
                text, err = msg, not msg.startswith("DRY RUN")
            out["steps"].append(dict(kind="tool", tool=u.name, args=u.input, result=text[:2500], error=err, gated=not ok))
            results.append({"type": "tool_result", "tool_use_id": u.id, "content": text[:12000] or "(empty)", "is_error": err})
        messages.append({"role": "user", "content": results})
    return out


def approve(t, mode):
    o, c = t["order"], t["context"]
    card = (f"\n=== TICKET {t['id']} ({'DEMO, off-rule' if t['demo'] else 'on rule'}) ===\n"
            f"{o['position_intent']} {o['qty']} x {o['symbol']} limit {o['limit_price']} ({o['time_in_force']})\n"
            f"spot {c.get('spot')}  strike {c.get('strike')}  expiry {c.get('expiry')}  delta {c.get('delta')}  collateral ${c.get('collateral', 0):,.0f}\n"
            f"skeptic: {(t.get('skeptic') or {}).get('recommend')}  gates passed: {(t.get('skeptic') or {}).get('gates_passed')}\n"
            f"concerns: {((t.get('skeptic') or {}).get('concerns') or '')[:600]}\n")
    if mode == "ask":
        print(card, flush=True)
        ok, by = input("Approve this PAPER order? [y/N] ").strip().lower() in ("y", "yes"), "human (terminal)"
    elif mode == "web":
        from .approve_web import ask
        print(card, flush=True)
        ok, by = ask(t), "human (approval card)"
    elif mode == "yes":
        ok, by = True, os.environ.get("DESK_APPROVED_BY") or "human (--approve yes on the command line)"
    elif mode == "policy":
        ok, by = (not t["demo"]), "policy (all gates + skeptic passed; demo tickets need a human)"
    else:
        ok, by = False, "rejected (--approve no)"
    ledger.update(t["id"], status="approved" if ok else "rejected", approval=dict(ok=ok, by=by, at=now_et().isoformat(timespec="seconds")))
    ledger.log("approval", ticket=t["id"], ok=ok, by=by)
    return ok


class StageError(Exception):
    def __init__(self, role, why):
        super().__init__(why)
        self.role, self.why = role, why


async def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--execute", action="store_true", help="send approved orders to Alpaca paper (default: dry run)")
    ap.add_argument("--approve", choices=["ask", "web", "yes", "policy", "no"], default="ask",
                    help="ask: y/N in this terminal; web: an approval card in the browser; yes: approve on the command line; policy; no")
    ap.add_argument("--demo", action="store_true", help="allow an off-schedule DEMO ticket")
    ap.add_argument("--fake", action="store_true", help="scripted model instead of Claude (offline plumbing test)")
    ap.add_argument("--backend", choices=["claude-code", "api"],
                    default=os.environ.get("DESK_BACKEND") or ("claude-code" if cc.find_bin() else "api"),
                    help="claude-code: agents run through Claude Code on your Claude plan; api: Anthropic API (needs API credits)")
    ap.add_argument("--scan", action="store_true", help="also run the scout over the 110-stock board (read-only)")
    ap.add_argument("--model", default=None, help=f"default: {cc.MODEL} (claude-code) / {llm_mod.MODEL} (api)")
    a = ap.parse_args(argv)

    run_id = now_et().strftime("%Y%m%d-%H%M%S")
    os.environ["DESK_RUN_ID"] = run_id
    os.environ["DESK_ALLOW_DEMO"] = "1" if a.demo else "0"
    config.STATE.mkdir(parents=True, exist_ok=True)
    started = now_et().isoformat(timespec="seconds")
    if a.fake:
        from .scripts import PLANS
        model, backend = llm_mod.Scripted(PLANS), "scripted"
    elif a.backend == "api":
        model, backend = llm_mod.Claude(a.model or llm_mod.MODEL), "api"
        print(f"[{run_id}] Claude via the Anthropic API; credentials: {model.source()}", flush=True)
    else:
        binary, backend = cc.find_bin(), "claude-code"
        if not binary:
            raise SystemExit("[desk] No Claude Code found. Install Claude Code, or use --backend api.")
        st = cc.auth_status(binary)
        if not st.get("loggedIn"):
            print("[desk] Claude Code is not signed in to your Claude plan yet. Run this once, then try again:\n"
                  f"  {config.ROOT}/bin/claude-login", file=sys.stderr, flush=True)
            raise SystemExit(2)
        model = SimpleNamespace(model=a.model or cc.MODEL)
        print(f"[{run_id}] Claude via Claude Code on your Claude plan ({st.get('authMethod')}); model {model.model}", flush=True)
    gate = Gate(execute=a.execute)
    ledger.log("run_start", run=run_id, execute=a.execute, approve=a.approve, demo=a.demo, model=model.model, backend=backend)
    try:
        return await _run(a, model, gate, run_id, started, backend)
    except StageError as e:
        ledger.log("run_failed", run=run_id, role=e.role, why=e.why)
        print(f"[desk] stopped in the {e.role} step: {e.why}", file=sys.stderr, flush=True)
        raise SystemExit(2)
    except Exception as e:  # noqa: BLE001 - turn API failures into one readable line
        why = None if backend != "api" else llm_mod.explain(e)
        if why is None:
            raise
        ledger.log("run_failed", run=run_id, error=type(e).__name__, why=why)
        print(f"[desk] stopped before any order: {why}", file=sys.stderr, flush=True)
        raise SystemExit(2)


async def _run(a, model, gate, run_id, started, backend):
    roles_out, approvals = [], []

    async def play(role, prompt, hub):
        if backend == "claude-code":
            out = await asyncio.to_thread(cc.run_role, role, prompt, model.model, a.execute)
            roles_out.append(out)
            if out.get("error"):
                why = f"Claude Code reported: {out['error']}"
                if "credit balance" in out["error"].lower() or "not logged in" in out["error"].lower():
                    why += (". Claude Code is not using your Claude plan: with no login of its own it falls back to the `ant` Console "
                            f"sign-in, which bills API credits. Sign it in to your plan once: {config.ROOT}/bin/claude-login")
                raise StageError(role, why)
            return out
        out = await run_role(role, prompt, hub, gate, model)
        roles_out.append(out)
        return out

    async with Hub() as hub:
        acct = unwrap((await hub.call("alpaca__get_account_info", {}))[0]) or {}
        if not str(acct.get("account_number", "")).startswith("PA"):
            raise SystemExit("Refusing to run: the Alpaca account is not a paper account")
        print(f"[{run_id}] paper account OK; mode {'EXECUTE (paper)' if a.execute else 'DRY RUN'}", flush=True)
        an = await play("analyst", f"Run the desk for {now_et():%A %Y-%m-%d %H:%M} ET.", hub)
        print(f"[analyst] {an['final'][:400]}", flush=True)
        if a.scan:
            sc = await play("scout", "Read today's 110-stock board and write the note.", hub)
            print(f"[scout] {sc['final'][:400]}", flush=True)
        for t in [x for x in ledger.tickets() if x["created"] >= started and x["status"] == "proposed"]:
            sk = await play("skeptic", f"Review ticket {t['id']}.", hub)
            print(f"[skeptic] {sk['final'][:400]}", flush=True)
            t = ledger.load(t["id"])
            if t["status"] != "skeptic_pass":
                print(f"[desk] ticket {t['id']} stopped: {t['status']}", flush=True)
                continue
            if not approve(t, a.approve):
                approvals.append((t["id"], False))
                continue
            approvals.append((t["id"], True))
            tr = await play("trader", f"Place ticket {t['id']}.", hub)
            print(f"[trader] {tr['final'][:300]}", flush=True)
            t = ledger.load(t["id"])
            if a.execute and (t.get("result") or {}).get("status") not in (None, "dry_run", "error"):
                st = unwrap((await hub.call("alpaca__get_order_by_client_id", {"client_order_id": t["id"]}))[0]) or {}
                if st.get("status"):
                    ledger.update(t["id"], result=dict(t["result"], status=st["status"], filled_avg_price=st.get("filled_avg_price"),
                                                       filled_qty=st.get("filled_qty")))
    tin = sum(r["usage"][0] for r in roles_out)
    tout = sum(r["usage"][1] for r in roles_out)
    if backend == "claude-code":
        cost = round(sum(r.get("cost_usd") or 0 for r in roles_out), 4)
        billing = "your Claude plan, via Claude Code (cost is Claude Code's API-equivalent estimate, not a charge)"
        events = [dict(tool=s["tool"], allowed=not s["gated"], why=s["result"][:300]) for r in roles_out for s in r["steps"]
                  if s["kind"] == "tool" and (s["gated"] or s["tool"] == ORDER_TOOL)]
    else:
        cost, events = round(llm_mod.cost(model.model, tin, tout), 4), gate.events
        billing = "Anthropic API credits" if backend == "api" else "none (scripted model)"
    summary = dict(run=run_id, started=started, finished=now_et().isoformat(timespec="seconds"), execute=a.execute, approve=a.approve, demo=a.demo,
                   model=model.model, backend=backend, billing=billing, tokens_in=tin, tokens_out=tout, cost_usd=cost,
                   gate_events=events, approvals=approvals)
    run_dir = config.STATE / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "run.json").write_text(json.dumps(dict(summary=summary, roles=roles_out), indent=1, default=llm_mod.block_dict))
    ledger.log("run_end", **{k: v for k, v in summary.items() if k != "gate_events"})
    for name, fill in (("positioning", lambda: snapshot.positioning()), ("cross_market", snapshot.cross_market), ("events", snapshot.events),
                       ("research", snapshot.research_record)):
        if snapshot.load(name, run_dir) is None:      # complete the snapshot even if an agent skipped a tool
            try:
                fill()
            except Exception as ex:  # noqa: BLE001 - a missing panel must not lose the run record
                print(f"[desk] {name} snapshot failed: {ex}", file=sys.stderr, flush=True)
    path = terminal.build(run_dir, summary, roles_out, [ledger.load(t["id"]) for t in ledger.tickets() if t["created"] >= started])
    print(f"[desk] report: {path}  (tokens in {tin:,} / out {tout:,}; billed to {billing.split(' (')[0]}; ~${cost})", flush=True)
    return summary


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
