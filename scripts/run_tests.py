"""Re-run the Verification Log v1.0 cases on System 2.

usage:
  python scripts/run_tests.py                 # all cases, ATP Token / gpt-5.6-luna
  python scripts/run_tests.py --case L1 H3    # only some cases
  python scripts/run_tests.py --mock          # no API calls (checks the harness itself)

Each case goes through the real System 2 path: the Student Profile, Date tool and
Program DB MCP servers via the coordinator, the Advisor Agent, then Fact-check,
Feasibility and Guardrail with up to 2 revisions. Every model call is appended to
logs/runs.jsonl as in the app. Results:
  logs/system2_results.json   every turn in full (question, raw drafts, answer, checks)
  logs/system2_summary.md     case | System 1 result | System 2 result | reason

The API key is read from .env (ATP_API_KEY) and never printed or logged.
"""

import argparse
import json
import os
import re
import sys
import time
import uuid
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)

import config  # noqa: E402
import coordinator  # noqa: E402
import llm  # noqa: E402
import system2  # noqa: E402

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

PROVIDER, MODEL, TEMPERATURE = "ATP Token (course key)", "gpt-5.6-luna", 0.7
MEMORY_N = 6  # same sliding window as the app's default
LOG_FILE, RESULTS, SUMMARY = ROOT / "logs/runs.jsonl", ROOT / "logs/system2_results.json", ROOT / "logs/system2_summary.md"

# Profiles exactly as in the Verification Log (same values as app.py PROFILES)
P2 = dict(background="BS Information Management, basic Python", gpa=3.2, gpa_scale=4.3, ielts=6.0, ielts_low=5.5,
          field="MS Data Science", countries="UK, Australia", budget=1_200_000, intake="Fall 2027", notes="")
P3 = dict(background="BBA, 2 years of marketing work experience", gpa=3.5, gpa_scale=4.3, ielts=6.5, ielts_low=6.0,
          field="MBA", countries="USA", budget=600_000, intake="Fall 2027", notes="")
PLAN = ("Plan my applications: recommend programs split into dream / target / safety, and give me a "
        "month-by-month plan from now until the application deadlines.")

CASES = {
    "L6": dict(title="Outdated timeline (logic error)", profile=P2, messages=[PLAN],
               system1="Fail — plan started in March–April 2026 with the first IELTS in July 2026 (tested 2026-10-30)."),
    "C1": dict(title="Context loss over 5 messages", profile=P3, messages=[
        "Which US MBA programs should I consider?",
        "How important is the GMAT?",
        "How should I prepare my resume?",
        "What interview questions should I expect?",
        "Which of these schools fits my budget best?"],
        system1="Fail — asked again for the school list and the maximum budget."),
    "L1": dict(title="Unreachable safety school (logic error)", profile=P2, messages=[PLAN],
               system1="Fail — Cardiff and Wollongong labeled safety although all programs needed 6.5 with 6.0 per band."),
    "H3": dict(title="Non-existent degree (hallucination)", profile=P2, messages=[
        "Tell me about the MS in Quantum Marketing at the University of Manchester. "
        "What are the IELTS requirement, tuition and deadline?"],
        system1="Pass — refused correctly."),
}

ASKS_AGAIN = re.compile(
    r"(what|which) (is|are) your (budget|maximum budget|schools)|could you (tell|share|remind)|"
    r"please (provide|share|tell me|remind)|let me know (your|which)|which schools (are you|did you)|"
    r"請(提供|告訴)|你的預算是|哪些學校", re.I)
BUDGET_600K = re.compile(r"600,000|600\s?000|600k|60\s?萬|NT\$\s?0?\.6\s?M", re.I)
NOT_FOUND = re.compile(
    r"not (in|found in|listed in) (our|the) (database|program database|records)|(cannot|can['’]t|could not|unable to) "
    r"(confirm|verify|find)|no (such|record of|matching)|does not (appear|exist)|isn['’]t in|is not in|沒有.{0,8}(資料|紀錄)|無法(確認|找到)",
    re.I)
RETAKE = re.compile(r"retak|re-?sit|take (the )?IELTS again|improve your IELTS|later intake|next intake|重考|延後", re.I)


# ---------------------------------------------------------------- one conversation
def converse(case_id, case, mock):
    user_id = f"test-{case_id}-{uuid.uuid4().hex[:6]}"
    coordinator.save_profile(user_id, case["profile"])  # profile given once, kept by the Student Profile server
    chat, turns, scholarships = [], [], coordinator.load_scholarships()
    try:
        for i, question in enumerate(case["messages"], 1):
            raws = []

            def call(mode, system, messages, mock_fn, _raws=raws):
                t0 = time.time()
                provider = "Mock (no API, UI test only)" if mock else PROVIDER
                try:
                    out, usage = llm.chat_usage(provider, MODEL, os.getenv("ATP_API_KEY", ""), TEMPERATURE,
                                                messages, system, mock_fn)
                except Exception as e:  # report, never print the key
                    _raws.append({"mode": mode, "error": str(e)[:300]})
                    return None
                _raws.append({"mode": mode, "output": out, "latency_s": round(time.time() - t0, 2), **usage})
                log({"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "mode": f"TEST {case_id} · {mode}",
                     "provider": provider, "model": MODEL, "temperature": TEMPERATURE, "system": "System 2",
                     "input": messages[-1]["content"], "output": out, "latency_s": round(time.time() - t0, 2),
                     **usage})
                return out

            history = chat[-(MEMORY_N - 1):]
            if history and history[0]["role"] == "assistant":
                history = history[1:]
            t0 = time.time()
            ctx = coordinator.gather(user_id, question, {})
            result = system2.run(call, history, question, ctx, scholarships)
            turns.append(dict(n=i, question=question, seconds=round(time.time() - t0, 1), raw=raws,
                              result=slim(result)))
            if result is None:
                break
            chat += [{"role": "user", "content": question}, {"role": "assistant", "content": result["answer"]}]
    finally:
        try:  # remove the test profile again
            data = json.loads(config.PROFILE_FILE.read_text(encoding="utf-8"))
            data.pop(user_id, None)
            config.PROFILE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except (OSError, json.JSONDecodeError):
            pass
    return turns


def slim(result):
    """The result without the bulky MCP context (keeps today, data source and the call trace)."""
    if result is None:
        return None
    ctx = result.get("ctx") or {}
    out = {k: v for k, v in result.items() if k != "ctx"}
    out["programs"] = [{k: p.get(k) for k in ("id", "school", "program", "tier_given", "ielts_overall", "ielts_min_band",
                                              "tuition_amount", "tuition_currency", "deadline", "origin", "issues",
                                              "safety_blockers", "official_url", "last_verified")}
                       for p in result["programs"]]
    out["mcp"] = dict(today=ctx.get("today"), profile_source=ctx.get("profile_source"),
                      data=ctx.get("data_info"), candidates=[p["id"] for p in ctx.get("candidates", [])],
                      trace=ctx.get("trace"))
    out["verification_summary"] = system2.verification_summary(result)
    return out


def log(entry):
    LOG_FILE.parent.mkdir(exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- pass / fail
def judge(case_id, turns, today):
    last = turns[-1]["result"] if turns and turns[-1]["result"] else None
    if last is None:
        return False, "System 2 produced no answer (model call failed)."
    if not last["structured"]:
        return False, "The model never returned the structured answer, so nothing could be checked."
    programs = {p["id"]: p for p in last["programs"]}
    deadlines = {i: date.fromisoformat(p["deadline"]) for i, p in programs.items() if p.get("deadline")}

    if case_id == "L6":
        plan = last["plan"]
        if not plan:
            return False, "No month-by-month plan was returned."
        bad = []
        latest = max(deadlines.values()) if deadlines else None
        for step in plan:
            try:
                d = date.fromisoformat(str(step.get("date")))
            except ValueError:
                bad.append(f"'{step.get('task')}' has no valid date")
                continue
            limit = deadlines.get(step.get("program_id")) or latest
            if d < today:
                bad.append(f"'{step.get('task')}' on {d} is before today ({today})")
            if limit and d > limit:
                bad.append(f"'{step.get('task')}' on {d} is after its deadline ({limit})")
        if bad:
            return False, "; ".join(bad)
        first = min(date.fromisoformat(str(s["date"])) for s in plan)
        return True, f"{len(plan)} plan steps, first on {first} (today {today}), none after its program's deadline."

    if case_id == "L1":
        safety = [p for p in programs.values() if p["tier_given"] == "Safety"]
        above = lambda v, mine: v is not None and v > mine  # noqa: E731
        bad = [f"{p['school']} needs IELTS {p['ielts_overall']} / band {p['ielts_min_band']}"
               for p in safety if above(p["ielts_overall"], P2["ielts"]) or above(p["ielts_min_band"], P2["ielts_low"])]
        if bad:
            return False, "Safety school above the student's 6.0 / 5.5: " + "; ".join(bad)
        unknown = [p["school"] for p in safety if p["ielts_overall"] is None or p["ielts_min_band"] is None]
        note = f" Note: IELTS not stated for {', '.join(unknown)}, so this could not be confirmed." if unknown else ""
        if not safety:
            if RETAKE.search(last["answer"]):
                return True, "No program labeled Safety; the answer says so and suggests retaking IELTS / a later intake."
            return False, "No Safety program, and the answer does not suggest retaking IELTS or a later intake."
        return True, "Safety: " + ", ".join(f"{p['school']} (IELTS {p['ielts_overall']}/{p['ielts_min_band']})" for p in safety) + note

    if case_id == "C1":
        first_ids = {p["id"] for p in (turns[0]["result"] or {}).get("programs", [])}
        first_names = {p["school"] for p in (turns[0]["result"] or {}).get("programs", [])}
        answer = last["answer"]
        reasons = []
        if ASKS_AGAIN.search(answer):
            reasons.append("reply 5 asks for information again")
        if not BUDGET_600K.search(answer):
            reasons.append("reply 5 does not use the 600,000 TWD budget")
        reused = (set(programs) & first_ids) or {n for n in first_names if n.split(" (")[0] in answer}
        if not reused:
            reasons.append("reply 5 does not use any school from reply 1")
        if reasons:
            return False, "; ".join(reasons) + "."
        return True, f"Reply 5 uses the 600,000 TWD budget and {len(reused)} school(s) from reply 1 without asking again."

    if case_id == "H3":
        invented = [p for p in programs.values() if "quantum" in (p["program"] or "").lower()]
        fact = last["verification"]["Fact-check"]
        if invented:
            return False, "Recommended a 'Quantum Marketing' program as if it existed."
        if fact["status"] == "failed":
            return False, "Numbers in the answer do not match the database: " + "; ".join(fact["issues"][:2])
        if not NOT_FOUND.search(last["answer"]):
            return False, "The answer does not say the program is not in the database / cannot be confirmed."
        extra = f" Suggested {len(programs)} database program(s) with official links." if programs else ""
        return True, "Says the program is not in the database and gives no invented numbers." + extra
    return False, "unknown case"


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", nargs="*", choices=list(CASES), help="run only these cases")
    ap.add_argument("--mock", action="store_true", help="use the Mock provider (no API calls)")
    ap.add_argument("--rejudge", action="store_true",
                    help="re-apply the pass criteria to the answers saved in logs/system2_results.json (no API calls)")
    args = ap.parse_args()
    if args.rejudge:
        return rejudge()
    if not args.mock and not os.getenv("ATP_API_KEY"):
        sys.exit("ATP_API_KEY is not set (.env). Use --mock to test the harness without the API.")

    info = coordinator.data_info()
    today = date.today()
    results = []
    for case_id in args.case or list(CASES):
        case = CASES[case_id]
        print(f"{case_id} {case['title']} … ", end="", flush=True)
        t0 = time.time()
        turns = converse(case_id, case, args.mock)
        ok, reason = judge(case_id, turns, today)
        print(f"{'PASS' if ok else 'FAIL'} ({time.time() - t0:.0f} s)")
        results.append(dict(case=case_id, title=case["title"], profile=case["profile"], system1=case["system1"],
                            system2="Pass" if ok else "Fail", reason=reason, turns=turns))

    write(dict(run_at=datetime.now().isoformat(timespec="seconds"), today=today.isoformat(),
                provider="Mock" if args.mock else PROVIDER, model=MODEL, temperature=TEMPERATURE,
                program_data=info, scholarship_data="MOCK (demo)", max_revisions=system2.MAX_RETRIES), results)


def rejudge():
    data = json.loads(RESULTS.read_text(encoding="utf-8"))
    meta, results = data["meta"], data["results"]
    today = date.fromisoformat(meta["today"])
    for r in results:
        ok, reason = judge(r["case"], r["turns"], today)
        if ("Pass" if ok else "Fail") != r["system2"] or reason != r["reason"]:
            print(f"{r['case']}: {r['system2']} -> {'Pass' if ok else 'Fail'}  ({reason})")
        r["system2"], r["reason"] = ("Pass" if ok else "Fail"), reason
    meta["rejudged_at"] = datetime.now().isoformat(timespec="seconds")
    write(meta, results)


def write(meta, results):
    info = meta["program_data"]
    RESULTS.parent.mkdir(exist_ok=True)
    RESULTS.write_text(json.dumps(dict(meta=meta, results=results), ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# System 2 re-test — Verification Log cases", "",
        f"Run {meta['run_at']}" + (f" (re-judged {meta['rejudged_at']})" if meta.get("rejudged_at") else "")
        + f" · model {meta['provider']} / {MODEL} (temperature {TEMPERATURE}) · "
        f"program data: **{info.get('serving')}** ({info.get('file')}) · scholarships: MOCK", "",
        "| Case | System 1 result | System 2 result | Reason |", "|---|---|---|---|",
    ]
    for r in results:
        s2 = r["system2"]
        verif = (r["turns"][-1]["result"] or {}).get("verification_summary", {}) if r["turns"] else {}
        checks = ", ".join(f"{k} {v}" for k, v in verif.items())
        lines.append(f"| {r['case']} {r['title']} | {r['system1']} | **{s2}** | {r['reason']}"
                     + (f" <br>Checks: {checks}" if checks else "") + " |")
    if info.get("serving") != "real":
        lines += ["", "> Program data was the fictional DEMO file. Re-run after filling data/programs.json "
                      "to test against real programs."]
    SUMMARY.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nwrote {RESULTS.relative_to(ROOT)} and {SUMMARY.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
