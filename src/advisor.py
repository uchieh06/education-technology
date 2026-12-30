"""
"Ask the advisor" — the only place on the departure board that calls the LLM.

For ONE program, the model writes short advice (how to close the gaps, what to watch).
The decision model's result (tier, ✓ / ✗ checks, budget) is given to it as final.
Three verification agents check the draft; a failed draft goes back with the reasons,
at most MAX_RETRIES times (as in system2.run):

    Fact-check   every score, fee and date matches the DB / the profile / a TWD conversion
    Feasibility  the advice agrees with the board: no other tier is named, and every
                 "meets / does not meet / above / below" claim about IELTS overall, the lowest
                 band, GPA or the budget matches the ✓ / ✗ the board computed
    Guardrail    no admission promise, no leaked prompt

Advice that passes every check is cached in data/advice_cache.json (git-ignored). The key is
the student profile, program id, the program's last_verified, FX_AS_OF, provider + model,
language and config.RULES_VERSION, so the same request is answered from the file with no
LLM call; a new verification date, rate table, model or rule version makes a new entry.
Advice that still fails after the revisions is shown with its failed checks and NOT cached,
so the next click tries again.
"""

import hashlib
import json
import os
import re
import time
from datetime import datetime

import config
import system2

MAX_RETRIES = system2.MAX_RETRIES
AGENTS = system2.AGENTS
CACHE_FILE = config.DATA_DIR / "advice_cache.json"
PROFILE_KEYS = ("background", "gpa", "gpa_scale", "ielts", "ielts_low", "field", "countries", "budget", "intake", "notes")


# ---------------------------------------------------------------- cache
def cache_key(profile, program, provider, model, language):
    parts = {
        "profile": {k: profile.get(k) for k in PROFILE_KEYS},
        "program_id": program["id"],
        "last_verified": program.get("last_verified"),
        "fx_as_of": config.FX_AS_OF,
        "provider": provider,
        "model": model,
        "language": language,
        "rules_version": config.RULES_VERSION,
    }
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:24]


def _read_cache():
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def cached(key):
    return _read_cache().get(key)


def _save(key, entry):
    data = _read_cache()
    data[key] = entry
    tmp = CACHE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, CACHE_FILE)


# ---------------------------------------------------------------- prompt
def prompt(program, profile, d, today, language):
    context, _ = system2.build_context([program], [])
    checks = "\n".join(f"- {c['label']}: required {c['required']}, student {c['student']} → "
                       f"{'MET' if c['result'] == '✓' else 'NOT MET' if c['result'] == '✗' else 'NOT STATED'}"
                       for c in d["checks"])
    return f"""You are a study-abroad advisor writing short advice about ONE program for a Taiwanese
master's applicant. A rule-based decision model has already checked the requirements; its
results below are FINAL. Do not re-decide them.

DECISION: tier {d['tier']} (rule {d['rule']}: {d['rule_text']})
STATUS: {d['status']} — {d['status_detail']}
BUDGET (tuition only; living costs are reference only): {d['budget']['label']}
REQUIREMENT CHECKS:
{checks}

Write 90-150 words in {language}, plain text, no headings:
1. Where the student stands, in one or two sentences. Whenever you say a requirement is met / not met,
   or a score is above / below a requirement, it MUST agree with the checks above.
2. One to three concrete next steps: how to close each gap, what to confirm on the official page.
Rules:
- Use only numbers from the checks, the profile and CONTEXT (or a plain TWD conversion at the given rate).
  Do not mention any date except the deadline in CONTEXT.
- Never call the program any tier other than {d['tier']}. Never promise or guarantee admission.
- Cite the program as [1].
- Today is {today.isoformat()}. Write the whole advice in {language}.

STUDENT PROFILE:
{system2.profile_text(profile)}

CONTEXT:
{context}"""


# ---------------------------------------------------------------- Feasibility: claims vs. the board
# sentences and contrast words separate claims; a full stop only when it ends a sentence (not 3.2)
CLAUSE_SPLIT = re.compile(r"\.(?=\s|$)|[;!?\n。；！？]|\bbut\b|\bwhile\b|\bwhereas\b|\bhowever\b|但是?|不過|然而")
PART_SPLIT = re.compile(r"[,，:：]|\band\b|而且|並且|且")
# a clause that tells the student what to do is advice, not a claim about where they stand
ADVICE = re.compile(r"\b(aim|need|needs|must|should|try|to reach|raise|improve|retake|target|until|if|"
                    r"would|could|plan|consider|make sure|ensure)\b|需要|提高|提升|爭取|目標|如果|若|建議|重考|應",
                    re.I)
TOPICS = {
    "IELTS lowest band": re.compile(r"lowest[- ]band|minimum band|each band|every band|band score|sub-?scores?|"
                                    r"components?|\bbands?\b|單項|分項|各項", re.I),
    "IELTS overall": re.compile(r"\bIELTS\b|\boverall\b|雅思|總分", re.I),
    "GPA": re.compile(r"\bGPA\b|grade point|學業成績|在校成績", re.I),
    "Cost / year": re.compile(r"\bbudget\b|\bafford|預算|負擔", re.I),
}
ACADEMIC_NO = re.compile(r"not (?:yet )?(?:meet|met|reach|satisf)|(?:does|do|did)n[’']?t (?:yet )?(?:meet|reach|satisf)|"
                         r"\b(?:below|under|short of|falls? short|lower than|less than|miss(?:es|ed)?|"
                         r"insufficient|not enough)\b|未達|未符合|不符合|不符|低於|不足|不夠|差了?\s*\d", re.I)
ACADEMIC_YES = re.compile(r"\b(?:meets?|met|satisf(?:y|ies|ied)|above|exceeds?|higher than|qualif(?:y|ies)|"
                          r"enough|sufficient)\b|符合|達到|已達|高於|超過|足夠", re.I)
BUDGET_NO = re.compile(r"\b(?:over|exceeds?|above|beyond|more than|outside)\b.{0,20}budget|not within|"
                       r"(?:can(?:no|')t|cannot|unable to) afford|\bnot affordable\b|超出|超過|高於|不足|負擔不起|不在預算", re.I)
BUDGET_YES = re.compile(r"\bwithin\b.{0,20}budget|\bfits?\b.{0,25}budget|\baffordable\b|\bcan afford\b|"
                        r"\b(?:under|below)\b.{0,20}budget|在預算內|預算內|符合預算|負擔得起", re.I)


def _topics(part):
    topics = [t for t, rx in TOPICS.items() if rx.search(part)]
    if "IELTS lowest band" in topics and "IELTS overall" in topics and not re.search(r"overall|總分", part, re.I):
        topics.remove("IELTS overall")  # "your IELTS bands are below" is about the bands
    return topics


def _says(topic, part):
    if topic == "Cost / year":
        return False if BUDGET_NO.search(part) else True if BUDGET_YES.search(part) else None
    return False if ACADEMIC_NO.search(part) else True if ACADEMIC_YES.search(part) else None


def claims(text):
    """(topic, says_met, clause) for every 'meets / does not meet' style statement about where the
    student stands. Clauses that give advice ("aim to exceed 6.5") are skipped. Inside a clause, a
    part without a topic ("…, below the 6.5 required") belongs to the topic named just before it."""
    out = []
    for clause in CLAUSE_SPLIT.split(text or ""):
        clause = (clause or "").strip()
        if not clause or ADVICE.search(clause):
            continue
        pending = []
        for part in PART_SPLIT.split(clause):
            part = (part or "").strip()
            if not part:
                continue
            topics = _topics(part) or pending
            found = False
            for t in topics:
                says = _says(t, part)
                if says is not None:
                    out.append((t, says, clause))
                    found = True
            pending = [] if found else topics
    return list(dict.fromkeys(out))


def feasibility(text, d):
    """The advice must agree with the board: same tier, same ✓ / ✗."""
    problems = []
    other = sorted({w for w in re.findall(r"\b(Safety|Target|Dream)\b", text) if w != d["tier"]})
    if other:
        problems.append(f"Calls the program {', '.join(other)}, but the board's tier is {d['tier']}.")
    marks = {c["label"]: c["result"] for c in d["checks"]}
    for topic, says_met, clause in claims(text):
        mark = marks.get(topic)
        if mark is None:
            continue
        board_met = {"✓": True, "✗": False}.get(mark)
        name = "budget" if topic == "Cost / year" else f"{topic} requirement"
        verb = ("is within" if says_met else "is over") if topic == "Cost / year" else ("is met" if says_met else "is not met")
        if board_met is None:
            problems.append(f'Says the {name} {verb} ("{clause}"), but the official page does not state it.')
        elif board_met != says_met:
            problems.append(f'Says the {name} {verb} ("{clause}"), but the board\'s check is {mark}.')
    return list(dict.fromkeys(problems))


def check(text, program, profile, scholarships, d, today):
    draft = {"answer": text, "programs": [], "plan": [], "checklist": [], "plain_text": True}
    return {
        "Fact-check": system2.fact_check(draft, {program["id"]: program}, [program], profile, scholarships, 1, today),
        "Feasibility": feasibility(text, d),
        "Guardrail": system2.guardrail("", draft)[0],
    }


def mock_reply(program, d, attempt):
    """Mock provider: draft 1 repeats the 12/11 mistake when GPA is met, so the send-back path shows."""
    gpa = next((c for c in d["checks"] if c["label"] == "GPA"), None)
    if attempt == 1 and gpa and gpa["result"] == "✓":
        return (f"[Mock] Your GPA of {gpa['student']} is below {program['school']}'s stated {gpa['required']} "
                "requirement [1].")
    gap = d["gaps"][0]["text"] if d["gaps"] else "no gap"
    return (f"[Mock] {program['school']} is {d['tier']} for you ({gap}) [1]. "
            "Confirm the requirements on the official page before you apply.")


# ---------------------------------------------------------------- the pipeline
def ask(llm, program, profile, scholarships, d, today, provider, model, language):
    """llm(mode, system, messages, mock) -> (text, usage) or None. Returns the advice dict:
    text, verification {agent: {status, revisions, issues}}, attempts, llm_calls, tokens,
    seconds, cached (bool), saved_at."""
    key = cache_key(profile, program, provider, model, language)
    t0 = time.perf_counter()
    hit = cached(key)
    if hit:
        return {**hit, "cached": True, "llm_calls": 0, "seconds": round(time.perf_counter() - t0, 3),
                "tokens": {"input": 0, "output": 0}, "first": hit.get("first")}
    system = prompt(program, profile, d, today, language)
    messages = [{"role": "user", "content": f"Advice for {program['school']}, {program['program']}."}]
    failed_rounds = {a: 0 for a in AGENTS}
    tokens, calls, text, issues = {"input": 0, "output": 0}, 0, None, {a: [] for a in AGENTS}
    usage_note = None
    for attempt in range(1, MAX_RETRIES + 2):
        mode = "Advisor draft" if attempt == 1 else f"Advisor revision {attempt - 1}"
        got = llm(mode, system, messages, lambda: mock_reply(program, d, attempt))
        if got is None:
            break
        calls += 1
        reply, usage = got
        for k, n in (("input", usage.get("input_tokens")), ("output", usage.get("output_tokens"))):
            if n is None:
                usage_note = usage.get("usage_note", "not returned by the API")
            else:
                tokens[k] += n
        text = reply.strip()
        issues = check(text, program, profile, scholarships, d, today)
        failing = {a: v for a, v in issues.items() if v}
        if not failing:
            break
        for a in failing:
            failed_rounds[a] += 1
        if attempt > MAX_RETRIES:
            break
        messages = messages + [{"role": "assistant", "content": reply}, {"role": "user", "content": (
            "VERIFIER FEEDBACK — your advice failed these checks:\n- "
            + "\n- ".join(f"{a}: {x}" for a, v in failing.items() for x in v)
            + "\nRewrite the advice so every point is fixed. Keep the same length and language.")}]
    if text is None:
        return None
    verification = {a: {"status": "failed" if issues[a] else "revised" if failed_rounds[a] else "pass",
                        "revisions": failed_rounds[a], "issues": issues[a]} for a in AGENTS}
    entry = {"text": text, "verification": verification, "attempts": calls, "language": language,
             "model": f"{provider} / {model}", "saved_at": datetime.now().isoformat(timespec="seconds"),
             "first": {"llm_calls": calls, "tokens": tokens, "seconds": round(time.perf_counter() - t0, 2),
                       "usage_note": usage_note}}
    passed = not any(issues.values())
    if passed:
        _save(key, entry)
    return {**entry, "cached": False, "llm_calls": calls, "tokens": tokens, "usage_note": usage_note,
            "seconds": entry["first"]["seconds"], "saved": passed}
