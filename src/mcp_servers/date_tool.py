"""Date tool — MCP server (FastMCP, stdio).

Tools
  today()            today's date, YYYY-MM-DD (the server's real clock)
  days_until(date)   whole days from today to an ISO date (negative = past)

Run on its own:  python mcp_servers/date_tool.py
"""

import datetime as dt

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("date_tool", log_level="WARNING")


@mcp.tool()
def today() -> str:
    """Today's date as YYYY-MM-DD."""
    return dt.date.today().isoformat()


@mcp.tool()
def days_until(date: str) -> int:
    """Days from today until date (YYYY-MM-DD). Negative if it has passed."""
    return (dt.date.fromisoformat(date) - dt.date.today()).days


if __name__ == "__main__":
    mcp.run()  # stdio transport
