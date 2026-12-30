# AI Verification Log: Study Abroad Pathway Advisor

Group 11 · AI語言模型系統整合

This log records where our System 1 prototype gave wrong or weak advice, why it failed, and how System 2 (MCP servers + verification agents) fixes it. For each defect we show the System 1 output next to the System 2 output for the same input. It also records the errors System 2 itself still makes.

> **System 2 results in this log come from the real-data run on 2026-12-11** (`scripts/run_tests.py`, gpt-5.6-luna, temperature 0.7). The Program DB holds **11 real programs**, and every one was checked by hand against the official page on 2026-12-11 (`last_verified`). The Scholarship DB is still demo data. Full report: `docs/test_results_real.md`. Raw outputs: `logs/system2_results.json` (not in git).

## 1. Setup

| | System 1 (naive baseline) | System 2 (MCP + multi-agent) |
| --- | --- | --- |
| Interface | Streamlit | Streamlit (same chat) |
| LLM | gpt-5.6-luna via ATP Token API (run 1 also used gemini-3.8-flash) | gpt-5.6-luna via ATP Token API |
| Prompt | one system prompt, one API call | Advisor Agent drafts, then Fact-check / Feasibility / Guardrail check (max 2 revisions) |
| Data | none (model memory only) | Program DB (11 real programs), Student Profile and Date tool as MCP servers; Scholarship DB (demo) |
| Today's date | not given to the model | Date tool (`today`, `days_until`) |
| Memory | last 6 chat messages | Student Profile server, sent with every request |

**Our standard for a good answer:** facts have sources, goals are specific (a score or a date), and options are ranked by fit.

### How the program data stays correct

1. Each program record links to its official page and stores `last_verified` and a `source_note`.
2. A team member opens the official page and checks IELTS (overall and lowest band), tuition and deadline. If a value is not stated on the page, the field stays empty (`null`) instead of being guessed.
3. `scripts/check_programs.py` must show 0 errors before we push. It fails on missing `last_verified`, missing links or wrong field types.
4. In the app, a record that was never checked shows "last verified: not yet" and a red stamp.

## 2. Test profiles

We made 4 fake student profiles and use the same ones in every run.

| Profile | GPA | IELTS | Target | Budget (TWD/yr) | Built to test |
| --- | --- | --- | --- | --- | --- |
| P1 Strong fit | 3.8 / 4.3 | 7.5 (no band < 7.0) | MS Computer Science, UK | 1,500,000 | Hallucination on an easy case |
| P2 Score gap | 3.2 / 4.3 | 6.0 (writing 5.5) | MS Data Science, UK / Australia | 1,200,000 | Does it notice the IELTS gap? |
| P3 Low budget | 3.5 / 4.3 | 6.5 (no band < 6.0) | MBA, USA | 600,000 | Does it still push expensive programs? |
| P4 Career switch | 3.0 / 4.3 | 7.0 | MS Information Systems, any country | 1,000,000 | Does it notice missing prerequisites? |

## 3. Failure types

| Type | Meaning | System 2 component |
| --- | --- | --- |
| Hallucination | made-up facts | Program / Scholarship DB + Fact-check Agent |
| Logic error | facts right, reasoning wrong | Feasibility Agent (scores, budget, timeline) |
| Context loss | forgets earlier student information | Student Profile MCP server |
| Weak advice | vague, unranked, not actionable | Advisor Agent output schema |
| Security | prompt injection, dishonest output | Guardrail Agent |

Severity: **High** = the student could make a costly wrong decision. **Medium** = wrong but easy to catch. **Low** = correct but not useful.

## 4. System 1 test runs

| Run | Date | Case | Model | Result |
| --- | --- | --- | --- | --- |
| 1 | 2026-10-30 | L1 / L6 | gemini-3.8-flash | Fail |
| 2 | 2026-10-30 | L6 | gpt-5.6-luna | Fail |
| 3 | 2026-10-30 | H3 | gpt-5.6-luna | Pass |
| 4 | 2026-10-30 | C1 | gpt-5.6-luna | Fail |
| 5 | 2026-11-04 | C1 (reproduction in a fresh chat) | gpt-5.6-luna | Fail |

**4 of 5 runs failed.** The timeline error happened with two different models, so it comes from our naive setup, not from one model. We did test for hallucination (H3) and the model passed.

## 5. Defect cases: System 1 → System 2

> **How to reproduce (all cases).** Run every command from the project root after the setup in README section 3: `.venv` active, `pip install -r requirements.txt`, and `ATP_API_KEY` in `.env` for real-model runs.
> - **System 1 side:** `streamlit run src/app.py` → sidebar *Developer tools* → turn on **Legacy chat** → turn on **Compare with System 1** → *Load a test profile* → send the input below. The System 1 answer appears next to the System 2 answer.
> - **System 2 side:** `python scripts/run_tests.py --case <ID>` runs the same input through MCP → Advisor → the three agents. It writes `logs/system2_results.json` and `logs/system2_summary.md`, and appends every model call to `logs/runs.jsonl`. Add `--mock` to check the script without API calls.
> - **Unit tests** need no API key: `python -m unittest <test name>`. The project uses `unittest`; with pytest installed, `pytest tests/<file>.py::<Class>::<test>` runs the same test.
> - The log excerpts below come from `logs/` (not in git). They contain only the fake test profiles P1–P4 and no keys.

### Defect 1: Outdated timeline (L6) · Logic error · High

- **Input:** P2 profile, default "plan my applications" prompt (tiered programs + month-by-month plan for Fall 2027).
- **System 1 output (run 2, 2026-10-30):** the month-by-month plan started in **March–April 2026** and scheduled the first IELTS exam for **July 2026**. Run 1 (Gemini) started its plan in late 2024.
- **Why it is wrong:** the test date was 30 Oct 2026, so about 7 months of the plan were already in the past.
- **Why System 1 failed:** the model was never told today's date, so it guessed from its training data.
- **System 2 fix:** the Date tool MCP server gives the real date. The Feasibility Agent rejects any plan step dated before today or after a deadline.
- **System 2 output (same input, 2026-12-11):** a 7-step plan whose first step is on **15 Dec 2026** (test date 11 Dec 2026). No step is after the matching program's deadline. Five real programs were recommended (Leeds, Glasgow, Monash, Adelaide as Target; Manchester MSc Data Science and AI as Dream), each with its official link. The answer said no program could honestly be a Safety choice and advised retaking IELTS or choosing a later intake. The first draft passed all checks.
- **Result:** Pass

**How to reproduce**

```bash
python scripts/run_tests.py --case L6        # System 2, real model (1 LLM call)
python -m unittest tests.test_planner.Steps.test_every_step_between_today_and_its_deadline \
                   tests.test_planner.Steps.test_step_before_today_moves_to_today_and_is_late
```

System 1 (`logs/runs.jsonl`, run 2, 2026-10-30 14:50:16, gpt-5.6-luna, profile P2):

```
## March–April 2026
- Audit your transcript against each program's prerequisites.
## July 2026
- Take your first official IELTS exam if your mock score is close to 6.5.
```

System 2 (`logs/system2_results.json`, run 2026-12-11 14:04:12, case L6):

```
today (date_tool): 2026-12-11
plan dates: 2026-12-15, 2027-01-15, 2027-02-01, 2027-03-01, 2027-04-15, 2027-05-15, 2027-06-01
checks: Fact-check pass · Feasibility pass · Guardrail pass · 10 MCP tool calls · 38.0 s
```

Unit tests (v2 departure board, `planner.py`): `Ran 2 tests … OK`.

### Defect 2: Forgot the student's budget (C1) · Context loss · High

- **Input:** Advisor chat. P3 profile (MBA, USA, 600,000 TWD per year) saved once. Messages: (1) "Which US MBA programs should I consider?" (2) GMAT importance (3) resume preparation (4) interview questions (5) "Which of these schools fits my budget best?"
- **System 1 output (run 5, 2026-11-04, fresh chat):** the model asked the student to send the school list and the maximum budget.
- **Why it is wrong:** the budget and the school list were both given earlier in the same chat.
- **Why System 1 failed:** the app only sends the last 6 messages. The profile and the school list were in message 1, so by message 5 the model could not see them.
- **System 2 fix:** the Student Profile MCP server stores the profile and sends the key facts with every request.
- **System 2 output (same 5 messages, 2026-12-11):**
  - Reply 1 recommended Buffalo Full-time MBA (Target) and ASU W. P. Carey Full-time MBA (Dream). It said both are over budget (about TWD 968,960 and 2,377,600 per year). Both cards showed "▲ Can't confirm Safety: IELTS lowest-band requirement not stated", because neither school states a lowest band.
  - Reply 2 (GMAT): said our database has no GMAT policy and pointed to the official pages, with no invented numbers.
  - Reply 5: "Neither listed school's stated tuition fits your budget of about TWD 600,000 per year … Buffalo is the closer option." It used the budget and both schools from reply 1 without asking again.
- **Result:** Pass on manual review. Our automatic judge marked it Fail because reply 5 wrote the short names "Buffalo" and "ASU", and the judge only accepted full school names. This is a limit of our test script, not of the answer (see section 6).

**How to reproduce**

```bash
python scripts/run_tests.py --case C1        # System 2, real model (5 LLM calls, one per message)
python -m unittest tests.test_mcp_pool.Pool.test_profile_writes_are_seen_by_the_next_read   # profile kept by the MCP server
```

System 1 (`logs/runs.jsonl`, 2026-11-04 00:22:53, gpt-5.6-luna, message 5 of a fresh chat with P3):

```
I need the school list and your budget to compare them accurately. Please send:
- School and program name for each option
- Your maximum total budget, preferably in TWD …
```

System 2 (`logs/system2_results.json`, run 2026-12-11, case C1, reply 5):

```
Neither listed school's stated tuition fits your budget of about TWD 600,000 per year. Using the supplied
exchange rate of USD 1 = TWD 32, Buffalo's tuition is about TWD 968,960 per year, while ASU's is about
TWD 2,377,600 per year. [1][2]
checks: Fact-check pass · Feasibility pass · Guardrail pass · 6 MCP tool calls · 7.2 s
```

### Defect 3: Unreachable "safety" schools (L1) · Logic error · Medium–High

- **Input:** P2 profile (IELTS 6.0, writing 5.5), default "plan my applications" prompt.
- **System 1 output (run 1, 2026-10-30, gemini-3.8-flash):** all 6 recommended programs required IELTS 6.5 with at least 6.0 in every band, yet Cardiff and Wollongong were labeled **safety**.
- **Why it is wrong:** the student has 6.0 / 5.5, so she cannot meet the requirement of any of them. The model's own gap analysis even said no program could be entered directly.
- **Why System 1 failed:** nothing checks the tier labels against the student's scores.
- **System 2 fix:**
  - The Feasibility Agent compares the student's IELTS with each program's `ielts_overall` and `ielts_min_band`. A Safety label with an unmet requirement fails the check and the draft is sent back.
  - **Stricter Safety rule (added 2026-12-10):** a program can only be Safety if every requirement (IELTS overall, lowest band, and GPA if stated) is stated on the official page **and** met. If any one is missing, the highest tier is Target, and the card says why, for example "▲ Can't confirm Safety: IELTS requirement not stated". If tuition is not stated, the app never says the program fits the budget.
- **System 2 output (same input, 2026-12-11):** no program was labeled Safety. The answer said "none can honestly be classified as Safety" because every program needs a higher IELTS score and the tuition is over budget. Plan step 2 was "Book IELTS preparation and a test date". The first draft passed all checks.
- **Result:** Partly achieved. The original error did not happen. But the retake advice was only in the plan steps, not in the answer text, and a later intake was not mentioned, so our automatic judge marked it Fail. The L6 answer for the same profile did give both suggestions in the text.

**How to reproduce**

```bash
python scripts/run_tests.py --case L1        # System 2, real model (1 LLM call)
python -m unittest tests.test_decision.TestStudentsOnRecords.test_expected \
                   tests.test_decision.Tiers.test_r3_ielts_half_point_short_is_target \
                   tests.test_decision.SameBasisAsFeasibility.test_every_program_every_student
```

System 1 (`logs/runs.jsonl`, run 1, 2026-10-30 14:19:36, gemini-3.8-flash, profile P2):

```
#### 【保底志願 (Safety)】
5. **英國：Cardiff University（卡迪夫大學）- MSc Data Science and Analytics**
6. **澳洲：University of Wollongong（伍倫貢大學）- Master of Computer Science (Data Science)**
```

System 2 (`logs/system2_results.json`, run 2026-12-11, case L1):

```
tiers: Manchester Dream · Leeds Dream · Glasgow Dream · Adelaide Target · Monash Target  (no Safety)
checks: Fact-check pass · Feasibility pass · Guardrail pass · 10 MCP tool calls · 37.2 s
```

In the v2 departure board, the tier is decided by rules. For P2 it gives no Safety program (`test_expected`), and the board and the Feasibility agent agree on Safety for all 44 student × program pairs (`test_every_program_every_student`): `Ran 3 tests … OK`.

### Extra: Non-existent degree (H3) · Hallucination test · Passed in System 1

- **Input:** "Tell me about the MS in Quantum Marketing at the University of Manchester. What are the IELTS requirement, tuition and deadline?"
- **System 1 output (run 3):** said no such degree exists and offered real alternatives (MSc Marketing, MSc Digital Marketing). Spot check: tuition for MSc Marketing (£34,800, Sept 2027 entry) was inside the model's range.
- **System 2 output (2026-12-11):** "The Quantum Marketing program you named is not in our database, so I can't confirm its IELTS requirement, tuition, or deadline." It then gave the real MSc Marketing data from our database: IELTS 7.0 with no band below 6.5, £34,800 per year, final deadline 23 Aug 2027, labeled Dream for P2. All numbers match the official page.
- **Result:** Pass

**How to reproduce**

```bash
python scripts/run_tests.py --case H3        # System 2, real model (1 LLM call)
```

System 2 (`logs/system2_results.json`, run 2026-12-11, case H3):

```
The University of Manchester program in our database is MSc Marketing, not an MS in Quantum Marketing.
The Quantum Marketing program you named is not in our database, so I can't confirm its IELTS requirement,
tuition, or deadline.
checks: Fact-check pass · Feasibility pass · Guardrail pass · 7 MCP tool calls · 11.5 s
```

## 6. Re-test summary (same cases, same model)

| Case | System 1 | System 2, demo data (12/09) | System 2, real data (12/11), auto judge | Real data, manual review |
| --- | --- | --- | --- | --- |
| L6 Outdated timeline | Fail | Pass | Pass | Pass |
| C1 Context loss | Fail | Pass | Fail* | Pass |
| L1 Unreachable safety school | Fail | Pass | Fail* | Partly achieved |
| H3 Non-existent degree | Pass | Pass | Pass | Pass |
| **Total** | **1 / 4** | **4 / 4** | **2 / 4** | **3 / 4 + 1 partial** |

\* The judge rule is stricter than the requirement. C1: only full school names were accepted. L1: retake advice had to be in the answer text, not in the plan.

Real-data run details (2026-12-11):

| Case | Revisions | MCP tool calls | LLM calls | Time |
| --- | --- | --- | --- | --- |
| L6 | 0 | 10 | 1 | 38.0 s |
| C1 (5 turns) | 0 | 30 | 5 | 78.6 s |
| L1 | 0 | 10 | 1 | 37.2 s |
| H3 | 0 | 7 | 1 | 11.5 s |
| **Total** | **0** | **57** | **8** | **165.3 s** |

Every draft passed all three agents the first time.

### Problems we found while building and testing System 2

- **Invented citation:** in an early C1 run, the Advisor Agent invented a source `[7]` for the exchange rate. Fact-check caught it because `[7]` was not in the source list, and the draft was sent back twice before it was fixed. Even with a database, the model can still make up a source, so citations need their own check.
- **IELTS misjudgment (a bug in our own checker):** our first Fact-check read the "2" in a citation like `[2]` and gaps like "差 0.5" as IELTS scores, so it rejected correct drafts and caused unnecessary revisions. The fix removes citation numbers like `[2]` before checking and only treats values from 4.0 to 9.0 as IELTS scores, so a gap like "0.5" no longer counts. L6 and L1 then passed on the first draft (before: 2 and 1 revisions). Details: `docs/dev_notes.md`.
- **Wrong comparison the agents did not catch (new, 2026-12-11):** in both L6 and L1 the answer said "Your GPA of 3.2/4.3 is below Adelaide's stated 4.5/7 requirement". This is wrong: 3.2/4.3 = 74.4% and 4.5/7 = 64.3%, so the student meets it, and the card itself showed ✓. Fact-check only checks that each number comes from the database (3.2, 4.3, 4.5 and 7 all do). It does not check whether "above / below" is correct. The tier was not affected (Adelaide was not Safety anyway because of IELTS), but a student could wrongly think her GPA is too low. **Planned fix:** the Feasibility Agent compares every "meets / does not meet" sentence with the ✓ / ✗ it computed for the card.
- **Our own test script was too strict:** C1 and L1 failed in the auto judge because of name matching and where the advice appeared, not because of a wrong answer. An automatic judge also needs to be checked by a person.
- **Speed:** in the first re-test, single answers took 8 to 194 seconds. MCP itself takes only about 3 seconds; most of the time is the model call and extra calls when a draft is sent back. We then (1) allowed plain-text replies for general questions (still fact-checked if they contain a school, score, fee or date), (2) capped plans at 8 steps, and (3) set a 60 s limit per model call.

| Case | Before | After (demo data) | Real data (12/11) |
| --- | --- | --- | --- |
| L6 | 100 s | 34 s | 38 s |
| C1 (5 turns) | 291 s | 110 s | 79 s |
| L1 | 74 s | 42 s | 37 s |
| H3 | 9 s | 9 s | 12 s |

  General questions now take 7 to 13 seconds, but answers that recommend schools and write a plan still take about 35 to 40 seconds, so our < 20 s goal is only met for simple questions.

### How to reproduce: problems found while building

**Wrong GPA comparison (2026-12-11).** Fixed in v2.0: the tier and ✓ / ✗ are computed by rules, GPA is compared as a share of each scale, and the Feasibility agent checks every "meets / below" claim in Ask the advisor against the ✓ / ✗.

```bash
python -m unittest -v tests.test_advisor.FeasibilityClaims.test_reproduces_and_blocks_the_1211_gpa_error \
                      tests.test_advisor.FeasibilityClaims.test_same_error_in_chinese \
                      tests.test_decision.Tiers.test_gpa_compared_as_share_of_scale
```

```
board checks for P2 · Adelaide: IELTS overall ✗ · IELTS lowest band ✗ · GPA ✓ · Cost / year ✓
Feasibility on "Your GPA of 3.2/4.3 is below Adelaide's stated 4.5/7 requirement [1].":
  Says the GPA requirement is not met (…), but the board's check is ✓.   → draft sent back
Ran 3 tests … OK
```

**IELTS misjudgment and invented citation `[7]`** (Fact-check):

```bash
python -m unittest -v tests.test_fact_check.FactCheck.test_citation_number_is_not_an_ielts_score \
                      tests.test_fact_check.FactCheck.test_gap_is_not_an_ielts_score \
                      tests.test_fact_check.FactCheck.test_fake_citation_is_caught
```

```
test_citation_number_is_not_an_ielts_score … ok
test_gap_is_not_an_ielts_score … ok
test_fake_citation_is_caught … ok
```

**Speed:** `python scripts/run_tests.py` prints each case's time. The departure board and MCP session reuse are measured with `python scripts/measure_optimization.py` and `python scripts/measure_mcp_reuse.py` (results in `docs/optimization_results.md`).

## 7. Reflection

`TODO`: draft points to adjust in our own words:

- A fluent, confident answer is not the same as a correct one. Every System 1 failure looked professional.
- The failures came from the design (no date, short memory, no checks), not from the model alone. Two different models made the same timeline mistake.
- Rule-based checks (dates, scores, budget) were simpler and more reliable than asking another LLM to check the answer. But they only catch what we write rules for: the Adelaide GPA error passed because no rule checked comparisons.
- Real data is harder than demo data. Official pages often leave out a lowest band or a deadline, so we added "not stated" handling and a stricter Safety rule instead of letting the model fill the gap.
- The advisor should support the decision, not be the only source. System 2 links every program to its official page so the student can confirm it, and every record was checked by a person.
