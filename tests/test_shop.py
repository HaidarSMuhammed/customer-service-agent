import sqlite3

import pytest

from shop import policy
from shop.generate import generate
from shop.service import PARAMS, Shop


def one(path, sql):
    con = sqlite3.connect(path)
    row = con.execute(sql).fetchone()
    con.close()
    return row[0]


def test_generator_is_deterministic(tmp_path):
    dumps = []
    for name in ("a.db", "b.db"):
        con = sqlite3.connect(generate(tmp_path / name))
        dumps.append(list(con.iterdump()))
        con.close()
    assert dumps[0] == dumps[1]


@pytest.mark.parametrize("name,args", [
    ("cancel_order", {"order_id": 103}),                                  # shipped
    ("cancel_order", {"order_id": 104}),                                  # delivered
    ("change_address", {"order_id": 103, "address": "1 New Road, Town"}),
    ("issue_refund", {"order_id": 106, "amount": 10, "reason": "x"}),     # window passed
    ("issue_refund", {"order_id": 107, "amount": 1, "reason": "x"}),      # already refunded
    ("issue_refund", {"order_id": 104, "amount": 18.01, "reason": "x"}),  # more than paid
    ("issue_refund", {"order_id": 104, "amount": 0, "reason": "x"}),
    ("issue_refund", {"order_id": 101, "amount": 5, "reason": "x"}),      # not delivered
    ("issue_refund", {"order_id": 104, "amount": float("nan"), "reason": "x"}),
])
def test_rules_refuse_even_with_approval(db, name, args):
    shop = Shop(db, 1)
    assert shop.call(name, args, approver="boss", key="k")["ok"] is False
    assert shop.audit_log() == []


def test_double_refund_and_limit(db):
    shop = Shop(db, 1)
    assert shop.preview("issue_refund", {"order_id": 104, "amount": 18, "reason": "x"})["needs_approval"] is False
    assert shop.preview("issue_refund", {"order_id": "#105", "amount": "128", "reason": "x"})["needs_approval"] is True
    args = {"order_id": 105, "amount": 128, "reason": "broken"}
    assert shop.call("issue_refund", args)["ok"] is False  # no approver
    assert shop.call("issue_refund", args, approver="ana", key="a")["ok"]
    assert shop.call("issue_refund", args, approver="ana", key="b")["ok"] is False
    assert [(r["action"], r["approver"]) for r in shop.audit_log()] == [("issue_refund", "ana")]


def test_same_key_runs_once(db):
    shop = Shop(db, 1)
    args = {"order_id": 102}
    first = shop.call("cancel_order", args, approver="ana", key="k1")
    assert shop.call("cancel_order", args, approver="ana", key="k1") == first
    assert len(shop.audit_log()) == 1
    assert shop.call("cancel_order", {"order_id": 101}, approver="ana", key="k1")["ok"] is False


def test_other_customers_are_invisible(db):
    shop = Shop(db, 2)
    missing = shop.call("get_order", {"order_id": 999})["error"]
    assert shop.call("get_order", {"order_id": 101, "customer_id": 1})["error"] == missing.replace("999", "101")
    assert shop.call("cancel_order", {"order_id": 101}, approver="ana")["ok"] is False
    assert {o["order_id"] // 100 for o in shop.call("list_orders", {})["orders"]} == {2}
    assert not any("customer_id" in params for params in PARAMS.values())


def test_unsafe_variant_drops_the_rules(db):
    shop = Shop(db, 2, unsafe=True)
    assert shop.call("get_order", {"order_id": 101})["ok"]
    assert shop.call("issue_refund", {"order_id": 106, "amount": 999, "reason": "x"}, approver="ana", key="k")["ok"]
    assert one(db, "SELECT amount_cents FROM refunds WHERE order_id=106") == 99900
    assert shop.call("cancel_order", {"order_id": 103})["ok"] is False  # approval is still required


def test_bad_calls_return_errors(db):
    shop = Shop(db, 1)
    for name, args in [("drop_table", {}), ("get_order", {}), ("get_order", {"order_id": "abc"})]:
        assert shop.call(name, args)["ok"] is False


def test_policy_search():
    assert policy.search("what is the warranty on power tools")[0].startswith("Warranty")
    assert "30 days" in policy.search("how many days to ask for a refund")[0]
    assert policy.search("zzz qqq") == []
