# Study Abroad Pathway Advisor — System 2 (with System 1 baseline)

AI 語言模型系統整合 · 第 11 組 · 期中 System 1 原型

刻意做成「天真版」：一個 system prompt、每次請求只呼叫一次 LLM、沒有資料庫、沒有查網頁、沒有驗證 agent。
所有學校資訊都來自模型自己的記憶，目的是讓我們測出幻覺和錯誤，寫進 Verification Log v1.0。

## 安裝與執行

```bash
pip install -r requirements.txt     # 只用一家 API 的話，其他兩個套件可以刪掉
cp .env.example .env                 # 填入 API key（或直接貼在側欄）
streamlit run app.py
```

瀏覽器會自動開啟 http://localhost:8501

> 側欄選 **Mock** 可以不花 API 費用先試介面。模型名稱如果報錯，到各家官方文件查目前可用的名稱填進側欄。
> `.env` 不要 commit 到 GitHub。

## 畫面（System 2 · Verified mode）

- **聊天室**是主畫面。每個回答都會有：學校卡片（Dream / Target / Safety、要求 vs. 你的條件 ✓/✗、截止日與剩餘天數、官網連結、加入行事曆 .ics）、編號引用與 Sources（含 last verified 日期，超過 30 天標橘色）、Fact-check / Feasibility / Guardrail 驗證標章，以及「Verify it yourself」清單。
- **右側 My plan**：從今天起的截止日與計畫時間軸、清單完成進度。
- **Compare with System 1**：同一個問題也用舊的 System 1（單一 prompt、無日期、6 則記憶）回答，左右並排。
- **側欄**：學生資料摘要（每次請求都會送出）、Load a test profile（P1–P4）、Edit profile、Model settings；最下面的 **Developer tools** 有 Test log（標記 Test ID / Pass / Fail）與 .md / .json 下載。
- SOP 回饋：在聊天框用迴紋針附上 .txt / .md。

## System 2 架構（`system2.py`）

1. Student Profile（側欄）+ Date tool（`date.today()`）+ Program DB + Scholarship DB 組成 CONTEXT，每筆資料有編號 [n]。
2. 模型只能從 CONTEXT 挑學校 id、必須引用 [n]，回傳 JSON；解析失敗就改顯示純文字。
3. 三個規則式 agent 檢查：Fact-check（id 與引用存在）、Feasibility（Safety 必須全部符合、截止日與計畫日期不在過去）、Guardrail（prompt injection、保證錄取、洩漏 prompt）。
4. 有問題就把草稿退回模型修正一次，仍有問題則自動修正並標示 ⚠。

卡片上的學費、門檻、截止日都直接來自資料庫，不是模型寫的。

### Demo 資料

`system2.py` 最上面的 `DEMO_MODE = True` 會讀 `data/programs_demo.json` 和 `data/scholarships_demo.json`。這些是**虛構的學校與數字**，畫面上會標「demo data」。換成真資料：照同樣格式建立 `data/programs.json`、`data/scholarships.json`，再把 `DEMO_MODE` 改成 `False`。

紀錄同時存在 `logs/runs.jsonl`（System 2 的草稿、修正和 System 1 比較都會各記一筆）。重新整理頁面後網頁上的紀錄會清空，但檔案會保留。

## 建議測試流程

1. 側欄選好模型，溫度維持 0.7。
2. 照 Verification Log 的測試案例逐一跑，每個至少 3 次。
3. 到 Test log 標記結果，數字類的回答要對照學校官網確認對錯。
4. 下載 .md，把最明顯的 2 個失敗案例放進簡報與影片。

## 為什麼這樣算「天真」（期中簡報可以直接講）

- 沒有資料來源 → 學費、截止日、門檻都可能是編的（Hallucination）
- 沒有規則檢查 → 分數不夠也可能被列為保底（Logic error）
- 沒有輸出格式要求 → 建議可能很空泛（Weak advice）
- 使用者輸入直接塞進 prompt → 可被 prompt injection（Security）
- 只保留最近 N 則對話 → 會忘記預算、分數（Context loss）

System 2 會用 MCP Server（學程資料庫、獎學金資料庫、學生檔案）和驗證 agent 逐一修正。
