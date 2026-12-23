"""Step 6: measure the departure board against the chat version (Legacy chat).

usage:  python scripts/measure_optimization.py            # real model, ATP Token / gpt-5.6-luna
        python scripts/measure_optimization.py --mock     # no API calls (checks the script)

Scenarios, each repeated REPEATS times:
  legacy    the 8 questions of the 12/11 baseline (L6, C1 x5, L1, H3) through the chat path
            (scripts/run_tests.converse = Student Profile / Date / Program DB MCP + Advisor + 3 agents)
  board     P1-P4: recommended schools on the departure board (decision.match: MCP + rules, no LLM)
  advisor   "Ask the advisor" for P1 (Any, Data Science) and P2, both on Adelaide: first click with an
            empty cache, then the same click again (served from the cache)

Every real model call is counted; the script stops before call number CALL_CAP + 1.
Token counts: "api" = what the API returned (None if it returned nothing); "local" = the prompt
(system + messages) counted here with tiktoken o200k_base — a local count, NOT the billed number.
Writes logs/optimization_measure.json. The API key is read from .env and never printed.
"""

import argparse
import json
import os
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
os.chdir(ROOT)

import tiktoken  # noqa: E402

import advisor  # noqa: E402
import coordinator  # noqa: E402
import decision  # noqa: E402
import llm  # noqa: E402
import run_tests  # noqa: E402  (loads .env)

REPEATS, CALL_CAP = 3, 60
OUT = ROOT / "logs/optimization_measure.json"
ENC = tiktoken.get_encoding("o200k_base")
P1 = dict(background="BS Information Management, 2 software engineering internships", gpa=3.8, gpa_scale=4.3,
          ielts=7.5, ielts_low=7.0, field="MS Computer Science", countries="UK", budget=1_500_000,
          intake="Fall 2027", notes="")
P4 = dict(background="BA Foreign Languages, no programming or statistics courses", gpa=3.0, gpa_scale=4.3,
          ielts=7.0, ielts_low=6.5, field="MS Information Systems", countries="Any", budget=1_000_000,
          intake="Fall 2027", notes="")
STUDENTS = {"P1": P1, "P2": run_tests.P2, "P3": run_tests.P3, "P4": P4}
ADVISOR = {"P1 (Any, Data Science)": dict(P1, countries="Any", field="Data Science"), "P2": run_tests.P2}

calls = []  # every model call: scenario, mode, api tokens, local tokens, latency
scenario = {"name": ""}
real_chat_usage = llm.chat_usage


class CapReached(RuntimeError):
    pass


def counted_chat_usage(provider, model, key, temp, messages, system, mock=None):
    real = not provider.startswith("Mock")
    if real and sum(1 for c in calls if c["real"]) >= CALL_CAP:
        raise CapReached(f"stopped: {CALL_CAP} real model calls reached")
    local = len(ENC.encode(system or "")) + sum(len(ENC.encode(m["content"])) for m in messages)
    t0 = time.perf_counter()
    text, usage = real_chat_usage(provider, model, key, temp, messages, system, mock)
    calls.append(dict(scenario=scenario["name"], real=real, local_in=local, local_out=len(ENC.encode(text or "")),
                      api_in=usage.get("input_tokens"), api_out=usage.get("output_tokens"),
                      seconds=round(time.perf_counter() - t0, 2)))
    return text, usage


llm.chat_usage = counted_chat_usage  # run_tests and the advisor both call llm.chat_usage


def mcp_calls(trace):
    return sum(1 for t in trace or [] if "start" not in t.get("tool", ""))


def legacy(rep, mock):
    out = []
    for case_id in ("L6", "C1", "L1", "H3"):
        scenario["name"] = f"legacy {case_id} rep{rep}"
        before = len(calls)
        turns = run_tests.converse(case_id, run_tests.CASES[case_id], mock)
        mine = calls[before:]
        i = 0
        for t in turns:
            n = len(t["raw"])
            per = mine[i:i + n]
            i += n
            out.append(dict(rep=rep, case=case_id, turn=t["n"], question=t["question"], seconds=t["seconds"],
                            llm_calls=n, mcp_calls=mcp_calls(((t["result"] or {}).get("mcp") or {}).get("trace")),
                            api_in=sum(c["api_in"] or 0 for c in per) if all(c["api_in"] is not None for c in per) else None,
                            api_out=sum(c["api_out"] or 0 for c in per) if all(c["api_out"] is not None for c in per) else None,
                            local_in=sum(c["local_in"] for c in per), local_out=sum(c["local_out"] for c in per),
                            checks=(t["result"] or {}).get("verification_summary")))
    return out


def board(rep):
    out = []
    for name, prof in STUDENTS.items():
        t0 = time.perf_counter()
        r = decision.match(prof)
        out.append(dict(rep=rep, student=name, seconds=round(time.perf_counter() - t0, 2), llm_calls=0,
                        mcp_calls=mcp_calls(r["trace"]), programs=len(r["rows"]),
                        tiers={d["id"]: d["tier"] for d in r["rows"]}))
    return out


def advise(rep, provider, model):
    out = []
    for name, prof in ADVISOR.items():
        r = decision.match(prof)
        d = next(x for x in r["rows"] if x["id"] == "AU-ADL-MDS")
        program, today = r["programs"]["AU-ADL-MDS"], date.fromisoformat(r["today"])

        def fn(mode, system, messages, mock_fn):
            text, usage = llm.chat_usage(provider, model, os.getenv("ATP_API_KEY", ""), run_tests.TEMPERATURE,
                                         messages, system, mock_fn)
            run_tests.log({"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "mode": f"MEASURE · {mode}",
                           "provider": provider, "model": model, "temperature": run_tests.TEMPERATURE,
                           "system": "Ask the advisor", "input": messages[-1]["content"], "output": text,
                           "latency_s": calls[-1]["seconds"], **usage})
            return text, usage

        with tempfile.TemporaryDirectory() as tmp:  # an empty cache for every repetition
            advisor.CACHE_FILE = Path(tmp) / "advice_cache.json"
            for click in ("first", "second"):
                scenario["name"] = f"advisor {name} {click} rep{rep}"
                before = len(calls)
                t0 = time.perf_counter()
                a = advisor.ask(fn, program, prof, [], d, today, provider, model, "English")
                mine = calls[before:]
                out.append(dict(rep=rep, student=name, click=click, seconds=round(time.perf_counter() - t0, 3),
                                llm_calls=len(mine), cached=a["cached"],
                                api_in=sum(c["api_in"] or 0 for c in mine) if mine and all(c["api_in"] is not None for c in mine) else (0 if not mine else None),
                                api_out=sum(c["api_out"] or 0 for c in mine) if mine and all(c["api_out"] is not None for c in mine) else (0 if not mine else None),
                                local_in=sum(c["local_in"] for c in mine), local_out=sum(c["local_out"] for c in mine),
                                checks={k: v["status"] for k, v in a["verification"].items()}))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true")
    args = ap.parse_args()
    provider = "Mock (no API, UI test only)" if args.mock else run_tests.PROVIDER
    if args.mock:
        run_tests.PROVIDER = provider
    result = dict(meta=dict(run_at=datetime.now().isoformat(timespec="seconds"), today=date.today().isoformat(),
                            provider=provider, model=run_tests.MODEL, repeats=REPEATS, call_cap=CALL_CAP,
                            local_tokenizer="tiktoken o200k_base (local count, not billing)"),
                  legacy=[], board=[], advisor=[], stopped=None)
    try:
        for rep in range(1, REPEATS + 1):
            result["board"] += board(rep)
            result["advisor"] += advise(rep, provider, run_tests.MODEL)
            result["legacy"] += legacy(rep, args.mock)
            print(f"rep {rep} done · real model calls so far: {sum(1 for c in calls if c['real'])}", flush=True)
    except CapReached as e:
        result["stopped"] = str(e)
        print(e, flush=True)
    result["calls"] = calls
    result["real_calls"] = sum(1 for c in calls if c["real"])
    if result["real_calls"] >= CALL_CAP and not result["stopped"]:  # run_tests swallows the error itself
        result["stopped"] = f"stopped: {CALL_CAP} real model calls reached (later calls were blocked)"
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"real model calls: {result['real_calls']} · written {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
