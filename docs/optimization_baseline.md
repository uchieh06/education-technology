# Optimization baseline: chat version (before the Departure Board)

Measured on the chat version of System 2, before the redesign. Step 6 will measure the Departure Board the same way and put both side by side in `docs/optimization_results.md`.

| Item | Value |
| --- | --- |
| Main source | `logs/system2_results.json` (the `scripts/run_tests.py` run of 2026-12-11 14:04; 4 cases, 8 questions) |
| Second source | `logs/runs.jsonl` (every real model call made in the app and the test runs, 2026-12-09 to 2026-12-17) |
| Model | `gpt-5.6-luna` via ATP Token, temperature 0.7, timeout 60 s |
| Data | `data/programs.json`, 11 real programs; scholarships are demo data |
| Pipeline per question | 3 MCP servers started over stdio → Advisor (LLM) → Fact-check, Feasibility, Guardrail (rules) → at most 2 revisions (LLM) |

## How each number was measured

- **LLM calls**: the draft plus any revisions. Every revision is one more call to the model.
- **MCP tool calls**: tool calls and resource reads. Starting a server is counted separately.
- **MCP time**: the time from the coordinator's own trace, including the 3 server starts.
- **Total time**: the time for one question, from the MCP calls to the checked answer.
- **Tokens: estimates, not measured.** The chat version does not record the token counts the API returns.
  - Input = system prompt (rules + the profile + the programs found) + earlier messages + the question.
  - Output = the model's reply.
  - Both are character counts ÷ 4. I rebuilt the system prompts with the same MCP search; no LLM was called.
  - Step 6 should record the API's real counts for both versions.

## 1. Cost per question (run of 2026-12-11)

| Case · question | Question type | LLM calls | MCP tool calls | MCP servers started | MCP time (s) | Total time (s) | Input tokens (est.) | Output tokens (est.) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L6 · plan my applications (Dream/Target/Safety + monthly plan) | Recommend + plan | 1 | 10 | 3 | 2.3 | 38.0 | 1,290 | 1,530 |
| L1 · same question, separate run | Recommend + plan | 1 | 10 | 3 | 2.6 | 37.2 | 1,290 | 1,450 |
| C1 · 1 Which US MBA programs should I consider? | Recommend | 1 | 6 | 3 | 3.0 | 37.3 | 1,060 | 610 |
| H3 · MS in Quantum Marketing at Manchester? | Check one program | 1 | 7 | 3 | 3.4 | 11.5 | 1,020 | 280 |
| C1 · 2 How important is the GMAT? | General follow-up | 1 | 6 | 3 | 4.4 | 10.2 | 1,330 | 110 |
| C1 · 3 How should I prepare my resume? | General follow-up | 1 | 6 | 3 | 2.9 | 12.8 | 1,450 | 310 |
| C1 · 4 What interview questions should I expect? | General follow-up | 1 | 6 | 3 | 3.2 | 11.1 | 1,760 | 260 |
| C1 · 5 Which of these schools fits my budget best? | Follow-up on an earlier answer | 1 | 6 | 3 | 2.3 | 7.2 | 2,030 | 120 |
| **Total (8 questions)** | | **8** | **57** | **24** | **24.1** | **165.3** | **≈ 11,200** | **≈ 4,700** |

### By question type

| Question type | Questions | LLM calls per question | MCP tool calls per question | Average time (s) |
| --- | --- | --- | --- | --- |
| Recommend schools (with or without a plan) | 3 | 1 | 6–10 | **37.5** |
| Check one program | 1 | 1 | 7 | 11.5 |
| General or follow-up question | 4 | 1 | 6 | 10.3 |
| **A 5-question conversation (C1)** | 5 | **5 in total** | 30 in total | **78.6 in total** |

In this run every draft passed all three checks the first time, so no question needed a revision.

## 2. Revisions across all real runs (`logs/runs.jsonl`)

The run above had no revisions. Over all real System 2 calls they do happen:

| Call | Count | Median time (s) | Mean time (s) |
| --- | --- | --- | --- |
| Draft (1 per question) | 68 | 16.8 | 21.5 |
| Revision 1 | 24 | 9.9 | 14.7 |
| Revision 2 | 4 | 28.5 | 34.0 |
| **Total** | **96 calls for 68 questions** | | |

- On average a question used **1.41 LLM calls**: 35% of questions needed at least one revision, and 6% needed two.
- These counts include the 12-09 test runs made while the verification rules were still being fixed, so 1.41 is an upper estimate. The 12-11 run after the fixes had no revisions.
- With "Compare with System 1" turned on, every question makes one more LLM call: 2 runs, 9.9 s and 12.8 s.

## 3. What the baseline shows

1. **Every question costs at least 1 LLM call**, even questions that need no AI. That includes general follow-ups (GMAT, résumé) and "which school fits my budget". A 5-question conversation is 5 calls and 78.6 s.
2. **Recommending schools is the most expensive question**: about 37 s and 1,700–2,800 tokens per question (input + output). Yet the tier, the requirement checks, the conversion to TWD and the deadlines are all worked out from the database. The model writes them out and the three checks then verify them.
3. **Input tokens grow during a conversation** because earlier messages are sent again: 1,060 tokens at question 1 of C1, 2,030 at question 5.
4. **MCP is not the bottleneck**: 2.3–4.4 s per question, and almost all of that (2.2–4.4 s) is starting the 3 servers. The MCP tool calls themselves take only a few milliseconds.
5. **Revisions add 41% more calls on average** (1.41 calls per question), each 10–35 s.

## 4. What Step 6 will measure for the Departure Board

The same four test students (P1–P4) will be measured on both versions:

| Metric | Chat version (this file) | Departure Board (Step 6) |
| --- | --- | --- |
| LLM calls to see recommended schools | 1 per question (up to 3 with revisions) | measure |
| Time to see recommended schools | ≈ 37.5 s | measure |
| MCP tool calls to see recommended schools | 6–10 + 3 server starts | measure |
| "Ask the advisor", first click | — | LLM calls, time, tokens |
| "Ask the advisor", same click again (cached) | — | LLM calls, time |
| Tokens per student | 1,700–2,800 per recommendation question (est.) | measure (real API counts) |
