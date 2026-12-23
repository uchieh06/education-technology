"""
Decision model for the departure board: tier, status and budget for every program, from
the student's profile and the database. Rules only, no LLM: the same profile always gives
the same board, and every result can be traced to one rule below.

Tier ("Gate") — admission chances; cost never decides Target vs. Dream:
    R1  Safety  every requirement is stated and met, cost within budget (= Feasibility rule)
    R2  Target  every academic requirement is met, but over budget or IELTS/tuition not stated
    R3  Target  some academic gap, each small enough to close (limits in config.py)
    R4  Dream   at least one academic gap is bigger than the limits

Status — checked in this order, the first that applies is shown:
    CLOSED               the deadline has passed (a deadline today is still open)
    DELAYED              a stated requirement is not met (detail says by how much)
    CHECK OFFICIAL PAGE  everything stated is met, but IELTS overall, IELTS lowest band,
                         tuition or the deadline is not stated (GPA is not counted: most
                         official pages give none, as in the Feasibility agent)
    ON TIME              everything is stated and met

Budget (its own column, because the tier ignores cost):
    within / over (by how much) / not_stated (no tuition in the database)

Order: Safety, Target, Dream; within a tier the nearest deadline first and programs
without a deadline last; CLOSED programs at the very end.
"""

import re
from datetime import date

import config
import coordinator
import system2

TIER_ORDER = ("Safety", "Target", "Dream")
STATUS_ORDER = ("CLOSED", "DELAYED", "CHECK OFFICIAL PAGE", "ON TIME")
KEY_FIELDS = (("ielts_overall", "IELTS overall"), ("ielts_min_band", "IELTS lowest band"),
              ("tuition_amount", "tuition"), ("deadline", "deadline"))
RULES = {
    "R1": "Meets every requirement, all of them stated, within budget.",
    "R2": "Meets every academic requirement, but is over budget or the official page does not state "
          "IELTS or tuition, so Safety can't be confirmed.",
    "R3": "Misses an academic requirement by a gap that can be closed.",
    "R4": "Misses an academic requirement by a big gap.",
}
TIER_HELP = {
    "Safety": "You meet every requirement and it fits your budget.",
    "Target": "Close: your scores are there or nearly there.",
    "Dream": "Big academic gaps to close first.",
}


def budget(a, profile):
    """The Budget column: within, over (by how much) or not stated. Scholarships never count."""
    limit = float(profile.get("budget") or 0)
    if a["tuition_twd"] is None:
        return dict(state="not_stated", over=None, over_text="", label="? not stated")
    if a["cost_twd"] <= limit:
        return dict(state="within", over=0.0, over_text="", label="✓ within budget")
    over = a["cost_twd"] / limit - 1 if limit else None
    text = f"{over:.0%}" if over is not None else "no budget set:"
    return dict(state="over", over=over, over_text=text, label=f"✗ {text} over")


def gaps(program, profile, a):
    """Every stated requirement the student misses: how far short, academic or not, closable or not."""
    out = []
    ielts, low = float(profile.get("ielts") or 0), float(profile.get("ielts_low") or 0)
    if program.get("ielts_overall") is not None and ielts < program["ielts_overall"]:
        short = program["ielts_overall"] - ielts
        out.append(dict(label="IELTS overall", short=short, text=f"IELTS {short:g} short",
                        closable=short <= config.IELTS_CLOSABLE_GAP + 1e-9, academic=True))
    if program.get("ielts_min_band") is not None and low < program["ielts_min_band"]:
        short = program["ielts_min_band"] - low
        out.append(dict(label="IELTS lowest band", short=short, text=f"IELTS band {short:g} short",
                        closable=short <= config.IELTS_CLOSABLE_GAP + 1e-9, academic=True))
    if program.get("gpa_min") is not None and program.get("gpa_scale") and profile.get("gpa_scale"):
        short = program["gpa_min"] / program["gpa_scale"] - profile["gpa"] / profile["gpa_scale"]
        if short > 1e-9:  # percentage points of each scale, see config.GPA_CLOSABLE_GAP_POINTS
            out.append(dict(label="GPA", short=short, text=f"GPA {short * 100:.0f} pts below",
                            closable=short <= config.GPA_CLOSABLE_GAP_POINTS + 1e-9, academic=True))
    b = budget(a, profile)
    if b["state"] == "over":
        out.append(dict(label="Cost / year", short=b["over"], text=f"{b['over_text']} over budget",
                        closable=None, academic=False))
    return out


def decide(program, profile, scholarships, today):
    """The result for one program (plain JSON-able dict; no Streamlit)."""
    a = system2.assess(program, profile, scholarships, today)
    missed = gaps(program, profile, a)
    academic = [g for g in missed if g["academic"]]
    if not missed and not a["safety_blockers"]:
        tier, rule = "Safety", "R1"
    elif not academic:
        tier, rule = "Target", "R2"
    elif all(g["closable"] for g in academic):
        tier, rule = "Target", "R3"
    else:
        tier, rule = "Dream", "R4"

    unstated = [label for key, label in KEY_FIELDS if program.get(key) is None]
    days = a["days_left"]
    if days is not None and days < 0:
        status, detail = "CLOSED", f"Deadline {program['deadline']} has passed"
    elif missed:
        status = "DELAYED"
        detail = " · ".join(g["text"] for g in missed)
        if unstated:
            detail += " · not stated: " + ", ".join(unstated)
    elif unstated:
        status, detail = "CHECK OFFICIAL PAGE", "Not stated: " + ", ".join(unstated)
    else:
        status, detail = "ON TIME", "Meets every requirement"

    mark = {True: "✓", False: "✗", None: "not stated"}
    return dict(
        id=program["id"], school=program["school"], program=program["program"],
        city=system2.city_name(program), city_code=program.get("city_code"), country=program.get("country"),
        tier=tier, rule=rule, rule_text=RULES[rule],
        checks=[dict(label=label, required=req, student=you, result=mark[ok]) for label, req, you, ok in a["checks"]],
        gaps=missed, budget=budget(a, profile),
        tuition_twd=a["tuition_twd"], living_twd=a["living_twd"], cost_twd=a["cost_twd"],
        cost_basis=a["cost_basis"], rates=a["rates"], fx_as_of=config.FX_AS_OF,
        deadline=program.get("deadline"), days_left=days,
        status=status, status_detail=detail, unstated=unstated,
        official_url=program.get("official_url"), last_verified=program.get("last_verified"), stale=a["stale"],
        safety_blockers=a["safety_blockers"],
    )


def sort_key(d):
    return (d["status"] == "CLOSED", TIER_ORDER.index(d["tier"]), d["deadline"] is None, d["deadline"] or "",
            d["school"])


def board(programs, profile, scholarships, today):
    """Results for a list of program records, in board order."""
    return sorted((decide(p, profile, scholarships, today) for p in programs), key=sort_key)


def match(profile, scholarships=None):
    """The departure board for one student: MCP (date_tool.today, program_db.search_programs,
    date_tool.days_until) + the rules above. No LLM.
    Returns today, the search terms, whether anything matched, the rows, the records and the MCP trace."""
    inputs = coordinator.match_inputs(profile)
    schol = coordinator.load_scholarships() if scholarships is None else scholarships
    today = date.fromisoformat(inputs["today"])
    return dict(today=inputs["today"], countries=inputs["countries"], field=inputs["field"],
                matched=inputs["matched"], rows=board(inputs["programs"], profile, schol, today),
                programs={p["id"]: p for p in inputs["programs"]}, trace=inputs["trace"])


def why(d):
    """One plain sentence for the details page, naming this program's own reason."""
    text = d["rule_text"]
    if d["rule"] == "R2":
        reasons = []
        if d["budget"]["state"] == "over":
            reasons.append(f"the tuition is {d['budget']['over_text']} over your budget")
        reasons += [b.replace("Can't confirm Safety: ", "the official page does not state the ")
                    .replace("Can't confirm it fits the budget: tuition not stated", "the official page does not state the tuition")
                    .replace("requirement not stated", "requirement")
                    for b in d["safety_blockers"]]
        if reasons:
            text = "Meets every academic requirement, but " + " and ".join(reasons) + ", so it can't be Safety."
    academic = [g for g in d["gaps"] if g["academic"]]
    if academic:
        text += " Gaps: " + ", ".join(
            f"{g['text']} ({'can be closed' if g['closable'] else 'big gap'})" for g in academic) + "."
    return text


# ---------------------------------------------------------------- the LLM explains, it doesn't decide
# (prototype of Step 4 "Ask the advisor"; reworked in Step 4)
def briefing_prompt(program, profile, d, today, lang):
    context, _ = system2.build_context([program], [])
    checks = "\n".join(f"- {c['label']}: required {c['required']}, student {c['student']}, "
                       f"{'met' if c['result'] == '✓' else 'NOT met' if c['result'] == '✗' else 'not stated'}"
                       for c in d["checks"])
    return f"""You are the "captain" of a study-abroad advisor: you explain one decision the decision
model has already made. You do NOT make or change the decision.

DECISION (final): {d['tier']} — rule {d['rule']}: {d['rule_text']}
STATUS: {d['status']} — {d['status_detail']}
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
