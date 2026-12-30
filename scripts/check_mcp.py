"""Prove the System 2 servers are real MCP servers.

For each server in mcp_servers/ this starts a separate process over stdio, does the
MCP handshake with the official client (mcp.ClientSession), lists its tools and
resources, and calls one tool. Nothing here imports the server code itself:
everything goes over the MCP protocol.

usage:  python scripts/check_mcp.py
"""

import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

CALLS = {  # one tool call per server (read-only)
    "date_tool": ("today", {}),
    "program_db": ("search_programs", {"country": "UK", "field": "MS Data Science"}),
    "student_profile": ("get_profile", {"user_id": "check-mcp-nobody"}),
}


def short(value, limit=300):
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + f"… ({len(text)} chars)"


async def check(name, tool, args):
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "src" / "mcp_servers" / f"{name}.py")], cwd=str(ROOT))
    t0 = time.perf_counter()
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            print(f"\n=== {name}  (process started over stdio, handshake {round((time.perf_counter() - t0) * 1000)} ms)")
            print(f"server: {init.serverInfo.name} {init.serverInfo.version} · MCP protocol {init.protocolVersion}")
            tools = await session.list_tools()
            for t in tools.tools:
                params_ = ", ".join(t.inputSchema.get("properties", {}))
                print(f"  tool      {t.name}({params_})")
            resources = await session.list_resources()
            for r in resources.resources:
                print(f"  resource  {r.uri}  ({r.mimeType})")
            if not resources.resources:
                print("  resource  (none)")
            t1 = time.perf_counter()
            result = await session.call_tool(tool, args)
            if result.structuredContent is not None:
                value = result.structuredContent
                if isinstance(value, dict) and set(value) == {"result"}:
                    value = value["result"]
            else:  # unstructured reply: the tool's JSON text
                text = "".join(getattr(c, "text", "") for c in result.content)
                value = json.loads(text) if text.strip().startswith(("{", "[")) else text
            records = isinstance(value, list) and all(isinstance(x, dict) for x in value)
            n = f" → {len(value)} records" if records else ""
            print(f"  call      {tool}({', '.join(f'{k}={v!r}' for k, v in args.items())}){n}  "
                  f"[{round((time.perf_counter() - t1) * 1000)} ms, isError={result.isError}]")
            print(f"  result    {short([{k: p[k] for k in ('id', 'school', 'origin')} for p in value] if n else value)}")
            if name == "program_db":
                info = await session.read_resource("programs://info")
                print(f"  read      programs://info → {info.contents[0].text}")


async def main():
    for name, (tool, args) in CALLS.items():
        await check(name, tool, args)
    print("\nAll three servers answered over MCP (stdio).")


if __name__ == "__main__":
    asyncio.run(main())
