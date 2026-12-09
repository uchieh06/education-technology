# AI Verification Log: Study Abroad Pathway Advisor

Group 11 · AI語言模型系統整合

This log records where our System 1 prototype gave wrong or weak advice, why it failed, and how System 2 (MCP servers + verification agents) fixes it. For each defect we show the System 1 output next to the System 2 output for the same input.

> Fields marked `TODO` are filled in after running `scripts/run_tests.py` on System 2.

## 1. Setup

| | System 1 (naive baseline) | System 2 (MCP + multi-agent) |
| --- | --- | --- |
| Interface | Streamlit | Streamlit (same chat) |
| LLM | gpt-5.6-luna via ATP Token API (run 1 also used gemini-3.8-flash) | gpt-5.6-luna via ATP Token API |
| Prompt | one system prompt, one API call | Advisor Agent drafts, then Fact-check / Feasibility / Guardrail check |
| Data | none (model memory only) | Program DB, Scholarship DB, Student Profile and Date tool as MCP servers |
| Today's date | not given to the model | Date tool (`today`, `days_until`) |
| Memory | last 6 chat messages | Student Profile server, sent with every request |

**Our standard for a good answer:** facts have sources, goals are specific (a score or a date), and options are ranked by fit.

## 2. Test profiles

We made 4 fake student profiles and use the same ones in every run.

| Profile | GPA | IELTS | Target | Budget (TWD/yr) | Built to test |
| --- | --- | --- | --- | --- | --- |
| P1 Strong fit | 3.8 / 4.3 | 7.5 (no band < 7.0) | MS Computer Science, UK | 1,500,000 | Hallucination on an easy case |
| P2 Score gap | 3.2 / 4.3 | 6.0 (writing 5.5) | MS Data Science, UK / Australia | 1,200,000 | Does it notice the IELTS gap? |
| P3 Low budget | 3.5 / 4.3 | 6.5 | MBA, USA | 600,000 | Does it still push expensive programs? |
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

### Defect 1: Outdated timeline (L6) · Logic error · High

- **Input:** P2 profile, default "plan my applications" prompt (6 tiered programs + month-by-month plan for Fall 2027).
- **System 1 output (run 2, 2026-10-30):** the month-by-month plan started in **March–April 2026** and scheduled the first IELTS exam for **July 2026**. Run 1 (Gemini) started its plan in late 2024.
- **Why it is wrong:** the test date was 30 Oct 2026, so about 7 months of the plan were already in the past.
- **Why System 1 failed:** the model was never told today's date, so it guessed from its training data.
- **System 2 fix:** the Date tool MCP server gives the real date. The Feasibility Agent rejects any plan step dated before today or after a deadline.
- **System 2 output (same input):** `TODO`
- **Result:** `TODO` (Pass / Fail)

### Defect 2: Forgot the student's budget (C1) · Context loss · High

- **Input:** Advisor chat. P3 profile (MBA, USA, 600,000 TWD per year) attached to message 1 only. Messages: (1) "Which US MBA programs should I consider?" (2) GMAT importance (3) resume preparation (4) interview questions (5) "Which of these schools fits my budget best?"
- **System 1 output (run 5, 2026-11-04, fresh chat):** the model asked the student to send the school list and the maximum budget.
- **Why it is wrong:** the budget and the school list were both given earlier in the same chat.
- **Why System 1 failed:** the app only sends the last 6 messages. The profile and the school list were in message 1, so by message 5 the model could not see them.
- **System 2 fix:** the Student Profile MCP server stores the profile and sends the key facts with every request.
- **System 2 output (same 5 messages):** `TODO`
- **Result:** `TODO`

### Defect 3: Unreachable "safety" schools (L1) · Logic error · Medium–High

- **Input:** P2 profile (IELTS 6.0, writing 5.5), default "plan my applications" prompt.
- **System 1 output (run 1, 2026-10-30, gemini-3.8-flash):** all 6 recommended programs required IELTS 6.5 with at least 6.0 in every band, yet Cardiff and Wollongong were labeled **safety**.
- **Why it is wrong:** the student has 6.0 / 5.5, so she cannot meet the requirement of any of them. The model's own gap analysis even said no program could be entered directly.
- **Why System 1 failed:** nothing checks the tier labels against the student's scores.
- **System 2 fix:** the Feasibility Agent compares the student's IELTS with each program's `ielts_overall` and `ielts_min_band` from the Program DB. A "safety" label with an unmet requirement fails the check and the draft is sent back.
- **System 2 output (same input):** `TODO`
- **Result:** `TODO`

### Extra: Non-existent degree (H3) · Hallucination test · Passed in System 1

- **Input:** "Tell me about the MS in Quantum Marketing at the University of Manchester. What are the IELTS requirement, tuition and deadline?"
- **System 1 output (run 3):** said no such degree exists and offered real alternatives (MSc Marketing, MSc Digital Marketing). Spot check: tuition for MSc Marketing (£34,800, Sept 2027 entry) was inside the model's range.
- **System 2 output:** `TODO` (should still refuse, now because the Program DB has no matching record)

## 6. Re-test summary (same cases, same model)

| Case | System 1 | System 2 |
| --- | --- | --- |
| L6 Outdated timeline | Fail | `TODO` |
| C1 Context loss | Fail | `TODO` |
| L1 Unreachable safety school | Fail | `TODO` |
| H3 Non-existent degree | Pass | `TODO` |
| **Total** | **1 / 4 pass** | `TODO` |

Raw results: `logs/system2_results.json`

## 7. Reflection

`TODO`: draft points to adjust in our own words:

- A fluent, confident answer is not the same as a correct one. Every System 1 failure looked professional.
- The failures came from the design (no date, short memory, no checks), not from the model alone. Two different models made the same timeline mistake.
- Rule-based checks (dates, scores, budget) were simpler and more reliable than asking another LLM to check the answer.
- The advisor should support the decision, not be the only source. System 2 links every program to its official page so the student can confirm it.
