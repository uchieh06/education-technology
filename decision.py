"""
Decision model: which tier a program is for one student, how well it fits, and why.

Rules only, no LLM: the same profile and database always give the same board, it
costs nothing to compute, and every tier can be traced to one rule below.

    Rule  When                                                            Tier
    R0    the deadline has passed                                         Departed
    R1    every requirement is met, and IELTS + cost are all stated       Safety
    R2    every requirement that is stated is met, but one is not stated  Target  (Safety can't be confirmed)
    R3    one or two requirements are missed, each by a closable gap     Target
    R4    anything else (a big gap, or all three requirements missed)     Dream

    The three requirements are English (IELTS overall and lowest band together: one
    retake fixes both), GPA and cost. Closable gap: IELTS at most 0.5 below (overall
    and band), GPA at most 5 points of the scale (as a %) below, cost at most 20% over
    the budget.

Within a tier the board is sorted by the fit score (0-100), a weighted sum of four
margins; see WEIGHTS and score().

The LLM is only used afterwards, on request, to explain a decision in words
(briefing_prompt); check_briefing() makes sure the explanation agrees with it.
"""

import re

import system2

TIER_ORDER = ("Safety", "Target", "Dream", "Departed")
CLOSABLE = {"IELTS overall": 0.5, "IELTS lowest band": 0.5, "GPA": 0.05, "Cost / year": 0.20}
WEIGHTS = {"English": 30, "Academic": 30, "Budget": 25, "Time": 15}
RULES = {
    "R0": "The deadline has passed.",
    "R1": "Meets every requirement, and IELTS and cost are stated.",
    "R2": "Meets every stated requirement, but one is not stated, so Safety can't be confirmed.",
    "R3": "Misses one or two requirements, each by a gap that can be closed.",
    "R4": "Misses a requirement by a big gap, or misses all three.",
}


def _clamp(x):
    return max(0.0, min(1.0, x))


def gaps(program, profile, a):
    """Missed requirements as dicts: label, how far short, closable or not, short text."""
    out = []
    ielts, low = float(profile.get("ielts") or 0), float(profile.get("ielts_low") or 0)
    if program.get("ielts_overall") is not None and ielts < program["ielts_overall"]:
        short = program["ielts_overall"] - ielts
        out.append(dict(label="IELTS overall", short=short, text=f"IELTS {short:g} short"))
    if program.get("ielts_min_band") is not None and low < program["ielts_min_band"]:
        short = program["ielts_min_band"] - low
        out.append(dict(label="IELTS lowest band", short=short, text=f"IELTS band {short:g} short"))
    if program.get("gpa_min") is not None and program.get("gpa_scale") and profile.get("gpa_scale"):
        short = program["gpa_min"] / program["gpa_scale"] - profile["gpa"] / profile["gpa_scale"]
        if short > 0:
            out.append(dict(label="GPA", short=short, text=f"GPA {short:.0%} below"))
    budget = float(profile.get("budget") or 0)
    if a["tuition_twd"] is not None and a["cost_twd"] > budget:
        short = a["cost_twd"] / budget - 1 if budget else float("inf")
        out.append(dict(label="Cost / year", short=short, text=f"{short:.0%} over budget" if budget else "No budget set"))
    for g in out:
        g["closable"] = g["short"] <= CLOSABLE[g["label"]] + 1e-9
        g["group"] = "English" if g["label"].startswith("IELTS") else g["label"]
    return out


def score(program, profile, a):
    """Fit score 0-100 and its parts. Each part is 0-1; 0.5 means 'just meets it' or 'not stated'."""
    ielts = float(profile.get("ielts") or 0)
    english = 0.5 if program.get("ielts_overall") is None else _clamp(0.5 + (ielts - program["ielts_overall"]))
    if program.get("gpa_min") is not None and program.get("gpa_scale") and profile.get("gpa_scale"):
        margin = profile["gpa"] / profile["gpa_scale"] - program["gpa_min"] / program["gpa_scale"]
        academic = _clamp(0.5 + margin / 0.2)
    else:
        academic = 0.5
    budget = float(profile.get("budget") or 0)
    if a["tuition_twd"] is None:
        money = 0.5
    else:
        money = _clamp(1.5 - a["cost_twd"] / budget) if budget else 0.0
    days = a["days_left"]
    time = 0.5 if days is None else 0.0 if days < 0 else _clamp(days / 180)
    parts = {"English": english, "Academic": academic, "Budget": money, "Time": time}
    return round(sum(WEIGHTS[k] * v for k, v in parts.items())), parts


def decide(program, profile, scholarships, today):
    """The decision for one program: the assess() result plus tier, rule, gaps, score and remark."""
    a = system2.assess(program, profile, scholarships, today)
    missed = gaps(program, profile, a)
    if a["days_left"] is not None and a["days_left"] < 0:
        tier, rule = "Departed", "R0"
    elif not missed:
        tier, rule = ("Target", "R2") if a["safety_blockers"] else ("Safety", "R1")
    elif len({g["group"] for g in missed}) <= 2 and all(g["closable"] for g in missed):
        tier, rule = "Target", "R3"
    else:
        tier, rule = "Dream", "R4"
    fit, parts = score(program, profile, a)
    if tier == "Departed":
        remark = "Deadline has passed"
    elif missed:
        first = {}  # one note per requirement: English shows the larger IELTS shortfall
        for g in sorted(missed, key=lambda g: -g["short"]):
            first.setdefault(g["group"], g["text"])
        remark = " · ".join(first.values())
    elif a["safety_blockers"]:
        remark = ("IELTS not stated: check the official page" if "IELTS" in a["safety_blockers"][0]
                  else "Cost not stated: check the official page")
    else:
        remark = "Meets every requirement"
    return dict(**a, id=program["id"], tier=tier, rule=rule, rule_text=RULES[rule],
                gaps=missed, fit=fit, parts=parts, remark=remark)


def board(programs, profile, scholarships, today):
    """Decisions for all programs, sorted: tier, then fit score (best first)."""
    rows = [(p, decide(p, profile, scholarships, today)) for p in programs]
    rows.sort(key=lambda r: (TIER_ORDER.index(r[1]["tier"]), -r[1]["fit"], r[0]["id"]))
    return rows


TIER_HELP = {
    "Safety": "You meet every requirement.",
    "Target": "Close: each gap can be closed, e.g. with one IELTS retake.",
    "Dream": "Big gaps to close first.",
    "Departed": "The deadline has passed.",
}


def why(d):
    """One plain sentence for the boarding pass: what the status means for this program."""
    text = d["rule_text"]
    if d["gaps"]:
        text += " Gaps: " + ", ".join(
            f"{g['text']} ({'can be closed' if g['closable'] else 'big gap'})" for g in d["gaps"]) + "."
    return text


# ---------------------------------------------------------------- the LLM explains, it doesn't decide
def briefing_prompt(program, profile, d, today, lang):
    context, _ = system2.build_context([program], [])
    checks = "\n".join(f"- {label}: required {req}, student {you}, "
                       f"{'met' if ok else 'NOT met' if ok is False else 'not stated'}"
                       for label, req, you, ok in d["checks"])
    return f"""You are the "captain" of a study-abroad advisor: you explain one decision the decision
model has already made. You do NOT make or change the decision.

DECISION (final): {d['tier']} — rule {d['rule']}: {d['rule_text']}
REQUIREMENT CHECKS (computed, final):
{checks}

Write 90-140 words in {lang}, plain text, no headings:
1. One sentence: the tier and the main reason, following the checks above exactly (met, not met or not stated,
   said in {lang}).
2. The one or two most useful next steps (e.g. which IELTS band to raise, what to confirm on the official page).
Rules: use only numbers from the checks, the profile and CONTEXT; never call this program any other tier
(Safety / Target / Dream); never promise admission; cite the program as [1]. Today is {today.isoformat()}.

STUDENT PROFILE:
{system2.profile_text(profile)}

CONTEXT:
{context}"""


TIER_WORD = re.compile(r"\b(Safety|Target|Dream)\b")


def check_briefing(text, program, profile, scholarships, d, today):
    """Rules over the explanation: numbers from the DB (Fact-check), no admission
    promise (Guardrail), and no tier other than the decision's."""
    draft = {"answer": text, "programs": [], "plan": [], "checklist": [], "plain_text": True}
    problems = system2.fact_check(draft, {program["id"]: program}, [program], profile, scholarships, 1, today)
    problems += system2.guardrail("", draft)[0]
    other = sorted({w for w in TIER_WORD.findall(text) if w != d["tier"]})
    if other:
        problems.append(f"Calls the program {', '.join(other)}, but the decision is {d['tier']}.")
    return problems


def mock_briefing(program, d):
    """Stand-in text for the Mock provider."""
    gap = f" The gap to close: {d['gaps'][0]['label']}." if d["gaps"] else ""
    return (f"[Mock briefing] {program['school']} is {d['tier']} for you: {d['rule_text']}{gap} "
            f"Check the official page before you apply [1].")
