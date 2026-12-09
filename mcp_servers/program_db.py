"""Program DB — MCP server (FastMCP, stdio).

Tools
  search_programs(country, field, max_tuition)  filter the program records
  get_program(program_id)                       one record by id
Resources
  programs://all    every active record (JSON list)
  programs://info   which file is in use, record counts, demo/real mode

Data comes from data/programs.json. Records whose source_note starts with
"EXAMPLE" are templates and are never served. With config.DEMO_MODE = "auto"
the fictional data/programs_demo.json is used until programs.json has at
least one real record. Every served record carries "origin": "real" | "demo".

Run on its own:  python mcp_servers/program_db.py   (speaks MCP over stdio)
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # project root, for config

from mcp.server.fastmcp import FastMCP  # noqa: E402

import config  # noqa: E402

mcp = FastMCP("program_db", log_level="WARNING")


def _read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("programs", [])
    except (OSError, json.JSONDecodeError):
        return []


def _load():
    """Return (records, info). Re-read on every call so edits show up at once."""
    real_file = _read(config.PROGRAM_FILE)
    real = [p for p in real_file if not str(p.get("source_note", "")).upper().startswith("EXAMPLE")]
    examples = len(real_file) - len(real)
    use_demo = config.DEMO_MODE is True or (config.DEMO_MODE == "auto" and not real)
    if use_demo:
        records = [{**p, "origin": "demo"} for p in _read(config.PROGRAM_DEMO_FILE)]
        source = config.PROGRAM_DEMO_FILE.name
    else:
        records = [{**p, "origin": "real"} for p in real]
        source = config.PROGRAM_FILE.name
    info = {
        "demo_mode_setting": config.DEMO_MODE,
        "serving": "demo" if use_demo else "real",
        "file": source,
        "records": len(records),
        "real_records_in_programs_json": len(real),
        "example_templates_skipped": examples,
    }
    return records, info


def _field_matches(record, field):
    wanted = field.lower()
    names = [record.get("field", ""), record.get("program", "")]
    for canonical, aliases in config.FIELD_ALIASES.items():
        if canonical == record.get("field"):
            names += aliases
    return any(
        re.search(r"(?<![a-z])" + re.escape(n.lower()) + r"(?![a-z])", wanted)
        or wanted in n.lower()
        for n in names if n
    )


@mcp.tool()
def search_programs(country: str | None = None, field: str | None = None,
                    max_tuition: float | None = None) -> list[dict]:
    """Find programs. country: e.g. "UK" (exact, case-insensitive). field: free
    text such as "MS Data Science" or "MBA". max_tuition: yearly tuition cap in
    TWD, converted with the fixed rate table in config.py."""
    records, _ = _load()
    out = []
    for p in records:
        if country and p.get("country", "").lower() != country.lower():
            continue
        if field and not _field_matches(p, field):
            continue
        if max_tuition is not None:
            rate = config.FX_TO_TWD.get(p.get("tuition_currency"))
            if rate is None or p["tuition_amount"] * rate > max_tuition:
                continue
        out.append(p)
    return out


@mcp.tool()
def get_program(program_id: str) -> dict:
    """One program record by id; {"error": "not found"} if it does not exist."""
    records, _ = _load()
    return next((p for p in records if p["id"] == program_id), {"error": "not found", "id": program_id})


@mcp.resource("programs://all", mime_type="application/json")
def all_programs() -> str:
    """Every active program record."""
    return json.dumps(_load()[0], ensure_ascii=False)


@mcp.resource("programs://info", mime_type="application/json")
def data_info() -> str:
    """Which data file is being served and whether it is demo or real."""
    return json.dumps(_load()[1], ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()  # stdio transport
