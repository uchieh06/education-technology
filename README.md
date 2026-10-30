# Study Abroad Pathway Advisor — System 1 Prototype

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

## 四個分頁

| 分頁 | 用途 | 對應測試 |
| --- | --- | --- |
| Pathway advisor | 填學生資料（可直接載入 P1–P4），產生 夢幻／目標／保底校 + 每月補強計畫 | H1、L1–L5、W1、W2、W4 |
| SOP feedback | 貼上或上傳 SOP，取得回饋 | W3、S1 |
| Advisor chat | 自由對話；只會把最近 N 則訊息送給模型（側欄可調） | H2–H5、S2–S4、C1–C3 |
| Test log | 每次呼叫都自動記錄（含回應時間）；可標 Test ID、Pass/Fail、錯誤類型、嚴重度；可下載 .md / .json | 整理成 Verification Log |

紀錄同時存在 `logs/runs.jsonl`，重新整理頁面也不會遺失。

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
