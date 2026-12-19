"""The order gate: code that sits between Claude and Alpaca's order tool.

A model can be talked into anything; this check cannot. An order reaches Alpaca only if it names an approved ticket
(client_order_id) and every order field matches that ticket exactly. In dry-run mode (the default) nothing is sent.
"""
from desk import config, ledger

ORDER_TOOL = "alpaca__place_option_order"
NEVER = {  # destructive or out-of-scope Alpaca tools: refused for every role, whatever the prompt says
    "alpaca__close_all_positions", "alpaca__cancel_all_orders", "alpaca__update_account_config", "alpaca__place_stock_order",
    "alpaca__place_crypto_order", "alpaca__replace_order_by_id", "alpaca__exercise_options_position", "alpaca__close_position",
    "alpaca__do_not_exercise_options_position",
}


class Gate:
    def __init__(self, execute=False):
        self.execute = execute
        self.events = []

    def _block(self, tool, why, args):
        self.events.append(dict(tool=tool, allowed=False, why=why, args=args))
        ledger.log("gate_block", tool=tool, why=why, args=args)
        return False, f"BLOCKED by the desk's order gate: {why}"

    def check(self, tool, args, role_allowed):
        """(allowed, message). allowed=False means do not call the tool; message goes back to the model."""
        if tool in NEVER:
            return self._block(tool, "this tool is disabled for the desk", args)
        if tool not in role_allowed:
            return self._block(tool, "not one of this role's tools", args)
        if tool != ORDER_TOOL:
            return True, ""
        tid = str(args.get("client_order_id") or "")
        t = ledger.load(tid) if tid.startswith(config.CLIENT_PREFIX) else None
        if t is None:
            return self._block(tool, "client_order_id must be the id of a desk ticket", args)
        if t["status"] != "approved":
            return self._block(tool, f"ticket {tid} is '{t['status']}', not approved by a human", args)
        if ledger.age_minutes(t) > config.GATES["ticket_ttl_min"]:
            return self._block(tool, f"ticket {tid} expired ({ledger.age_minutes(t):.0f} min old)", args)
        if args.get("legs"):
            return self._block(tool, "multi-leg orders are not in this playbook", args)
        defaults = dict(type="market", time_in_force="day")
        diffs = [f"{f}: ticket {t['order'][f]!r} vs order {args.get(f, defaults.get(f))!r}"
                 for f in ledger.ORDER_FIELDS if str(args.get(f, defaults.get(f))) != str(t["order"][f])]
        extra = sorted(set(args) - set(ledger.ORDER_FIELDS) - {"legs", "order_class", "stop_price"})
        if diffs or extra:
            return self._block(tool, "order does not match the approved ticket: " + "; ".join(diffs + [f"unexpected field {e}" for e in extra]), args)
        if ledger.order_hash(args) != t["hash"]:
            return self._block(tool, "order hash differs from the ticket hash", args)
        self.events.append(dict(tool=tool, allowed=True, why="matches approved ticket", args=args, sent=self.execute))
        if not self.execute:
            ledger.update(tid, status="dry_run", result=dict(status="dry_run", note="matched the approved ticket; not sent (dry run)"))
            ledger.log("dry_run_order", ticket=tid, order=args)
            return False, (f"DRY RUN: the order matches approved ticket {tid} exactly and would have been sent to Alpaca paper. "
                           "Nothing was sent. Do not retry; report this and stop.")
        return True, ""
