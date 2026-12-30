"""Step 4.5: MCP time with servers started per request vs. shared (reused) sessions. No LLM calls.

usage:  python scripts/measure_mcp_reuse.py      (writes logs/mcp_reuse_measure.json)

Tasks: board   = decision.match(P2)          (date_tool + program_db)
       chat    = coordinator.gather(question)  (the MCP part of one Legacy chat question: 3 servers)
       profile = coordinator.load_profile()    (student_profile)
Modes, each task REPEATS times:
       per_request  servers started for every request (the original way, MCP_REUSE=0)
       pool_first   the first request of a fresh app process: the shared servers start (new process each time)
       pool_reused  later requests in the same process: sessions reused
"""

import json
import os
import statistics as st
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)

import coordinator  # noqa: E402
import decision  # noqa: E402

REPEATS = 3
OUT = ROOT / "logs/mcp_reuse_measure.json"
P2 = dict(background="BS Information Management, basic Python", gpa=3.2, gpa_scale=4.3, ielts=6.0, ielts_low=5.5,
          field="MS Data Science", countries="UK, Australia", budget=1_200_000, intake="Fall 2027", notes="")
QUESTION = "Which UK data science programs fit my IELTS?"
TASKS = {
    "board": lambda: decision.match(P2),
    "chat": lambda: coordinator.gather("measure-user", QUESTION, P2),
    "profile": lambda: coordinator.load_profile("measure-user"),
}


def timed(fn):
    t0 = time.perf_counter()
    fn()
    return round(time.perf_counter() - t0, 3)


def first_call_in_fresh_process(task):
    code = (f"import sys; sys.path[:0] = [{str(ROOT / 'src')!r}, {str(ROOT / 'scripts')!r}]\n"
            f"import measure_mcp_reuse as m, coordinator\n"
            f"coordinator.REUSE = True\nprint(m.timed(m.TASKS[{task!r}]))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    return float(out.stdout.strip().splitlines()[-1])


def summary(v):
    return dict(median=round(st.median(v), 3), min=min(v), max=max(v), runs=v)


def main():
    result = {"repeats": REPEATS, "tasks": {}}
    for task, fn in TASKS.items():
        coordinator.REUSE = False
        per_request = [timed(fn) for _ in range(REPEATS)]
        pool_first = [first_call_in_fresh_process(task) for _ in range(REPEATS)]
        coordinator.REUSE = True
        coordinator.shutdown()
        fn()  # warm-up: starts the shared servers
        pool_reused = [timed(fn) for _ in range(REPEATS)]
        coordinator.shutdown()
        result["tasks"][task] = {"per_request": summary(per_request), "pool_first": summary(pool_first),
                                 "pool_reused": summary(pool_reused)}
        print(task, {k: v["median"] for k, v in result["tasks"][task].items()}, flush=True)
    OUT.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"written {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
