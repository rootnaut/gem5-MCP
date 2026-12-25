"""Call server tools over real MCP stdio, one server for the whole script.

usage: call.py tool '{"json": "args"}' [tool '{...}' ...]
"""
import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent


async def main(pairs):
    params = StdioServerParameters(command=str(ROOT / "scripts/gem5-mcp"), args=[], env=dict(os.environ))
    async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
        await session.initialize()
        if not pairs:
            print([t.name for t in (await session.list_tools()).tools])
        for tool, args in pairs:
            res = await session.call_tool(tool, json.loads(args))
            print(f"=== {tool} {args[:150]}{'  ERROR' if getattr(res, 'is_error', getattr(res, 'isError', False)) else ''}")
            print("\n".join(getattr(c, "text", "") for c in res.content))


a = sys.argv[1:]
asyncio.run(main(list(zip(a[::2], a[1::2]))))
