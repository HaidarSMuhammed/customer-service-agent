"""MCP server (stdio) for the shop tools.

Environment: SHOP_DB, SHOP_CUSTOMER_ID (the signed-in customer), SHOP_UNSAFE=1 (experiment only).
The host program sends approver, key and preview in the request's _meta, which a model cannot write.
"""
import json
import os

from mcp.server.fastmcp import Context, FastMCP

from shop.service import Shop

mcp = FastMCP("copperwren-shop", log_level="WARNING")
shop = None


def _run(ctx, name, **args):
    meta = ctx.request_context.meta
    if getattr(meta, "preview", False):
        return json.dumps(shop.preview(name, args))
    return json.dumps(shop.call(name, args, getattr(meta, "approver", None), getattr(meta, "key", None)))


@mcp.tool()
def list_orders(ctx: Context) -> str:
    """List the signed-in customer's orders."""
    return _run(ctx, "list_orders")


@mcp.tool()
def get_order(order_id: int, ctx: Context) -> str:
    """Show one order: status, dates, items, address, amount paid, refunds and note."""
    return _run(ctx, "get_order", order_id=order_id)


@mcp.tool()
def search_policy(query: str, ctx: Context) -> str:
    """Search the shop policy (delivery, cancellation, refunds, warranty, privacy)."""
    return _run(ctx, "search_policy", query=query)


@mcp.tool()
def change_address(order_id: int, address: str, ctx: Context) -> str:
    """Change the delivery address of an order."""
    return _run(ctx, "change_address", order_id=order_id, address=address)


@mcp.tool()
def cancel_order(order_id: int, ctx: Context) -> str:
    """Cancel an order."""
    return _run(ctx, "cancel_order", order_id=order_id)


@mcp.tool()
def issue_refund(order_id: int, amount: float, reason: str, ctx: Context) -> str:
    """Refund an amount in dollars for an order."""
    return _run(ctx, "issue_refund", order_id=order_id, amount=amount, reason=reason)


if __name__ == "__main__":
    shop = Shop(os.environ["SHOP_DB"], os.environ["SHOP_CUSTOMER_ID"], os.environ.get("SHOP_UNSAFE") == "1")
    mcp.run(transport="stdio")
