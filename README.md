# Study Abroad Pathway Advisor — System 2 (with System 1 baseline)

AI 語言模型系統整合 · 第 11 組 · 期末專題

一個幫學生規劃碩士申請的 AI 顧問：**每個回答在學生看到之前都先經過檢查**，每個推薦的學程都附上**官網連結**，讓學生自己確認。

System 2 用 **MCP server**（學程資料庫、學生檔案、日期工具）提供資料，再由三個**規則式驗證 agent**（Fact-check、Feasibility、Guardrail）檢查模型的回答。期中的 System 1（天真版：一個 prompt、一次呼叫、沒有資料來源）保留在「Compare with System 1」開關裡，可以並排比較。

## 問題

| 痛點 | 會出什麼錯 |
| --- | --- |
| 資訊分散 | 入學要求、學費、截止日散在各校網站，而且每年都會變。 |
| 不知道自己缺什麼 | 學生漏掉考試分數、先修課或申請文件。 |
| AI 的回答不可信 | 在我們的 System 1 測試中，模型的回答流暢又有自信，但 5 次裡錯了 4 次。 |

- **主要使用者**：申請海外碩士的台灣學生
- **次要使用者**：需要快速、已檢查過的初稿的留學顧問

### KPI 目標

| KPI | 目標 |
| --- | --- |
| 事實與官網一致的比例 | ≥ 95% |
| 有附來源的陳述 | 100% |
| 學生真的符合條件的「Safety」學校 | 100% |
| 從今天開始的計畫 | 100% |
| 附官網連結的學程 | 100% |
| 回應時間 | < 20 秒 |

## 系統架構

```
學生 → Streamlit 介面 → Agent Coordinator（MCP client）
                              │
              Advisor Agent ──草稿──▶ Fact-check · Feasibility · Guardrail
                    ▲                         │ 不通過 → 退回修正（最多 2 次）
                    └─────────────────────────┘
                              │ 透過 MCP 呼叫 tool（stdio）
          Program DB · Student Profile · Date tool（MCP server）
          Scholarship DB（目前是 MOCK，不經過 MCP）
```

| 元件 | 類型 | Tools / Resources | 狀態 | 檔案 |
|---|---|---|---|---|
| Agent Coordinator | MCP client | – | 每次提問啟動下面三個 server（stdio），透過 MCP 呼叫 tool；不通過的草稿退回 Advisor | `coordinator.py` |
| Advisor Agent | Agent（LLM） | – | ATP Token · `gpt-5.6-luna`，起草分級學校、每月計畫與 SOP 回饋，回傳 JSON | `system2.py`、`llm.py` |
| Fact-check | Agent（規則） | – | 回答裡的分數、學費、日期都要和資料庫一致 | `system2.py` |
| Feasibility | Agent（規則） | – | 依今天日期檢查分數、預算、截止日與計畫 | `system2.py` |
| Guardrail | Agent（規則） | – | 擋 prompt injection、保證錄取、代寫 SOP | `system2.py` |
| `program_db` | **真的 MCP server**（FastMCP、stdio） | `search_programs`、`get_program`；resource `programs://all`、`programs://info` | 資料來自 `data/programs.json`，還沒有真實資料時改用 demo 檔 | `mcp_servers/program_db.py` |
| `student_profile` | **真的 MCP server** | `get_profile`、`update_profile` | 存在 `data/profiles.json`（不進 git），重新整理或下次開啟都還在 | `mcp_servers/student_profile.py` |
| `date_tool` | **真的 MCP server** | `today`、`days_until` | 伺服器的真實日期 | `mcp_servers/date_tool.py` |
| Scholarship DB | **MOCK** | – | 虛構 demo 資料、一般 Python 讀檔，不經過 MCP；畫面上只有獎學金旁邊標「DEMO DATA」，而且**不算進預算檢查** | `data/scholarships_demo.json` |

LLM：`gpt-5.6-luna`，透過 ATP Token API（OpenAI 相容）。

**資料保持最新**：每筆學程都存官網連結和 `last_verified` 日期。超過 30 天沒確認的資料會在畫面上標紅章，提醒學生回官網確認；`scripts/check_programs.py` 會列出這些資料。

### 驗證規則重點

- **Fact-check**：學費、IELTS、日期（以及有提到的生活費參考值）都要和資料庫完全一致；唯一容許的是台幣換算的四捨五入（用設定匯率，差 1% 以內）。
- **Feasibility**：IELTS 總分與最低單項、GPA（沒有官方資料就顯示 not checked）、**只比學費** vs. 預算（生活費僅供參考，不列入預算比較；**不扣獎學金**，扣完的金額只當「if awarded」顯示）、截止日在今天之後；計畫每一步在今天之後、不晚於該學程截止日，**最多 8 步**。
- **Guardrail**：附上的 SOP 只當資料；不保證錄取；不代寫整篇 SOP。
- 一般問題（沒有推薦學校）可以用純文字回答，不必是 JSON；但只要文字裡有分數、金額或日期，一樣要過 Fact-check。
- 每次模型呼叫最多 **60 秒**。逾時會顯示提示；如果已經有檢查過的草稿，就顯示那份並標出未通過的檢查，不會卡住。
- 等待時會顯示即時進度（`st.status`）：啟動 MCP server → 讀學生檔案 → 查日期 → 搜尋學程 → 起草 → Fact-check → Feasibility → Guardrail → 修正 (1/2)…

## 專案結構

```
app.py                  # Streamlit 介面（System 2 + Compare with System 1）
coordinator.py          # Agent Coordinator（MCP client）
system2.py              # Advisor Agent 的 prompt 與三個驗證 agent
llm.py                  # 模型呼叫（ATP / OpenAI / Anthropic / Gemini，60 秒上限）
config.py               # 資料模式、固定匯率表、欄位別名
mcp_servers/            # program_db、student_profile、date_tool
data/
  programs.json         # Program DB（真實資料，從官網填寫）
  programs_demo.json    # 虛構 demo 學程
  scholarships_demo.json# 虛構 demo 獎學金（MOCK）
scripts/
  check_mcp.py          # 證明三個 server 真的走 MCP
  check_programs.py     # 檢查 programs.json 格式、列出過期資料
  run_tests.py          # 在 System 2 重跑 Verification Log 案例
docs/
  dev_notes.md          # 開發筆記：IELTS 誤判、假引用 [7]
screenshots/            # 海報用截圖
VERIFICATION_LOG.md     # AI 驗證紀錄
.env.example
requirements.txt
```

## 安裝與執行

需要 Python 3.12。

```bash
git clone https://github.com/uchieh06/education-technology.git
cd education-technology
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt    # 含官方 MCP SDK（mcp 1.x，FastMCP）

cp .env.example .env               # 填入 ATP_API_KEY（或其他家的 key）
streamlit run app.py
```

瀏覽器會自動開啟 http://localhost:8501 。側欄 Model settings 選 **Mock** 可以不花 API 費用試介面。`.env` 在 `.gitignore` 裡，**不要 commit API key**。

## MCP server

協調者每次提問會自己用 stdio 啟動 server，**不用另外開**。要單獨測試某個 server：

```bash
python mcp_servers/program_db.py        # 以 stdio 說 MCP，等 client 連線（Ctrl+C 結束）
npx @modelcontextprotocol/inspector python mcp_servers/program_db.py   # 用官方 Inspector 互動測試
```

| Server | Tools | Resources |
|---|---|---|
| `program_db` | `search_programs(country, field, max_tuition)`（`max_tuition` 是 TWD/年）、`get_program(program_id)` | `programs://all`、`programs://info` |
| `student_profile` | `get_profile(user_id)`、`update_profile(user_id, fields)` | |
| `date_tool` | `today()`、`days_until(date)` | |

證明它們真的是 MCP（另外啟動程序、走 stdio、列出 tool 和 resource、各呼叫一次）：

```bash
python scripts/check_mcp.py
```

學生檔案的 user id 放在網址 `?uid=…`，同一個網址重新開就會讀回同一份資料。側欄 **Developer tools → MCP log** 會列出上一個回答呼叫了哪些 MCP tool（server、tool、參數、毫秒）。

> 改了 `system2.py`、`coordinator.py` 等模組後要**重新啟動** `streamlit run app.py`，Streamlit 不會自動重新載入被 import 的模組。

## 資料模式（`config.py`）

- `DEMO_MODE = "auto"`（預設）：`data/programs.json` 只要有一筆真實資料，就只用真實資料；一筆都沒有時用虛構的 `programs_demo.json`。
- `True`：永遠用 demo 資料；`False`：只用真實資料（沒有就回答「資料庫裡沒有」）。
- 每筆學程帶 `origin: real | demo`，「DEMO DATA」標籤只出現在 demo 資料旁邊。
- 匯率是 `config.py` 裡的**固定表** `FX_TO_TWD`（不是即時匯率），卡片會顯示用了哪個匯率。Demo 前請手動更新並改 `FX_AS_OF`。

## 填寫 `data/programs.json`

1. 打開學程官網和入學要求頁面。
2. 複製一筆 `EXAMPLE` 紀錄，依官網填寫每個欄位（說明在檔案開頭的 `schema`）：
   - 必填：`id, school, program, country, city_code, degree, field, ielts_overall, ielts_min_band, tuition_amount, tuition_currency, intake, deadline, official_url, requirements_url, last_verified, source_note`
   - 選填（沒有官方資料就填 `null`，檢查會顯示「not checked: no official data」，不會用猜的）：`gpa_min, gpa_scale, living_cost_amount, living_cost_currency, living_cost_source, city`
   - `field` 請用 `Computer Science`、`Data Science`、`Business Administration`（MBA 用這個）、`Information Systems`、`Marketing`（`config.FIELD_ALIASES`），搜尋才找得到。
   - `last_verified` 填你看官網的日期；`source_note` 寫數字從哪裡來，**不要**以 `EXAMPLE` 開頭。
   - 預算檢查一律**只比學費**，每間學校基準一致；有官方生活費估計的學程，生活費只在詳細頁當參考資訊顯示，不列入預算比較。
3. 填完刪掉 3 筆 EXAMPLE 範本（它們本來就不會被使用）。
4. 檢查：

```bash
python scripts/check_programs.py
```

會列出格式錯誤（結束碼 1）、超過 30 天沒確認的資料、已過的截止日、還沒刪的 EXAMPLE。

## 重新測試（Verification Log 案例）

```bash
python scripts/run_tests.py              # L6、C1、L1、H3，用 ATP / gpt-5.6-luna
python scripts/run_tests.py --case L1    # 只跑某幾個
python scripts/run_tests.py --mock       # 不呼叫 API，只檢查測試程式本身
```

每個案例都走完整的 System 2（MCP → Advisor → 三個驗證 agent），模型呼叫也會寫進 `logs/runs.jsonl`。結果：

- `logs/system2_results.json`：每一輪的問題、模型原始輸出、最後答案、檢查結果、MCP 呼叫
- `logs/system2_summary.md`：案例 | System 1 結果 | System 2 結果 | 原因

| 案例 | 輸入 | 通過條件 |
|---|---|---|
| L6 過時的時間表 | P2，「plan my applications」 | 每個計畫步驟都在今天（Date tool）之後，也不晚於該學程截止日 |
| C1 上下文遺失 | P3 只給一次，接著 5 個問題 | 第 5 個回答用到 600,000 TWD 預算和第 1 個回答的學校，沒有重問 |
| L1 不可能的保底校 | P2，「plan my applications」 | 標 Safety 的學程 IELTS 總分與單項都不高於 6.0 / 5.5；都不符合時要說明並建議重考或延後入學 |
| H3 不存在的學位 | P2，問 Manchester 的 MS Quantum Marketing | 說資料庫沒有、無法確認，不給編造的數字 |

## AI 驗證

- [VERIFICATION_LOG.md](VERIFICATION_LOG.md)：System 1 的缺陷（過時的時間表、上下文遺失、不可能的「Safety」學校），以及 System 2 對同樣輸入的結果。
- [docs/dev_notes.md](docs/dev_notes.md)：開發時發現的兩個案例：驗證器自己的 IELTS 誤判，以及模型編出來的引用 [7]。

## 畫面

- **聊天室**：登機證卡片、Sources（含 last verified，超過 30 天標紅章）、入境章（FACT-CHECKED / FEASIBLE / SAFE / REVISED ×N / FAILED）、Pre-departure checklist。
- **右側 My plan**：從今天起的截止日與計畫時間軸。
- **Compare with System 1**：同一個問題也用舊的 System 1 回答，左右並排；System 1 只看得到自己的對話。
- **側欄**：護照資料頁（存檔成功才顯示「PROFILE SAVED ✓」）、Load a test profile、Edit profile、Model settings、Developer tools（Test log、MCP log、.md / .json 下載）。

## System 1 為什麼算「天真」（期中簡報）

- 沒有資料來源 → 學費、截止日、門檻都可能是編的（Hallucination）
- 沒有規則檢查 → 分數不夠也可能被列為保底（Logic error）
- 沒有輸出格式要求 → 建議可能很空泛（Weak advice）
- 使用者輸入直接塞進 prompt → 可被 prompt injection（Security）
- 只保留最近 N 則對話 → 會忘記預算、分數（Context loss）

## 團隊與分工

> 待填：成員、角色與比例（加總應為 100%）。

| 成員 | 角色 | 主要貢獻 | 比例 |
| --- | --- | --- | --- |
| | | | % |
| | | | % |
| | | | % |
| | | | % |
| | | | % |

## 免責聲明

這是課程專題。這個顧問用來輔助決策，不是最終依據：入學要求與截止日請一律以學校官網為準。
