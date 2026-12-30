"""Agent Coordinator — the MCP client of System 2.

For every question it starts the MCP servers in mcp_servers/ over stdio,
calls their tools, and returns everything the Advisor Agent and the
verification agents need. Nothing here reads the program or profile files
directly: all of it goes through MCP.

    Student Profile  get_profile(user_id)
    Date tool        today(), days_until(deadline)
    Program DB       search_programs(country, field), resource programs://all, programs://info

The Scholarship DB is still MOCK (plain Python, demo data) — see load_scholarships().

Since Step 4.5 each server is started once per app process and its stdio session is
reused (_Pool; config.MCP_REUSE, env MCP_REUSE=0 turns it off, and a failure falls back to
starting the servers per request). Each call is timed and returned in "trace" so the UI and
the test log can show what happened; a reused session shows as "(session reused)".
"""

import asyncio
import atexit
import json
import os
import re
import sys
import threading
import time
from contextlib import AsyncExitStack

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import config

SERVERS = {name: config.SRC_DIR / "mcp_servers" / f"{name}.py" for name in ("program_db", "student_profile", "date_tool")}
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


# ---------------------------------------------------------------- Step 4.5: reuse the servers
STARTED, REUSED = "(start over stdio + initialize)", "(session reused)"
REQUEST_TIMEOUT_S, START_TIMEOUT_S = 20, 20


def is_call(t):
    """A trace row that is a tool call / resource read (not a server start or a reuse note)."""
    return t.get("tool") not in (STARTED, REUSED)


class PoolError(RuntimeError):
    """The shared sessions failed (not a tool error): the caller falls back to per-request servers."""


class _Served:
    def __init__(self, name, loop):
        self.name, self.queue, self.ready, self.task = name, asyncio.Queue(), loop.create_future(), None
        self.dead = False  # set the moment the session fails, before its task has finished


class _Pool:
    """One stdio session per MCP server, opened once and kept for the whole app process.

    A daemon thread runs its own event loop. Each server is owned by one long-lived task that
    enters stdio_client + ClientSession, initializes, then answers requests from a queue one at
    a time (the MCP SDK needs a session opened and closed in the same task). Callers in any
    thread hand requests to that loop. A server that dies is started again on the next request,
    and the request is retried once. The servers read their files on every call, so a reused
    session never serves stale data."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, name="mcp-pool", daemon=True)
        self.thread.start()
        self.servers = {}

    def submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    async def _serve(self, srv):
        try:
            async with stdio_client(_params(srv.name)) as (read, write):
                async with ClientSession(read, write) as session:
                    await asyncio.wait_for(session.initialize(), START_TIMEOUT_S)
                    srv.ready.set_result(True)
                    while True:
                        item = await srv.queue.get()
                        if item is None:  # shutdown
                            return
                        kind, a, b, fut = item
                        try:
                            call = session.call_tool(a, b) if kind == "tool" else session.read_resource(a)
                            res = await asyncio.wait_for(call, REQUEST_TIMEOUT_S)
                        except Exception as e:  # the session is no longer trustworthy: end it
                            srv.dead = True  # now, not after the session has closed (a retry may come first)
                            if not fut.done():
                                fut.set_exception(PoolError(f"{srv.name}: {type(e).__name__}: {e}"))
                            raise
                        if not fut.done():
                            fut.set_result(res)
        except BaseException as e:
            srv.dead = True
            if not srv.ready.done():
                srv.ready.set_exception(PoolError(f"{srv.name} did not start: {type(e).__name__}: {e}"))
            while not srv.queue.empty():  # fail whatever was still waiting
                item = srv.queue.get_nowait()
                if item and not item[3].done():
                    item[3].set_exception(PoolError(f"{srv.name} stopped"))
            if not isinstance(e, Exception):
                raise

    def _alive(self, name):
        srv = self.servers.get(name)
        return (srv is not None and not srv.dead and not srv.task.done()
                and not (srv.ready.done() and srv.ready.exception()))

    async def ensure(self, name):
        """Start the server if it is not running. Returns True if it was started now."""
        started = False
        if not self._alive(name):
            srv = _Served(name, self.loop)
            self.servers[name] = srv
            srv.task = self.loop.create_task(self._serve(srv))
            started = True
        await asyncio.wait_for(asyncio.shield(self.servers[name].ready), START_TIMEOUT_S)
        return started

    async def request(self, name, kind, a, b=None):
        """Returns (result, restarted): restarted is True when the server had to be started again."""
        restarted = False
        for attempt in (1, 2):  # a dead server is started again and the request retried once
            try:
                restarted = await self.ensure(name) or restarted
                fut = self.loop.create_future()
                await self.servers[name].queue.put((kind, a, b, fut))
                return await asyncio.wait_for(fut, REQUEST_TIMEOUT_S + 5), restarted
            except (PoolError, asyncio.TimeoutError) as e:
                if attempt == 2:
                    raise PoolError(str(e) or type(e).__name__) from e

    async def stop(self):
        for srv in self.servers.values():
            if not srv.task.done():
                await srv.queue.put(None)
        await asyncio.gather(*(s.task for s in self.servers.values()), return_exceptions=True)


_POOL, _POOL_LOCK = None, threading.Lock()
REUSE = os.environ.get("MCP_REUSE", "1" if config.MCP_REUSE else "0") == "1"


def pool():
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            _POOL = _Pool()
            atexit.register(shutdown)
        return _POOL


def shutdown():
    """Stop the shared servers (at exit, and in tests)."""
    global _POOL
    with _POOL_LOCK:
        p, _POOL = _POOL, None
    if p is not None:
        try:
            p.submit(p.stop()).result(timeout=10)
        except Exception:
            pass
        p.loop.call_soon_threadsafe(p.loop.stop)
        p.thread.join(timeout=5)
        if not p.loop.is_running():
            p.loop.close()


async def _on_pool(coro):
    """Await a coroutine that runs on the pool's loop, from the caller's own loop."""
    return await asyncio.wrap_future(pool().submit(coro))


class _PooledClient(_Client):
    """Same interface and trace as _Client, but the sessions are the pool's shared ones."""

    async def open(self, *names):
        for name in names:
            t0 = time.perf_counter()
            started = await _on_pool(pool().ensure(name))
            self.sessions[name] = True
            self.trace.append({"server": name, "tool": STARTED if started else REUSED, "args": {},
                               "call": "start + initialize" if started else "session reused",
                               "ms": round((time.perf_counter() - t0) * 1000)})

    def _note_restart(self, server, restarted, t0):
        if restarted:  # the shared session had died: say so in the MCP log
            self.trace.append({"server": server, "tool": STARTED, "args": {}, "call": "restarted after the session failed",
                               "ms": round((time.perf_counter() - t0) * 1000)})

    async def tool(self, server, name, **args):
        t0 = time.perf_counter()
        res, restarted = await _on_pool(pool().request(server, "tool", name, args))
        self._note_restart(server, restarted, t0)
        value = _value(res)
        self.trace.append({"server": server, "tool": name, "args": args,
                           "call": f"{name}({', '.join(f'{k}={v!r}' for k, v in args.items())})",
                           "ms": round((time.perf_counter() - t0) * 1000)})
        return value

    async def resource(self, server, uri):
        t0 = time.perf_counter()
        res, restarted = await _on_pool(pool().request(server, "resource", uri))
        self._note_restart(server, restarted, t0)
        self.trace.append({"server": server, "tool": "read_resource", "args": {"uri": uri},
                           "call": f"read {uri}", "ms": round((time.perf_counter() - t0) * 1000)})
        return json.loads(res.contents[0].text)

    async def close(self):
        pass  # the sessions stay open for the next request


def _client():
    return _PooledClient() if REUSE else _Client()


def _run(make):
    """Run one coordinator request. make() builds the coroutine (so it can be run twice).
    If the shared sessions fail, switch this process to per-request servers and run it again."""
    global REUSE
    try:
        return asyncio.run(asyncio.wait_for(make(), TIMEOUT_S))
    except PoolError as e:
        if not REUSE:
            raise
        REUSE = False
        print(f"[coordinator] shared MCP sessions failed ({e}); using per-request servers from now on.",
              file=sys.stderr)
        shutdown()
        return asyncio.run(asyncio.wait_for(make(), TIMEOUT_S))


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
    c = _client()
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
    return _run(lambda: _gather(user_id, question, fallback_profile, progress or (lambda _text: None), limit))


async def _match_inputs(profile):
    """MCP calls for the departure board: today, the programs that fit the profile's
    countries and field, and the days left to each deadline. No LLM."""
    c = _client()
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
    return _run(lambda: _match_inputs(profile))


async def _profile_call(tool, **args):
    c = _client()
    try:
        await c.open("student_profile")
        return await c.tool("student_profile", tool, **args)
    finally:
        await c.close()


def load_profile(user_id):
    return _run(lambda: _profile_call("get_profile", user_id=user_id))


def save_profile(user_id, fields):
    return _run(lambda: _profile_call("update_profile", user_id=user_id, fields=fields))


def save_conversation(user_id, conversation_id, title, messages):
    return _run(lambda: _profile_call("save_conversation", user_id=user_id, conversation_id=conversation_id,
                              title=title, messages=messages))


def list_conversations(user_id):
    return _run(lambda: _profile_call("list_conversations", user_id=user_id))


def get_conversation(user_id, conversation_id):
    return _run(lambda: _profile_call("get_conversation", user_id=user_id, conversation_id=conversation_id))


def load_scholarships():
    """Scholarship DB — still MOCK: fictional demo data read directly, not over MCP."""
    try:
        return json.loads(config.SCHOLARSHIP_DEMO_FILE.read_text(encoding="utf-8")).get("scholarships", [])
    except (OSError, json.JSONDecodeError):
        return []


async def _info():
    c = _client()
    try:
        await c.open("program_db")
        return await c.resource("program_db", "programs://info")
    finally:
        await c.close()


def data_info():
    """Which program data the Program DB serves (programs://info)."""
    return _run(lambda: _info())
