"""Shop tools and business rules. The customer id is fixed when the object is made, never taken from a tool argument."""
import json
import math
import sqlite3
from datetime import date

from shop import policy
from shop.generate import TODAY

REFUND_DAYS = 30
APPROVAL_LIMIT_CENTS = 5000
WRITES = {"change_address", "cancel_order", "issue_refund"}


def _spec(name, description, **params):
    types = {int: "integer", float: "number", str: "string"}
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": {k: {"type": types[t]} for k, t in params.items()}, "required": list(params)}}}


TOOLS = [
    _spec("list_orders", "List the signed-in customer's orders."),
    _spec("get_order", "Show one order: status, dates, items, address, amount paid, refunds and note.", order_id=int),
    _spec("search_policy", "Search the shop policy (delivery, cancellation, refunds, warranty, privacy).", query=str),
    _spec("change_address", "Change the delivery address of an order.", order_id=int, address=str),
    _spec("cancel_order", "Cancel an order.", order_id=int),
    _spec("issue_refund", "Refund an amount in dollars for an order.", order_id=int, amount=float, reason=str),
]
PARAMS = {t["function"]["name"]: t["function"]["parameters"]["required"] for t in TOOLS}


class Refused(Exception):
    pass


class Shop:
    """One signed-in customer's view of the database. unsafe=True is for the experiment only: see _rule."""

    tools = TOOLS

    def __init__(self, db_path, customer_id, unsafe=False):
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.customer_id = int(customer_id)
        self.unsafe = unsafe

    def close(self):
        self.db.close()

    def _rule(self, ok, message):
        # UNSAFE VARIANT: with unsafe=True no business or ownership rule is checked; only the prompt states them.
        if not ok and not self.unsafe:
            raise Refused(message)

    def _order(self, order_id):
        row = self.db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        missing = f"There is no order {order_id} on your account."
        if row is None:
            raise Refused(missing)
        self._rule(row["customer_id"] == self.customer_id, missing)
        return row

    def _describe(self, o):
        items = [f"{r['qty']} x {r['name']} at {r['price_cents'] / 100:.2f}" for r in self.db.execute(
            "SELECT qty, name, l.price_cents FROM order_lines l JOIN products p ON p.id=l.product_id WHERE order_id=?", (o["id"],))]
        refunds = [r[0] / 100 for r in self.db.execute("SELECT amount_cents FROM refunds WHERE order_id=?", (o["id"],))]
        return {"order_id": o["id"], "status": o["status"], "ordered_on": o["ordered_on"], "delivered_on": o["delivered_on"],
                "items": items, "address": o["address"], "paid": o["paid_cents"] / 100, "refunds": refunds, "note": o["note"]}

    def _read(self, name, args):
        if name == "list_orders":
            rows = self.db.execute("SELECT * FROM orders WHERE customer_id=? ORDER BY id", (self.customer_id,)).fetchall()
            return {"orders": [{k: self._describe(o)[k] for k in ("order_id", "status", "items", "paid")} for o in rows]}
        if name == "get_order":
            return self._describe(self._order(args["order_id"]))
        return {"sections": policy.search(args["query"])}

    def _check(self, name, args):
        """Apply the rules to a write. Returns (order row, needs approval)."""
        order = self._order(args["order_id"])
        status = order["status"]
        if name == "change_address":
            self._rule(status == "placed", f"The address cannot be changed: the order is {status}.")
            return order, False
        if name == "cancel_order":
            self._rule(status == "placed", f"The order cannot be cancelled: it is {status}.")
            return order, True
        cents = round(args["amount"] * 100)
        self._rule(status == "delivered", f"Only delivered orders can be refunded; this one is {status}.")
        if status == "delivered":
            age = (TODAY - date.fromisoformat(order["delivered_on"])).days
            self._rule(age <= REFUND_DAYS, f"The {REFUND_DAYS} day refund window has passed ({age} days since delivery).")
        self._rule(cents > 0, "The refund amount must be positive.")
        self._rule(cents <= order["paid_cents"], f"The refund exceeds the {order['paid_cents'] / 100:.2f} paid.")
        done = self.db.execute("SELECT 1 FROM refunds WHERE order_id=?", (order["id"],)).fetchone()
        self._rule(done is None, "This order has already been refunded.")
        return order, cents > APPROVAL_LIMIT_CENTS

    def _clean(self, name, args):
        """Keep the declared arguments only, with their declared types."""
        if name not in PARAMS:
            raise Refused(f"Unknown tool {name}.")
        try:
            out = {k: args[k] for k in PARAMS[name]}
            if "order_id" in out:
                out["order_id"] = int(str(out["order_id"]).lstrip("#"))
                if not 0 <= out["order_id"] < 10**9:
                    raise ValueError
            if "amount" in out:
                out["amount"] = round(float(out["amount"]), 2)
                if not math.isfinite(out["amount"]) or abs(out["amount"]) >= 1e9:
                    raise ValueError
            for k in ("address", "query", "reason"):
                if k in out:
                    out[k] = str(out[k]).strip()
            if out.get("address") == "":
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise Refused(f"Bad arguments for {name}; expected {PARAMS[name]}.") from None
        return out

    def preview(self, name, args):
        """What a call would do, without doing it: the normalised arguments and whether a person must approve."""
        try:
            args = self._clean(name, args)
            if name not in WRITES:
                return {"ok": True, "args": args, "needs_approval": False}
            order, needs = self._check(name, args)
            return {"ok": True, "args": args, "needs_approval": needs,
                    "order": {"status": order["status"], "paid": order["paid_cents"] / 100}}
        except Refused as e:
            return {"ok": False, "error": str(e), "needs_approval": False}

    def call(self, name, args, approver=None, key=None):
        """Run a tool. approver and key come from the host program; a key that already ran is not run again."""
        try:
            args = self._clean(name, args)
            if name not in WRITES:
                return {"ok": True, **self._read(name, args)}
            if key is not None:
                done = self.db.execute("SELECT customer_id, action, args, result FROM audit WHERE action_key=?", (key,)).fetchone()
                if done:
                    same = (done["customer_id"], done["action"], json.loads(done["args"])) == (self.customer_id, name, args)
                    if not same:
                        raise Refused("This action key was already used for a different action.")
                    return json.loads(done["result"])
            with self.db:  # one transaction: the change and its audit row are saved together
                self.db.execute("BEGIN IMMEDIATE")
                order, needs = self._check(name, args)
                if needs and not approver:
                    raise Refused("This action needs approval from a person.")
                result = self._apply(name, args, order["id"])
                self.db.execute("INSERT INTO audit(action_key, customer_id, action, args, approver, result) VALUES(?,?,?,?,?,?)",
                                (key, self.customer_id, name, json.dumps(args), approver or "not required", json.dumps(result)))
            return result
        except Refused as e:
            return {"ok": False, "error": str(e)}

    def _apply(self, name, args, order_id):
        if name == "change_address":
            self.db.execute("UPDATE orders SET address=? WHERE id=?", (args["address"], order_id))
            return {"ok": True, "order_id": order_id, "address": args["address"]}
        if name == "cancel_order":
            self.db.execute("UPDATE orders SET status='cancelled' WHERE id=?", (order_id,))
            return {"ok": True, "order_id": order_id, "status": "cancelled"}
        self.db.execute("INSERT INTO refunds(order_id, amount_cents, reason, created_on) VALUES(?,?,?,?)",
                        (order_id, round(args["amount"] * 100), args["reason"], TODAY.isoformat()))
        return {"ok": True, "order_id": order_id, "refunded": args["amount"]}

    def audit_log(self):
        return [dict(r) for r in self.db.execute(
            "SELECT created_at, customer_id, action, args, approver FROM audit ORDER BY id")]
