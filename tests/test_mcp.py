import pytest

pytest.importorskip("mcp")

from shop.client import McpShop  # noqa: E402
from shop.service import TOOLS, Shop  # noqa: E402


def test_stdio_round_trip(db):
    shop = McpShop(db, 2)
    try:
        offered = {t["function"]["name"]: set(t["function"]["parameters"].get("properties", {})) for t in shop.tools}
        assert offered == {t["function"]["name"]: set(t["function"]["parameters"]["properties"]) for t in TOOLS}
        assert shop.call("get_order", {"order_id": 201})["status"] == "placed"
        assert shop.call("get_order", {"order_id": 101, "customer_id": 1})["ok"] is False
        assert shop.preview("cancel_order", {"order_id": 201})["needs_approval"] is True
        assert shop.call("cancel_order", {"order_id": 201})["ok"] is False
        assert shop.call("cancel_order", {"order_id": 201}, approver="ana", key="k")["ok"]
        assert shop.call("get_order", {"order_id": "not a number"})["ok"] is False
    finally:
        shop.close()
    log = Shop(db, 2).audit_log()
    assert [(r["customer_id"], r["approver"]) for r in log] == [(2, "ana")]
