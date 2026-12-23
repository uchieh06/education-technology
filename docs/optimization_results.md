# Optimization results: chat version vs. departure board

Before = the chat version of System 2, now behind Developer tools → **Legacy chat** (one LLM call per question).
After = the **departure board**: matching, tiers, deadlines and the plan come from MCP + rules; the LLM is called only when the student presses **Ask the advisor**, and that answer is cached.

| Item | Value |
| --- | --- |
| Run | 2026-12-23 14:46, `python scripts/measure_optimization.py` (raw data: `logs/optimization_measure.json`) |
| Model | `gpt-5.6-luna` via ATP Token, temperature 0.7, 60 s timeout per call |
| Data | `data/programs.json`, 11 real programs |
| Repeats | every scenario 3 times; tables give the **median (min–max)** |
| API use | **31 requests**: 29 answered, 2 timed out (limit set beforehand: stop at 60) |
| Baseline for reference | `docs/optimization_baseline.md` (run of 2026-12-11) |

**Main metrics: LLM calls and time.** Tokens are given for reference only, in two columns:
- **API**: the count ATP returned. This count is unstable; see section 3.
- **Local**: the prompt and the reply counted by us with tiktoken `o200k_base`. **This is our own count, not the billed number.**

## 1. Before / after (for the slides)

| Task | Version | LLM calls | Time (s) | Tokens in / out, API | Tokens in / out, local (not billed) |
| --- | --- | --- | --- | --- | --- |
| **See recommended schools** | Before: ask the chat (L6, L1, C1 Q1; n = 9) | 1 per question | **40.6** (22.4–63.9) ¹ | 1,408 / 1,741 | 1,381 / 1,737 |
| | After: departure board (P1–P4; n = 12) | **0** | **2.2** (1.9–3.3) | 0 | 0 |
| | After + MCP session reuse (Step 4.5, P2; n = 3) ³ | **0** | **0.063** (0.058–0.064) | 0 | 0 |
| **Ask the advisor, first click** | After (P1, P2 on Adelaide; n = 6) | **1** (1–2) ² | **13.5** (11.1–19.9) | 2,727 (640–9,788) / 184 (177–402) | 628 (613–1,438) / 180 (173–345) |
| **Ask the advisor, second click (cache)** | After (n = 6) | **0** | **< 0.001** | 0 | 0 |
| **A 5-question conversation (C1)** | Before: 5 chat questions (n = 3) | **5** | **116.7** (83.6–140.9) | 8,240 (8,083–12,448) / 3,325 (3,287–3,424) | 8,035 (7,878–8,100) / 2,978 (2,952–3,122) |
| | After: board + Ask the advisor for 2 schools | **2** the first time, **0** after | ≈ 2.2 + 2 × 13.5 ≈ **29** the first time, 2.2 after | ≈ 2 × 650 / 2 × 180 (local) | |

¹ Includes 2 runs of L1 that hit the 60 s timeout and got **no answer**. Over answered questions only: 37.7 s (22.4–49.1).
² One draft was sent back once by Guardrail (a false positive, see section 4), so that click used 2 calls.
³ Every load after the first one in a running app. The first load after the app starts still starts the servers: 2.22 s (2.17–2.29). See section 6.

### In one line (for a slide)

| | Chat version | Departure board |
| --- | --- | --- |
| LLM calls to see recommended schools | 1 per question | **0** |
| Time to see recommended schools | ≈ 40 s (2 of 9 timed out) | **≈ 2 s** without reuse · **≈ 0.06 s** with MCP session reuse (the first load after the app starts: ≈ 2.2 s) |
| LLM calls for advice on one school | 1 per question, every time | **1 the first time, 0 after (cache)** |
| LLM calls for a 5-question session | 5 | **≤ 2** (only if "Ask the advisor" is pressed) |

### MCP per task

| Task | MCP tool calls | MCP servers started |
| --- | --- | --- |
| Chat: one question | 6–10 | 3 (student_profile, date_tool, program_db) |
| Board: see recommended schools | 3–7 (today, search_programs, one days_until per program with a deadline) | 2 (date_tool, program_db) |
| Ask the advisor (first and cached) | 0 (it uses the board's data) | 0 |

## 2. Chat version, by question type (rerun 2026-12-23, n = 3 per question)

| Question type | LLM calls | Time (s) | MCP calls | Tokens in / out, API | Tokens in / out, local |
| --- | --- | --- | --- | --- | --- |
| Recommend + plan (L6, L1) | 1 | 45.9 (37.7–63.9) | 10 | 1,408 / 1,941 | 1,381 / 1,749 |
| Recommend (C1 Q1) | 1 | 28.9 (22.4–29.3) | 6 | 1,139 / 1,021 | 1,112 / 845 |
| Check one program (H3) | 1 | 17.7 (12.3–21.2) | 7 | 5,222 (1,079–19,454) / 541 | 1,052 / 399 |
| General follow-up (C1 Q2–4) | 1 | 18.8 (12.3–53.4) | 6 | 1,708 (1,469–6,018) / 553 | 1,661 / 503 |
| Follow-up on an earlier answer (C1 Q5) | 1 | 18.1 (16.8–18.2) | 6 | 2,093 / 806 | 2,046 / 700 |
| **All 8 questions** | **1** | **22.0** (12.3–63.9) | 6 (0–10) | | |

- **Revisions**: no draft was sent back in this run.
- **Timeouts**: L1 ("plan my applications") timed out at 60 s in 2 of its 3 runs. The student would have waited about 64 s and then seen "the model did not answer". This is the longest chat question.
- **Compared with the 12-11 baseline**: the same questions were slower this time (recommendation 37.5 s → 40.6 s; C1 78.6 s → 116.7 s). The prompts are the same apart from the budget wording, so this is mostly how fast ATP answered on the day. That is why every number here is a median over 3 runs.

## 3. ATP's token counts are not stable

The same request, sent several times, does not always get the same input-token count back:

| Request | API input tokens over repeats | Local count |
| --- | --- | --- |
| Ask the advisor, P2 · Adelaide | 4,798 · 4,798 · 655 (and 4,798 / 655 / 655 / 19,030 in the Step 4 checks) | 628 |
| Ask the advisor, P1 · Adelaide | 4,783 (+ 5,005 revision) · 640 · 640 | 613 |
| Chat H3 | 1,079 · 19,454 · 5,222 | 1,052 |
| Chat C1 Q4 | 1,814 · 1,807 · 6,018 | 1,767 |

What we observed:
- **22 of 29 answered calls** look normal: API = local + 27 to 47 tokens (1.02–1.04×). That looks like a fixed per-request overhead, so in those calls our local count matches ATP.
- **7 of 29 (24%)** are **3.3× to 18.5×** the local count, for identical requests. For the advisor prompt the inflated value comes back as the same number again and again (4,798), not a random amount.
- Output tokens: in all 29 calls API ≥ local, up to 2.0×. The extra is likely hidden reasoning tokens; some responses list `reasoning_tokens` separately.
- Our guess, which we cannot prove: ATP sometimes routes a request to a backend that adds hidden context to the prompt.
- What this means here:
  - Token totals from ATP can swing by an order of magnitude for the same work, so **LLM calls and time are the main metrics**.
  - Tokens are reported as medians with ranges, next to the stable local count.
  - The 12-11 baseline estimate (characters ÷ 4) was close to the local count. For example, L6 was estimated at 1,290 and tiktoken counts 1,381 (−7%).

## 4. Errors fixed by the redesign, and one found while measuring (now fixed)

| | Before | After | Test |
| --- | --- | --- | --- |
| **12-11 GPA comparison error**: the model wrote "Your GPA of 3.2/4.3 is below Adelaide's stated 4.5/7 requirement". 74.4% is above 64.3%, so the student meets it. | Not caught: Fact-check only checks that the numbers exist, not "above / below" | 1. Tiers and ✓ / ✗ are computed by rules (GPA as a share of each scale), so the board cannot make this mistake. 2. If Ask the advisor writes it, Feasibility compares every "meets / below / within budget" claim with the board's ✓ / ✗ and sends the draft back. | `tests/test_advisor.py::FeasibilityClaims::test_reproduces_and_blocks_the_1211_gpa_error` (English), `::test_same_error_in_chinese`; `tests/test_decision.py::Tiers::test_gpa_compared_as_share_of_scale` |
| **Tier changes from run to run**: temperature 0.7 means the same profile can get a different tier | Possible | Tiers are rules: same profile → same board | `tests/test_decision.py::Order::test_same_input_same_board` |
| **Budget basis differs by school**: only Edinburgh had a living-cost figure, so its cost looked 39% higher | Tuition + living where known | Tuition only for every program, in the board and in Feasibility; living cost is shown as reference only | `tests/test_decision.py::Tiers::test_budget_is_tuition_only`, `::SameBasisAsFeasibility` (44 program × student pairs) |
| **Found while measuring: Guardrail false positive.** "Safety status does not guarantee admission." was read as an admission promise; the regex ignores "does not". | Affects the chat too (same `system2.guardrail`) | **Fixed after Step 6**: a promise only counts when nothing in the same clause negates it (does not / cannot / no / never / 不 / 無法 …). Real promises are still blocked, also when a negation sits in another clause. Before the fix it cost 1 extra call in 1 of 6 advisor clicks. | `tests/test_guardrail.py::NegatedGuarantee::test_caveat_found_while_measuring_passes`, `::NegatedGuarantee::test_other_negations_pass`, `::Promises::test_promises_are_blocked`, `::Promises::test_negation_in_another_clause_does_not_hide_a_promise` |

## 5. Limits

- **Ask the advisor still takes about 13 s the first time** (11–20 s here; up to about 30 s in the Step 4 checks). Only the second click for the same data is instant.
- **Only 11 programs.** P1 and P4 get a single program on the board with their own countries and field. The demo uses "Countries: Any" to show more.
- **Step 6's Legacy chat uses the new "tuition only" budget basis** (Step 3). Its prompt differs from the 12-11 baseline in this one rule, so the 12-11 and 12-23 chat runs are not exactly the same system.
- **The board took about 2.2 s in this run**, almost all of it starting 2 MCP servers. Step 4.5 (section 6) keeps the servers running and brings later loads to about 0.06 s.
- **Timing scope**: chat and advisor times are measured on the pipeline functions themselves (`scripts/run_tests.converse`, `advisor.ask`), not in the browser. The page redraw adds about 1–2 s in the app.
- **Repeats**: 3 per scenario. Enough to show the spread, not enough for statistics.

## 6. MCP session reuse (Step 4.5)

**Before**: every request started its MCP servers over stdio, then closed them.
**After**: each server is started **once per app process**, and its stdio session is kept open for every later request (`coordinator._Pool`).
- **On/off switch**: `config.MCP_REUSE`, or the environment variable `MCP_REUSE=0`.
- **Recovery**: a server that dies is started again and the request is retried once.
- **Fallback**: if the shared sessions fail completely, the app goes back to starting servers per request.
- **MCP log**: says "start + initialize" or "session reused" for every request.
- **No stale data**: the servers read their files on every call, so a reused session always returns current data.

`python scripts/measure_mcp_reuse.py` (no LLM; 3 runs each; **median (min–max)**; raw data `logs/mcp_reuse_measure.json`):

| Task | Cold: servers started per request (before) | Shared: first request after the app starts | Shared: reused |
| --- | --- | --- | --- |
| Board: see recommended schools (2 servers) | 2.46 s (2.42–2.81) | **2.22 s** (2.17–2.29) | **0.063 s** (0.058–0.064) |
| Legacy chat question, MCP part only (3 servers) | 3.66 s (3.58–3.67) | 3.20 s (3.10–3.22) | **0.052 s** (0.048–0.056) |
| Load the student profile (1 server) | 1.16 s (1.16–1.16) | 1.06 s (1.05–1.25) | **0.005 s** (0.005–0.006) |

- **The first request after the app starts still takes about 2.2 s for the board**, because the servers have to start. After that, every request reuses them: 35–40× faster for the board (0.063 s vs. 2.2–2.5 s).
- In the browser: board 1.5 s the first time, then 0.1–0.2 s when switching students. That includes the page redraw.

**Two problems found and fixed during development**

| Problem | Fix | Test |
| --- | --- | --- |
| **The retry went to a connection that was closing.** After a server was killed, the first request failed, but the old session was still shutting down and not yet marked dead. The retry was queued to it and failed too, so the app fell back to per-request servers instead of recovering. | The session is marked dead the moment a request fails, before it closes, so the retry starts a new server. | `tests/test_mcp_pool.py::Pool::test_killed_server_is_started_again` (checks the board is the same, the app is still in reuse mode, and there is exactly one program_db process) |
| **The restart did not appear in the MCP log.** The trace showed "session reused" although program_db had just been started again. | A request now reports whether its server had to be restarted, and the trace gets a "start + initialize · restarted after the session failed" row. | `tests/test_mcp_pool.py::Pool::test_killed_server_is_started_again` (checks the restart row), `::Pool::test_started_once_then_reused` |

**Stability**: `tests/test_mcp_pool.py`, 7 tests. The full suite was run 3 times in a row and passed 65/65 each time.

| Check | Test |
| --- | --- |
| Same board as with per-request servers | `test_same_board_as_per_request_servers` |
| Started once, then "session reused" | `test_started_once_then_reused` |
| One process per server after many requests | `test_one_process_per_server` |
| A killed server is started again inside the pool | `test_killed_server_is_started_again` |
| 4 threads × 5 requests at once, all correct | `test_concurrent_requests_from_threads` |
| A profile write is seen by the next read | `test_profile_writes_are_seen_by_the_next_read` |
| Falls back to per-request servers if the pool can't start | `test_falls_back_to_per_request_servers_when_the_pool_fails` |

No server processes are left after the app exits.
