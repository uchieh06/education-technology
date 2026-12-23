"""
My plan: a timeline counted back from the deadline of every program the student chose.
Rules only (config.PLAN_RULES), no LLM.

    step date = deadline - weeks_before; a date before today is moved to today and marked late
    "ielts_gap" steps appear only when the decision model found an IELTS gap, and only once:
    one test serves every program, so it is kept at the earliest date with the highest scores
    programs without a published deadline get no steps, only a note; CLOSED programs are skipped

Every step is on or after today and on or before its program's deadline (the same rule the
Feasibility agent uses for plans).
"""

from datetime import date, timedelta

import config


def _fill(text, program):
    return text.format(school=program["school"], program=program["program"],
                       ielts_overall=program.get("ielts_overall") or "the required score",
                       ielts_min_band=program.get("ielts_min_band") or "the required band")


def build(chosen, programs, today):
    """chosen: decision-model rows (decision.decide) the student picked; programs: id -> record.
    Returns {"steps": [...sorted by date], "notes": [...]}. A step is
    {date, program_id, school, task, kind: step|deadline, late: bool, due: original date}."""
    steps, notes = [], []
    for d in chosen:
        p = programs[d["id"]]
        if d["status"] == "CLOSED":
            notes.append(f"{p['school']}: the deadline {p['deadline']} has passed, so it is not planned.")
            continue
        if not p.get("deadline"):
            notes.append(f"{p['school']}: no deadline is published yet, so no steps can be counted back. "
                         "Check the official page.")
            continue
        deadline = date.fromisoformat(p["deadline"])
        ielts_gap = any(g["label"].startswith("IELTS") for g in d["gaps"])
        for n, rule in enumerate(config.PLAN_RULES):
            if rule["when"] == "ielts_gap" and not ielts_gap:
                continue
            due = today if rule["weeks_before"] is None else deadline - timedelta(weeks=rule["weeks_before"])
            when = max(due, today)
            steps.append(dict(date=when.isoformat(), due=due.isoformat(), late=due < today, kind="step",
                              program_id=p["id"], school=p["school"], task=_fill(rule["task"], p),
                              weeks_before=rule["weeks_before"], ielts=rule["when"] == "ielts_gap", rule=n))
        steps.append(dict(date=p["deadline"], due=p["deadline"], late=False, kind="deadline", program_id=p["id"],
                          school=p["school"], task=f"Deadline: {p['school']} · {p['program']}", weeks_before=0))
    for n, rule in enumerate(config.PLAN_RULES):  # one IELTS preparation / test serves every program
        same = [s for s in steps if s.get("ielts") and s.get("rule") == n]
        if len(same) < 2:
            continue
        first = min(same, key=lambda s: s["date"])  # the earliest date, the highest requirement
        target = {"school": ", ".join(dict.fromkeys(s["school"] for s in same)), "program": "",
                  "ielts_overall": f"{max(programs[s['program_id']].get('ielts_overall') or 0 for s in same):.1f}",
                  "ielts_min_band": f"{max(programs[s['program_id']].get('ielts_min_band') or 0 for s in same):.1f}"}
        merged = dict(first, task=_fill(rule["task"], target) + f" ({target['school']})")
        steps = [s for s in steps if s not in same] + [merged]
    steps.sort(key=lambda s: (s["date"], s["kind"] == "deadline", s["school"]))
    return {"steps": steps, "notes": notes}


def ics(plan):
    """Every step and deadline as all-day calendar events (one .ics file)."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Group 11//Study Abroad Advisor//EN"]
    for i, s in enumerate(plan["steps"]):
        d = s["date"].replace("-", "")
        lines += ["BEGIN:VEVENT", f"UID:plan-{s['program_id']}-{i}-{d}@study-abroad-advisor",
                  f"DTSTAMP:{date.today():%Y%m%d}T000000Z", f"DTSTART;VALUE=DATE:{d}", f"SUMMARY:{s['task']}",
                  "END:VEVENT"]
    return "\r\n".join(lines + ["END:VCALENDAR", ""])
