"""Student Profile — MCP server (FastMCP, stdio).

Tools
  get_profile(user_id)            the saved profile, {} if there is none
  update_profile(user_id, fields) merge fields into the profile and save it
  save_conversation(user_id, conversation_id, title, messages)   store one chat
  list_conversations(user_id)     the student's chats, newest first (no messages)
  get_conversation(user_id, conversation_id)                     one chat with its messages

Profiles are stored in data/profiles.json and chats in data/conversations.json
(both git-ignored), so they survive page reloads and restarts.

Run on its own:  python mcp_servers/student_profile.py
"""

import json
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # project root, for config

from mcp.server.fastmcp import FastMCP  # noqa: E402

import config  # noqa: E402

mcp = FastMCP("student_profile", log_level="WARNING")

FIELDS = {  # allowed keys and their types
    "name": str, "background": str, "gpa": float, "gpa_scale": float, "ielts": float,
    "ielts_low": float, "field": str, "countries": str, "budget": int, "intake": str, "notes": str,
    "plan": lambda ids: [str(i) for i in ids],  # program ids the student chose for "My plan"
}


def _read_all():
    try:
        return json.loads(config.PROFILE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _write_all(data):
    config.PROFILE_FILE.parent.mkdir(exist_ok=True)
    tmp = config.PROFILE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, config.PROFILE_FILE)  # atomic, so a crash never leaves half a file


@mcp.tool()
def get_profile(user_id: str) -> dict:
    """The saved profile for this user, or {} if none was saved yet."""
    return _read_all().get(user_id, {})


@mcp.tool()
def update_profile(user_id: str, fields: dict) -> dict:
    """Merge the given fields into the user's profile and save it. Unknown keys
    are rejected. Returns the saved profile."""
    bad = sorted(set(fields) - set(FIELDS))
    if bad:
        raise ValueError(f"Unknown profile fields: {bad}. Allowed: {sorted(FIELDS)}")
    clean = {}
    for k, v in fields.items():
        clean[k] = FIELDS[k](v) if v is not None else None
    data = _read_all()
    profile = {**data.get(user_id, {}), **clean, "updated_at": datetime.now().isoformat(timespec="seconds")}
    data[user_id] = profile
    _write_all(data)
    return profile


def _read_conversations():
    try:
        return json.loads(config.CONVERSATION_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _write_conversations(data):
    config.CONVERSATION_FILE.parent.mkdir(exist_ok=True)
    tmp = config.CONVERSATION_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, config.CONVERSATION_FILE)  # atomic


@mcp.tool()
def save_conversation(user_id: str, conversation_id: str, title: str, messages: list[dict]) -> dict:
    """Create or overwrite one conversation of this student."""
    data = _read_conversations()
    mine = data.setdefault(user_id, {})
    mine[conversation_id] = {
        "id": conversation_id, "title": title[:80], "messages": messages,
        "created_at": mine.get(conversation_id, {}).get("created_at") or datetime.now().isoformat(timespec="seconds"),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    _write_conversations(data)
    return {"id": conversation_id, "messages": len(messages)}


@mcp.tool()
def list_conversations(user_id: str) -> list[dict]:
    """The student's conversations, newest first, without the messages."""
    rows = [{"id": c["id"], "title": c["title"], "updated_at": c["updated_at"],
             "questions": sum(m.get("role") == "user" for m in c["messages"])}
            for c in _read_conversations().get(user_id, {}).values()]
    return sorted(rows, key=lambda r: r["updated_at"], reverse=True)


@mcp.tool()
def get_conversation(user_id: str, conversation_id: str) -> dict:
    """One conversation with its messages; {} if it does not exist."""
    return _read_conversations().get(user_id, {}).get(conversation_id, {})


if __name__ == "__main__":
    mcp.run()  # stdio transport
