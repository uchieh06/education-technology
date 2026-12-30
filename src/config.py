"""Shared settings for System 2 (app, coordinator, MCP servers, scripts)."""

from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent  # src/: the Python code
ROOT = SRC_DIR.parent  # project root: data/, logs/, .env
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

# MCP servers: True = start each server once per app process and reuse the stdio session
# (coordinator._Pool, Step 4.5); False = start them for every request (the original way).
# The environment variable MCP_REUSE=0 / 1 overrides this. If the shared sessions fail, the
# coordinator falls back to per-request servers by itself.
MCP_REUSE = True

# Fixed exchange rates used for every budget check. Not live rates: update
# them by hand before the demo and change FX_AS_OF. The UI shows which rate
# was used for each program.
FX_TO_TWD = {"TWD": 1.0, "USD": 32.0, "GBP": 41.0, "AUD": 21.0, "EUR": 35.0}
FX_AS_OF = "fixed table in config.py, set 2026-12-09"

# ---- Departure board decision model (decision.py). Rules only, no LLM.
# Safety:  every requirement stated and met, cost within budget (same rule as the Feasibility agent).
# Target:  not Safety, and every academic gap (English, GPA) is small enough to close.
#          A program that meets every academic requirement but is over budget, or whose
#          IELTS / tuition is not stated, is Target too: cost never decides Target vs. Dream.
# Dream:   at least one academic gap is bigger than the limits below.
# IELTS: the student may be at most this many points below the requirement, for the overall
# score AND for the lowest band (6.0 vs. 6.5 is closable, 6.0 vs. 7.0 is not).
IELTS_CLOSABLE_GAP = 0.5
# GPA: both GPAs are first turned into a share of their own scale (3.2/4.3 = 74.4%,
# 4.5/7 = 64.3%). The student may be at most this many PERCENTAGE POINTS below:
# 0.05 = 5 points, so 70% vs. a required 74% is closable (4 points). It is NOT a relative
# 5% (that would be 74% x 0.95 = 70.3%).
GPA_CLOSABLE_GAP_POINTS = 0.05

# Version of the decision rules and the advice prompt. Part of every "Ask the advisor" cache key
# (advisor.cache_key): add 1 by hand whenever a rule or the prompt changes, and old cached advice
# is no longer used.
RULES_VERSION = 1

# ---- My plan (planner.py): steps counted back from each chosen program's deadline. No LLM.
# weeks_before: how long before the deadline the step is due (None = today, to start right away).
# A step that would fall before today is moved to today and marked "late". when: "always", or "ielts_gap" (only when the
# student is below the IELTS overall or lowest-band requirement). {school}, {program},
# {ielts_overall} and {ielts_min_band} are filled in from the program record.
PLAN_RULES = [
    {"weeks_before": None, "when": "ielts_gap",
     "task": "Start IELTS preparation: aim for {ielts_overall} overall, no band below {ielts_min_band}"},
    {"weeks_before": 8, "when": "ielts_gap",
     "task": "Take IELTS again: {ielts_overall} overall, no band below {ielts_min_band}"},
    {"weeks_before": 6, "when": "always", "task": "Draft your SOP for {school}"},
    {"weeks_before": 4, "when": "always", "task": "Ask referees for recommendation letters ({school})"},
    {"weeks_before": 2, "when": "always", "task": "Check requirements and fees on the official page ({school})"},
    {"weeks_before": 1, "when": "always", "task": "Submit the application to {school}"},
]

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
