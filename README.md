# Study Abroad Pathway Advisor — v2.1 Departure Board

**AI Language Model System Integration · Group 11 · Final project**

An advisor that helps Taiwanese students plan master's applications abroad. Students enter their scores once ("Check in"). An airport-style **departure board** then lists every matching program, with its tier, budget fit, deadline countdown and status, all computed by **MCP servers + rules, without an LLM**. The LLM is called only when a student presses **Ask the advisor** on one program. That advice is checked by three verification agents before it is shown, and then cached.

> **中文摘要**：協助台灣學生規劃海外碩士申請的顧問。學生填一次成績後，機場出發看板會列出符合的學程，以及每個學程的分級、預算、截止日倒數和狀態。這些全部由 MCP server 和規則計算，不呼叫 LLM。只有按「Ask the advisor」時才呼叫一次 LLM，建議會先經過三個驗證 agent 檢查才顯示，之後存進快取。

| Version | What changed | Git tag |
| --- | --- | --- |
| v1.0 | Final demo (18 Dec 2026): chat version of System 2, one LLM call per question | `v1.0-demo` |
| v2.0 | Redesign after the review: departure board + rule-based decision model; the chat kept as *Legacy chat* | `v2.0-board` |
| **v2.1** | MCP servers started once and their sessions reused: board load 2.46 s → 0.063 s | `v2.1-mcp-reuse` |

---

## 1. Project Overview & Core Pain Points

| Pain point | What goes wrong |
| --- | --- |
| Scattered information | Entry requirements, tuition and deadlines sit on separate school websites and change every year. |
| Students don't know what they are missing | Test scores, prerequisites or documents are missed. |
| AI answers can't be trusted | In our System 1 tests the model sounded fluent and confident but was wrong in 4 of 5 cases: invented numbers, a "Safety" school the student did not qualify for, plans that started in the past. |
| Chat is expensive | Every question costs an LLM call (about 40 s for a recommendation), even when the answer can be computed from data. This was the reviewers' main comment on v1. |

**Target users**
- *Primary*: Taiwanese students applying for master's programs abroad.
- *Secondary*: study-abroad advisors who need a quick, already-checked first draft.

**KPIs**

| KPI | Target | How v2.1 meets it |
| --- | --- | --- |
| Facts consistent with official pages | ≥ 95% | Every number comes from `data/programs.json`: 11 programs, each checked by hand against its official page, with `last_verified`. Fact-check sends back any figure in the advice that does not match. |
| Claims with a source | 100% | Every program shows its official link and verification date; the advice must cite it. |
| "Safety" schools the student really qualifies for | 100% | Safety is decided by a rule (all requirements stated and met, tuition within budget), the same rule as the Feasibility agent. Tested on 4 students × 11 programs. |
| Plans that start from today | 100% | The plan is counted back from each deadline by rules; no step is earlier than today (date from the `date_tool` MCP server). |
| Programs with an official link | 100% | Required field in every record. |
| Response time | < 20 s | Board: **0.06 s** (first load after the app starts: 2.2 s). Ask the advisor: 13.5 s median the first time, < 1 ms from the cache. |

> **中文摘要**：
> - **痛點**：資訊分散、學生不知道自己缺什麼、AI 回答不可信（System 1 測試 5 次錯 4 次）、聊天室每題都要呼叫 LLM，成本高（這是評審對 v1 的主要意見）。
> - **使用者**：申請海外碩士的台灣學生，以及需要已檢查初稿的留學顧問。
> - **KPI**：表格右欄說明 v2.1 用什麼機制達成。實測回應時間：看板 0.06 秒，Ask the advisor 第一次約 13.5 秒，快取不到 1 毫秒。

---

## 2. System Architecture & MCP Components

### 2.1 Architecture (poster version, 18 Dec 2026)

![System architecture, poster version (18 Dec 2026)](docs/architecture_poster.png)

The poster shows the **v1 chat flow**:
1. The student asks in the chat.
2. The Agent Coordinator (MCP client) gathers data from the MCP servers.
3. The Advisor Agent (LLM) drafts an answer.
4. Fact-check, Feasibility and Guardrail all have to pass. A failing draft goes back to the Advisor, at most 2 times.

### 2.2 What changed after 18 Dec: the Departure Board (v2.0 / v2.1)

```
Student ─ Check in (passport form)
   │
   ▼
Streamlit UI (src/app.py)
   ├─ Departure board ── decision.match() ── Decision model (rules, no LLM)
   │                         │                tier R1–R4 · status code · budget column · order
   │                         ▼ MCP (stdio)
   │                   Agent Coordinator (src/coordinator.py, MCP client)
   │                     each server started once and reused; restarted if it dies;
   │                     falls back to per-request servers if sharing fails
   │                         │
   │           program_db · date_tool · student_profile   (3 MCP servers)
   │
   ├─ Program details ── Ask the advisor (src/advisor.py) ── the ONLY LLM call
   │                       Advisor draft ─▶ Fact-check · Feasibility · Guardrail
   │                             ▲              │ fail → revise (max 2)
   │                             └──────────────┘
   │                       passed advice is cached (data/advice_cache.json)
   │
   ├─ My plan ── src/planner.py (rules, no LLM): steps counted back from each deadline
   │
   └─ Developer tools → Legacy chat: the v1 chat flow of the poster, kept for comparison
```

| | v1 (poster) | v2.1 |
| --- | --- | --- |
| Main screen | Chat | Departure board + program details + My plan |
| Who decides the tier | The LLM, checked by Feasibility | **Rules** (`src/decision.py`); the LLM only explains |
| LLM calls to see recommendations | 1 per question | **0** |
| Advice on one program | 1 call every time | 1 call the first time, **0 from the cache** |
| MCP servers | Started for every request | Started once per app process, sessions reused |
| Budget basis | Tuition + living cost where known | **Tuition only** for every program (living cost shown as reference) |
| Chat | Main feature | *Legacy chat* in Developer tools |

Measured results are in [docs/optimization_results.md](docs/optimization_results.md):
- Recommendations: about 40 s → 0.06 s, with 0 LLM calls.
- A 5-question session: 5 LLM calls → at most 2.

**Decision model** (`src/decision.py`; thresholds in `src/config.py`)

| Rule | When | Tier |
| --- | --- | --- |
| R1 | Every requirement stated and met, tuition within budget | Safety |
| R2 | Every academic requirement met, but over budget or IELTS / tuition not stated | Target |
| R3 | An academic gap that can be closed: IELTS ≤ 0.5 short; GPA ≤ 5 percentage points of its scale below | Target |
| R4 | A bigger academic gap | Dream |

- **Status** (the first that applies): CLOSED (deadline passed) → DELAYED (a requirement not met, with by how much) → CHECK OFFICIAL PAGE (IELTS, tuition or deadline not stated) → ON TIME.
- **Budget** has its own column, because the tier ignores cost: ✓ within budget / ✗ n% over / ? not stated.

#### Decision Model

The rules above form a **decision tree**, which is described in full in **[docs/decision_model.md](docs/decision_model.md)**. That page contains:
- the tree in the exact order `decide()` runs it (Mermaid diagrams for the chance and for the status);
- the thresholds from `config.py`;
- one real P1–P4 example per rule;
- the table of internal codes ↔ on-screen names (Safety = *Likely to get in*, ON TIME = *✓ Ready to apply*, …);
- why we chose rules instead of a weighted score or machine learning.

In the app:
- *How is this worked out?* below the board draws the same tree.
- Every program's details page shows the path it took, e.g. `IELTS 6.0 < 6.5 (gap 0.5, closable) → band 5.5 < 6.0 (gap 0.5, closable) → GPA ✓ → Target (R3)`.

> **Decision Model 中文摘要**：上面的規則就是一棵決策樹，完整說明在 [docs/decision_model.md](docs/decision_model.md)，包含判斷順序、門檻、P1–P4 的例子、內部代碼和畫面名稱的對照，以及為什麼不用加權分數或機器學習。看板下方會畫出這棵樹，詳細頁會顯示每間學校走過的路徑。

> **中文摘要**：
> - 海報上是 v1 的聊天流程：Advisor 起草，三個驗證 agent 檢查，不通過最多退回 2 次。
> - 12/18 之後改成出發看板：分級、狀態、預算、截止日由規則式 decision model 計算，不呼叫 LLM；LLM 只在 Ask the advisor 時解釋並給建議。
> - MCP server 改成只啟動一次並重用連線，預算一律只比學費。聊天室保留成 Developer tools 裡的 Legacy chat。

### 2.3 MCP servers (`src/mcp_servers/`, official MCP SDK `mcp` 1.30.0, FastMCP, stdio)

| Server | Tools | Resources | Prompts |
| --- | --- | --- | --- |
| `program_db` | `search_programs(country, field, max_tuition)` (`max_tuition` in TWD per year) · `get_program(program_id)` | `programs://all` (every record, JSON) · `programs://info` (which file is served, real or demo, and record counts) | None |
| `student_profile` | `get_profile(user_id)` · `update_profile(user_id, fields)` (incl. the My plan `plan` field) · `save_conversation(user_id, conversation_id, title, messages)` · `list_conversations(user_id)` · `get_conversation(user_id, conversation_id)` | None | None |
| `date_tool` | `today()` · `days_until(date)` | None | None |

- **None of the servers define MCP prompts.** Prompts live in the client code (`src/advisor.py`, `src/system2.py`).
- The servers are **started by the client over stdio**. You do not start them yourself (see section 3).
- They read their files on every call, so a reused session never serves stale data.
- The **Scholarship DB is not an MCP server.** It is fictional demo data (`data/scholarships_demo.json`) read directly. It is only shown as "if awarded" and never affects a tier or the budget. The poster marks it "DEMO · MCP next".

> **中文摘要**：三個 MCP server 的 Tools 和 Resources 如上表。**三個都沒有定義 Prompts**，prompt 寫在 client 端的程式裡。Server 由 client 透過 stdio 自動啟動，每次呼叫都會重新讀檔。獎學金資料是 demo，不經過 MCP，也不影響分級和預算。

### 2.4 External data

| Source | Used for |
| --- | --- |
| **Official university pages** | The source of every record in `data/programs.json`: IELTS, GPA where stated, tuition, deadline, intake, official link. Checked by hand; each record keeps `last_verified` and a `source_note`. Data older than 30 days is flagged in the UI and by `scripts/check_programs.py`. |
| **ATP Token API** (OpenAI-compatible, model `gpt-5.6-luna`) | The LLM behind Ask the advisor and Legacy chat. The key is read from `.env` (`ATP_API_KEY`) and is never written to code, logs or the repository. |
| Exchange rates | A fixed table in `src/config.py` (`FX_TO_TWD`, `FX_AS_OF`), not live rates. The rate used is shown next to every conversion. |

> **中文摘要**：學程資料全部來自各校官網，人工核對並記錄核對日期，超過 30 天會提醒。LLM 用 ATP Token API（`gpt-5.6-luna`），key 只放在 `.env`，不進程式碼、log 或 repo。匯率是 config 裡的固定表。

### 2.5 Multi-agent design

| Agent | Type | Job |
| --- | --- | --- |
| **Advisor** | LLM | Writes short advice for one program (how to close the gaps, what to confirm). It gets the board's tier and ✓ / ✗ as final. |
| **Fact-check** | Rules | Every score, fee and date must match the database, the profile or a TWD conversion at the configured rate. |
| **Feasibility** | Rules | No other tier may be named. Every "meets / below / within budget" claim about IELTS, the lowest band, GPA or the budget must match the board's ✓ / ✗. In Legacy chat it also checks Safety labels and plan dates. |
| **Guardrail** | Rules | No admission promises ("does not guarantee" is allowed), no leaked prompt, an attached SOP is treated as data, no ghost-written SOP. |

**Send-back loop**
- If any check fails, the draft goes back to the Advisor with the reasons, **at most 2 times**.
- Advice that still fails is shown with its failed checks and is **not** cached.

**Cache**
- Advice that passes all three checks is stored in `data/advice_cache.json` (git-ignored).
- The key is: student profile, program id, the program's `last_verified`, `FX_AS_OF`, provider + model, language and `RULES_VERSION`.
- The same request again costs **0 LLM calls**. Raising `config.RULES_VERSION` by 1 after a rule or prompt change makes old entries unused.
- The UI labels the advice "AI ADVICE, CHECKED" and adds "· CACHED" when it comes from the cache.

> **中文摘要**：
> - Advisor（LLM）負責寫建議；Fact-check、Feasibility、Guardrail 三個規則式 agent 負責檢查。
> - Feasibility 會比對建議裡「符合／低於」的說法，必須和看板的 ✓ / ✗ 一致，這修掉了 12/11 測試發現的 GPA 比較錯誤。
> - 不通過最多退回 2 次；通過的建議才存進快取。快取 key 包含學生資料、學校、核對日期、匯率版本、模型、語言和規則版本，同樣的問題第二次 0 次 LLM 呼叫。

---

## 3. Setup & Execution Guide

Requires **Python 3.12** and git. Run every command from the project root.

```bash
# 1. Get the code
git clone https://github.com/uchieh06/education-technology.git
cd education-technology

# 2. Virtual environment
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate

# 3. Dependencies (Streamlit, the official MCP SDK, model SDKs, tiktoken)
pip install -r requirements.txt

# 4. API key: copy the template, then put your key after ATP_API_KEY= in .env
cp .env.example .env                 # Windows: copy .env.example .env

# 5. Start the app (opens http://localhost:8501)
streamlit run src/app.py
```

- **The MCP servers start automatically.** The Agent Coordinator (`src/coordinator.py`) is the MCP client. It launches each server as a child process and talks to it over **stdio**. Since v2.1 each server is started once and then reused. Do not start the servers yourself.
- **No key?** The departure board, the program details and My plan work without one, because they make no LLM calls. For Ask the advisor or Legacy chat without spending API credit, choose **Mock** under *Model settings* in the sidebar.
- `.env` is git-ignored. **Never commit an API key.**
- After changing a module in `src/`, restart `streamlit run src/app.py`. Streamlit does not reload imported modules.

**Test an MCP server on its own**

```bash
python scripts/check_mcp.py                       # starts all 3 servers over stdio, lists their tools/resources, calls each once
python src/mcp_servers/program_db.py              # runs one server on stdio and waits for a client (Ctrl+C to stop)
npx @modelcontextprotocol/inspector python src/mcp_servers/program_db.py   # interactive test with the official MCP Inspector
```

**Run the tests**

```bash
python -m unittest discover -s tests -v           # 65 tests, no API calls (the MCP tests start real servers)
python scripts/check_programs.py                  # checks data/programs.json, lists stale records
python scripts/run_tests.py --mock                # Verification Log cases on Legacy chat, no API calls
python scripts/run_tests.py                       # the same with the real model (uses API credit)
python scripts/measure_mcp_reuse.py               # MCP cold start vs. reused sessions (no LLM)
python scripts/measure_optimization.py --mock     # before/after measurement harness, dry run
```

| Test file | Covers |
| --- | --- |
| `tests/test_decision.py` | Tiers R1–R4, GPA compared as a share of its scale, status codes, order, tuition-only budget, board = Feasibility (44 pairs), P1–P4 over MCP |
| `tests/test_advisor.py` | The 12-11 GPA error reproduced and blocked (English and Chinese), send-back and cache, at most 2 revisions, cache key |
| `tests/test_planner.py` | Plan dates, never before today or after the deadline, LATE steps, one IELTS step for several programs, rules from config |
| `tests/test_guardrail.py` | Negated guarantees pass, real promises are blocked |
| `tests/test_mcp_pool.py` | Session reuse, a killed server restarted, concurrent requests, fallback to per-request servers |
| `tests/test_fact_check.py` | Citation numbers and score gaps not read as IELTS scores, wrong fees, fake citations |

**Demo walk-through**
1. Load test profile **P2**: 4 Target and 1 Dream, all DELAYED (IELTS 0.5 short).
2. Load **P1** → *Edit my details* → Countries `Any`, Program `Data Science` → *Check in*: Safety / ON TIME programs.
3. Open **Adelaide** → *Ask the advisor* twice: the first time 1 AI call, the second time from the cache.

> **中文摘要**：
> - 需要 Python 3.12，所有指令都在專案根目錄執行。
> - 步驟：clone → 建立 venv → `pip install -r requirements.txt` → 把 `.env.example` 複製成 `.env` 並填入 `ATP_API_KEY` → `streamlit run src/app.py`。
> - **MCP server 由 client 透過 stdio 自動啟動，不用另外開**；v2.1 起只啟動一次並重用。
> - 沒有 key 也能用看板和 My plan，或在側欄選 Mock 試流程。
> - 單獨測試 MCP：`python scripts/check_mcp.py`，或用 MCP Inspector。跑測試：`python -m unittest discover -s tests -v`（65 個，不花 API）。

### Project structure

```
src/
  app.py                 Streamlit UI: check-in, departure board, program details, My plan, Legacy chat
  decision.py            Decision model: tier, status, budget column, order (no LLM)
  planner.py             My plan: steps counted back from each deadline (no LLM)
  advisor.py             Ask the advisor: advice, 3-agent checks, cache
  coordinator.py         Agent Coordinator: MCP client with shared sessions
  system2.py             Shared requirement checks + the 3 verification agents; Legacy chat pipeline
  llm.py                 Model calls (ATP Token / OpenAI / Anthropic / Gemini), returns token usage
  config.py              Exchange rates, tier thresholds, RULES_VERSION, PLAN_RULES, MCP_REUSE
  mcp_servers/           program_db.py · student_profile.py · date_tool.py
data/                    programs.json (11 real programs) · demo files; profiles/conversations/advice cache are git-ignored
docs/                    architecture_poster.png · decision_model.md · optimization_baseline.md · optimization_results.md · test_results_real.md · dev_notes.md
scripts/                 check_mcp.py · check_programs.py · run_tests.py · measure_optimization.py · measure_mcp_reuse.py
tests/                   65 unit tests
VERIFICATION_LOG.md      AI verification log (System 1 defects, System 2 results, how to reproduce)
.env.example             empty key template
```

> **中文摘要**：Python 原始碼都在 `src/`；`data/`、`docs/`、`scripts/`、`tests/` 在根目錄。

---

## 4. Team Contribution Table

> To be filled in by the team (contributions should add up to 100%).

| Name | Student ID | Modules | Contribution |
| --- | --- | --- | --- |
| | | | % |
| | | | % |
| | | | % |
| | | | % |
| | | | % |

> **中文摘要**：分工表待組員提供姓名、學號和負責模組。

---

## Documentation

- [VERIFICATION_LOG.md](VERIFICATION_LOG.md): System 1 defects, System 2 results on the same inputs, and how to reproduce each case.
- [docs/test_results_real.md](docs/test_results_real.md): real-data test of 11 Dec 2026, including the GPA comparison error the decision model now prevents.
- [docs/optimization_baseline.md](docs/optimization_baseline.md) · [docs/optimization_results.md](docs/optimization_results.md): before/after measurements, ATP token-count observations, MCP session reuse.
- [docs/dev_notes.md](docs/dev_notes.md): verifier false positives and a fabricated citation found during development.

## Known limitations

- Ask the advisor still takes about 11–30 s the first time. Only the second request for the same data is instant.
- Only 11 programs. With their own countries and field, P1 and P4 match a single program; the demo uses "Countries: Any".
- ATP's returned token counts are unstable: 24% of identical requests came back 3–18× the local count. Measurements therefore use LLM calls and time as the main metrics.
- Scholarship data is fictional demo data.

## Disclaimer

A course project. The advisor supports decisions and is not the final word: always confirm requirements and deadlines on the school's official page.

> **中文摘要**：這是課程專題，僅供決策參考。入學要求與截止日請一律以學校官網為準。
