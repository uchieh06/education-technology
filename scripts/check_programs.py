"""Validate data/programs.json and list records that need re-checking.

usage:  python scripts/check_programs.py [path/to/programs.json]

Errors (exit code 1): missing or wrong-typed fields, bad dates or URLs,
currencies without a rate in config.FX_TO_TWD, duplicate ids, half-filled
optional pairs (gpa_min without gpa_scale, living cost without currency).
Warnings: last_verified older than 30 days, deadline already passed,
EXAMPLE templates still in the file, unknown field names.
"""

import json
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import config  # noqa: E402

REQUIRED = {
    "id": str, "school": str, "program": str, "country": str, "city_code": str, "degree": str,
    "field": str, "ielts_overall": (int, float), "ielts_min_band": (int, float),
    "tuition_amount": (int, float), "tuition_currency": str, "intake": str, "deadline": str,
    "official_url": str, "requirements_url": str, "last_verified": str, "source_note": str,
}
# Required keys that may be null when the official page does not state the value
# (shown as "Not stated: check official page"; Feasibility shows "not checked").
NULLABLE = {"ielts_overall", "ielts_min_band", "deadline", "requirements_url"}
OPTIONAL = {
    "city": str, "gpa_min": (int, float), "gpa_scale": (int, float),
    "living_cost_amount": (int, float), "living_cost_currency": str, "living_cost_source": str,
}


def iso(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def check(records):
    errors, warnings, stale, examples, not_stated = [], [], [], [], []
    today, seen = date.today(), set()
    for i, p in enumerate(records, 1):
        rid = p.get("id", f"record #{i}")
        err = lambda msg: errors.append(f"{rid}: {msg}")  # noqa: E731
        for key, typ in REQUIRED.items():
            if key not in p:
                err(f"missing required field '{key}'")
            elif p[key] is None and key in NULLABLE:
                not_stated.append(f"{rid}: {key}")
            elif p[key] in (None, ""):
                err(f"required field '{key}' is empty" + (" (fill in the date you checked the official page)"
                                                          if key == "last_verified" else ""))
            elif not isinstance(p[key], typ) or isinstance(p[key], bool):
                err(f"'{key}' should be {typ}, got {type(p[key]).__name__}")
        for key, typ in OPTIONAL.items():
            if p.get(key) is not None and not isinstance(p[key], typ):
                err(f"'{key}' should be {typ} or null")
        for key in set(p) - set(REQUIRED) - set(OPTIONAL) - {"origin", "days_left"}:
            warnings.append(f"{rid}: unknown field '{key}' (ignored)")
        if rid in seen:
            err("duplicate id")
        seen.add(rid)

        for key in ("ielts_overall", "ielts_min_band"):
            v = p.get(key)
            if isinstance(v, (int, float)) and not (0 <= v <= 9 and (v * 2).is_integer()):
                err(f"'{key}' must be 0–9 in steps of 0.5")
        if isinstance(p.get("ielts_min_band"), (int, float)) and isinstance(p.get("ielts_overall"), (int, float)) \
                and p["ielts_min_band"] > p["ielts_overall"]:
            err("ielts_min_band is higher than ielts_overall")
        if isinstance(p.get("tuition_amount"), (int, float)) and p["tuition_amount"] <= 0:
            err("tuition_amount must be positive")
        for key in ("tuition_currency", "living_cost_currency"):
            if p.get(key) and p[key] not in config.FX_TO_TWD:
                err(f"'{key}' {p[key]!r} has no rate in config.FX_TO_TWD")
        if (p.get("gpa_min") is None) != (p.get("gpa_scale") is None):
            err("gpa_min and gpa_scale must both be set or both be null")
        if p.get("gpa_min") is not None and p.get("gpa_scale") and p["gpa_min"] > p["gpa_scale"]:
            err("gpa_min is higher than gpa_scale")
        if (p.get("living_cost_amount") is None) != (p.get("living_cost_currency") is None):
            err("living_cost_amount and living_cost_currency must both be set or both be null")
        if p.get("living_cost_amount") is not None and not p.get("living_cost_source"):
            warnings.append(f"{rid}: living cost has no living_cost_source")
        if isinstance(p.get("city_code"), str) and not re.fullmatch(r"[A-Z]{3}", p["city_code"]):
            err("city_code must be 3 capital letters, e.g. MAN")
        if p.get("field") and p["field"] not in config.FIELD_ALIASES:
            warnings.append(f"{rid}: field {p['field']!r} is not in config.FIELD_ALIASES, so searches may miss it")
        for key in ("official_url", "requirements_url"):
            if isinstance(p.get(key), str) and not p[key].startswith(("https://", "http://")):
                err(f"'{key}' must be a full URL")

        deadline, verified = iso(p.get("deadline")), iso(p.get("last_verified"))
        if p.get("deadline") and not deadline:
            err("deadline must be YYYY-MM-DD")
        if p.get("last_verified") and not verified:
            err("last_verified must be YYYY-MM-DD")
        if verified and verified > today:
            err("last_verified is in the future")
        if deadline and deadline < today:
            warnings.append(f"{rid}: deadline {deadline} has passed")
        if verified and (today - verified).days > config.STALE_DAYS:
            stale.append(f"{rid}: last verified {verified} ({(today - verified).days} days ago) — {p.get('official_url')}")
        if str(p.get("source_note", "")).upper().startswith("EXAMPLE"):
            examples.append(rid)
    return errors, warnings, stale, examples, not_stated


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else config.PROGRAM_FILE
    try:
        records = json.loads(path.read_text(encoding="utf-8"))["programs"]
    except (OSError, json.JSONDecodeError, KeyError) as e:
        print(f"Cannot read {path}: {e}")
        return 1
    errors, warnings, stale, examples, not_stated = check(records)
    real = len(records) - len(examples)
    print(f"{path.name}: {len(records)} records ({real} real, {len(examples)} EXAMPLE templates)\n")
    for title, items in (("ERRORS", errors), ("WARNINGS", warnings),
                         (f"OLDER THAN {config.STALE_DAYS} DAYS — re-check the official page", stale),
                         ("EXAMPLE templates (never served; replace or delete)", examples),
                         ("NOT STATED on the official page (allowed; shown as 'Not stated: check official page')", not_stated)):
        if items:
            print(f"{title}:")
            for x in items:
                print(f"  - {x}")
            print()
    print("OK" if not errors else f"{len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
