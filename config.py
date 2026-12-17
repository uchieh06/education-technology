"""Shared settings for System 2 (app, coordinator, MCP servers, scripts)."""

from pathlib import Path

ROOT = Path(__file__).parent
DATA_DIR = ROOT / "data"

# ----------------------------------------------------------------------------
# Data mode — the one switch.
#   "auto" : use the real records in data/programs.json (source_note not
#            starting with "EXAMPLE"); if there are none yet, fall back to the
#            fictional demo file. This is the default.
#   True   : always use the fictional demo data (data/programs_demo.json).
#   False  : only real data; if programs.json has no real records the
#            database is empty and System 2 says so.
# Every record carries "origin": "real" or "demo", and the UI shows a
# "DEMO DATA" tag only next to demo records.
DEMO_MODE = "auto"
# ----------------------------------------------------------------------------

PROGRAM_FILE = DATA_DIR / "programs.json"
PROGRAM_DEMO_FILE = DATA_DIR / "programs_demo.json"
SCHOLARSHIP_DEMO_FILE = DATA_DIR / "scholarships_demo.json"  # Scholarship DB is still MOCK
PROFILE_FILE = DATA_DIR / "profiles.json"
CONVERSATION_FILE = DATA_DIR / "conversations.json"  # chat history per student (git-ignored)

STALE_DAYS = 30

# Fixed exchange rates used for every budget check. Not live rates: update
# them by hand before the demo and change FX_AS_OF. The UI shows which rate
# was used for each program.
FX_TO_TWD = {"TWD": 1.0, "USD": 32.0, "GBP": 41.0, "AUD": 21.0, "EUR": 35.0}
FX_AS_OF = "fixed table in config.py, set 2026-12-09"

# How a free-text field ("MS Data Science", "MBA") maps to the canonical
# "field" values used in programs.json.
FIELD_ALIASES = {
    "Computer Science": ["computer science", "computing", "software engineering"],
    "Data Science": ["data science", "data analytics", "analytics"],
    "Business Administration": ["mba", "business administration"],
    "Information Systems": ["information systems", "information management", "business analytics"],
    "Marketing": ["marketing", "digital marketing"],
}

COUNTRY_WORDS = {
    "uk": "UK", "united kingdom": "UK", "britain": "UK", "england": "UK", "英國": "UK",
    "usa": "USA", "united states": "USA", "america": "USA", "美國": "USA",
    "australia": "Australia", "澳洲": "Australia",
    "netherlands": "Netherlands", "holland": "Netherlands", "荷蘭": "Netherlands",
}

# Display names for the boarding pass (city_code -> city), used when a record
# has no "city" field.
CITY_NAMES = {
    "LON": "London", "MAN": "Manchester", "LBA": "Leeds", "SYD": "Sydney", "ADL": "Adelaide",
    "CHI": "Chicago", "SAN": "San Diego", "ICT": "Wichita", "PIT": "Pittsburgh", "AMS": "Amsterdam",
    "GLA": "Glasgow", "MEL": "Melbourne", "BUF": "Buffalo", "PHX": "Phoenix",
}
