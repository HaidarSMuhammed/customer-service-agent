"""Synchronous MCP client with the same interface as Shop, so the graph can use either."""
import contextlib
import functools
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class McpShop:
    """Starts shop.server for one signed-in customer and keeps one session open until close()."""

    def __init__(self, db_path, customer_id, unsafe=False):
        from anyio.from_thread import start_blocking_portal
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        env = {**os.environ, "SHOP_DB": str(Path(db_path).resolve()), "SHOP_CUSTOMER_ID": str(customer_id),
               "SHOP_UNSAFE": "1" if unsafe else "0"}
        params = StdioServerParameters(command=sys.executable, args=["-m", "shop.server"], env=env, cwd=str(ROOT))

        @contextlib.asynccontextmanager
        async def connect():
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session

        # The session lives on an event loop in a background thread.
        self._loop = start_blocking_portal()
        self._portal = self._loop.__enter__()
        self._connection = self._portal.wrap_async_context_manager(connect())
        self._session = self._connection.__enter__()
        self.tools = [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.inputSchema}}
                      for t in self._portal.call(self._session.list_tools).tools]

    def _send(self, name, args, meta):
        result = self._portal.call(functools.partial(self._session.call_tool, name, args, meta=meta))
        text = "".join(getattr(block, "text", "") for block in result.content)
        return {"ok": False, "error": text} if result.isError else json.loads(text)

    def preview(self, name, args):
        return {"needs_approval": False, **self._send(name, args, {"preview": True})}

    def call(self, name, args, approver=None, key=None):
        return self._send(name, args, {"approver": approver, "key": key})

    def close(self):
        self._connection.__exit__(None, None, None)
        self._loop.__exit__(None, None, None)
