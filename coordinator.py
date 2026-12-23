"""Agent Coordinator — the MCP client of System 2.

For every question it starts the MCP servers in mcp_servers/ over stdio,
calls their tools, and returns everything the Advisor Agent and the
verification agents need. Nothing here reads the program or profile files
directly: all of it goes through MCP.

    Student Profile  get_profile(user_id)
    Date tool        today(), days_until(deadline)
    Program DB       search_programs(country, field), resource programs://all, programs://info

The Scholarship DB is still MOCK (plain Python, demo data) — see load_scholarships().

The servers are started per request (simple and stateless); each call is timed
and returned in "trace" so the UI and the test log can show what happened.
"""

import asyncio
import json
import re
import sys
import time
from contextlib import AsyncExitStack

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import config

SERVERS = {name: config.ROOT / "mcp_servers" / f"{name}.py" for name in ("program_db", "student_profile", "date_tool")}
TIMEOUT_S = 45


class MCPError(RuntimeError):
    pass


def _params(name):
    # env=None: the SDK passes only a safe whitelist (PATH, HOME, ...), so API keys
    # from .env never reach the server processes.
    return StdioServerParameters(command=sys.executable, args=[str(SERVERS[name])], cwd=str(config.ROOT))


def _value(result):
    """Unpack a CallToolResult into plain Python."""
    if result.isError:
        raise MCPError(" ".join(getattr(c, "text", "") for c in result.content) or "tool error")
    sc = result.structuredContent
    if sc is not None:
        return sc["result"] if set(sc) == {"result"} else sc
    text = "".join(getattr(c, "text", "") for c in result.content)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


class _Client:
    """Open sessions to several servers and record every call."""

    def __init__(self):
        self.stack = AsyncExitStack()
        self.sessions = {}
        self.trace = []

    async def open(self, *names):
        for name in names:
            t0 = time.perf_counter()
            read, write = await self.stack.enter_async_context(stdio_client(_params(name)))
            session = await self.stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            self.sessions[name] = session
            self.trace.append({"server": name, "tool": "(start over stdio + initialize)", "args": {},
                               "call": "start + initialize", "ms": round((time.perf_counter() - t0) * 1000)})

    async def tool(self, server, name, **args):
        t0 = time.perf_counter()
        value = _value(await self.sessions[server].call_tool(name, args))
        self.trace.append({"server": server, "tool": name, "args": args,
                           "call": f"{name}({', '.join(f'{k}={v!r}' for k, v in args.items())})",
                           "ms": round((time.perf_counter() - t0) * 1000)})
        return value

    async def resource(self, server, uri):
        t0 = time.perf_counter()
        res = await self.sessions[server].read_resource(uri)
        self.trace.append({"server": server, "tool": "read_resource", "args": {"uri": uri},
                           "call": f"read {uri}", "ms": round((time.perf_counter() - t0) * 1000)})
        return json.loads(res.contents[0].text)

    async def close(self):
        await self.stack.aclose()


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, TIMEOUT_S))


# ---------------------------------------------------------------- what to search for
def _in_text(word, text):
    return re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text) is not None


def search_terms(question, profile):
    """Countries and field to search for: the question wins, the saved profile fills in."""
    q = (question or "").lower()
    countries = sorted({c for w, c in config.COUNTRY_WORDS.items() if _in_text(w, q)})
    if not countries:
        wanted = (profile.get("countries") or "").lower()
        if wanted and "any" not in wanted:
            countries = sorted({c for w, c in config.COUNTRY_WORDS.items() if _in_text(w, wanted)})
    field = next((a for aliases in config.FIELD_ALIASES.values() for a in aliases if _in_text(a, q)), None)
    if field is None:
        field = profile.get("field") or None
        if field and field.strip().lower() in ("any", "any program", "all", "open"):
            field = None  # "Any" means every field, not a field called "any"
    return countries, field


# ---------------------------------------------------------------- public API
async def _gather(user_id, question, fallback_profile, say, limit=8):
    c = _Client()
    try:
        say("Starting MCP servers over stdio (student_profile, date_tool, program_db)…")
        await c.open("student_profile", "date_tool", "program_db")
        say("Loading profile (student_profile)…")
        profile = await c.tool("student_profile", "get_profile", user_id=user_id)
        profile_source = "mcp:student_profile"
        if not profile:  # nothing saved yet: use what the UI has, and say so
            profile, profile_source = dict(fallback_profile), "session (not saved)"
        say("Checking today's date (date_tool)…")
        today = await c.tool("date_tool", "today")
        countries, field = search_terms(question, profile)
        say("Searching programs (program_db)…")
        found = {}
        for country in countries or [None]:
            for p in await c.tool("program_db", "search_programs", country=country, field=field):
                found.setdefault(p["id"], p)
        candidates = list(found.values())[:limit]  # the LLM context holds 8; the board shows all
        dated = [p for p in candidates if p.get("deadline")]
        if dated:
            say(f"Counting days to {len(dated)} deadline(s) (date_tool)…")
        for p in candidates:  # a deadline that is not stated yet has no countdown
            p["days_left"] = await c.tool("date_tool", "days_until", date=p["deadline"]) if p.get("deadline") else None
        all_programs = await c.resource("program_db", "programs://all")
        info = await c.resource("program_db", "programs://info")
    finally:
        await c.close()
    return dict(profile=profile, profile_source=profile_source, today=today, countries=countries,
                field=field, candidates=candidates, all_programs=all_programs, data_info=info, trace=c.trace)


def gather(user_id, question, fallback_profile, progress=None, limit=8):
    """Everything System 2 needs for one question, fetched over MCP.
    progress(text): optional callback for live status lines. limit: most candidates (None = all)."""
    return _run(_gather(user_id, question, fallback_profile, progress or (lambda _text: None), limit))


async def _match_inputs(profile):
    """MCP calls for the departure board: today, the programs that fit the profile's
    countries and field, and the days left to each deadline. No LLM."""
    c = _Client()
    try:
        await c.open("date_tool", "program_db")
        today = await c.tool("date_tool", "today")
        countries, field = search_terms("", profile)
        found = {}
        for country in countries or [None]:
            for p in await c.tool("program_db", "search_programs", country=country, field=field):
                found.setdefault(p["id"], p)
        programs, matched = list(found.values()), bool(found)
        if not matched:  # nothing fits: list every program instead of an empty board
            programs = await c.resource("program_db", "programs://all")
        for p in programs:  # a deadline that is not stated yet has no countdown
            p["days_left"] = await c.tool("date_tool", "days_until", date=p["deadline"]) if p.get("deadline") else None
    finally:
        await c.close()
    return dict(today=today, countries=countries, field=field, programs=programs, matched=matched, trace=c.trace)


def match_inputs(profile):
    return _run(_match_inputs(profile))


async def _profile_call(tool, **args):
    c = _Client()
    try:
        await c.open("student_profile")
        return await c.tool("student_profile", tool, **args)
    finally:
        await c.close()


def load_profile(user_id):
    return _run(_profile_call("get_profile", user_id=user_id))


def save_profile(user_id, fields):
    return _run(_profile_call("update_profile", user_id=user_id, fields=fields))


def save_conversation(user_id, conversation_id, title, messages):
    return _run(_profile_call("save_conversation", user_id=user_id, conversation_id=conversation_id,
                              title=title, messages=messages))


def list_conversations(user_id):
    return _run(_profile_call("list_conversations", user_id=user_id))


def get_conversation(user_id, conversation_id):
    return _run(_profile_call("get_conversation", user_id=user_id, conversation_id=conversation_id))


def load_scholarships():
    """Scholarship DB — still MOCK: fictional demo data read directly, not over MCP."""
    try:
        return json.loads(config.SCHOLARSHIP_DEMO_FILE.read_text(encoding="utf-8")).get("scholarships", [])
    except (OSError, json.JSONDecodeError):
        return []


async def _info():
    c = _Client()
    try:
        await c.open("program_db")
        return await c.resource("program_db", "programs://info")
    finally:
        await c.close()


def data_info():
    """Which program data the Program DB serves (programs://info)."""
    return _run(_info())
