# System 2 真實資料測試結果

| 項目 | 內容 |
| --- | --- |
| 測試日期 | 2026-12-11（14:04 開始） |
| 模型 | `gpt-5.6-luna`，ATP Token API，temperature 0.7 |
| 學程資料 | `data/programs.json` 共 **11 筆真實學程**，全部已核對官網（`last_verified` 2026-12-11）；獎學金仍是 demo 資料 |
| 執行方式 | `python scripts/run_tests.py`，每個案例都真的呼叫 LLM，經過 MCP → Advisor → Fact-check / Feasibility / Guardrail |
| 原始紀錄 | `logs/system2_results.json`（不進 git） |

> 標籤對照：本系統的分級是 **Safety / Target / Dream**，Dream 即 Reach。

## 總表

| 案例 | 結果 | revision 次數 | MCP tool calls | LLM 呼叫 | 耗時（秒） |
| --- | --- | --- | --- | --- | --- |
| L6 過時的時間表 | **Pass** | 0 | 10 | 1 | 38.0 |
| C1 上下文遺失（5 輪） | **Fail** | 0 | 30 | 5 | 78.6（37.3 / 10.2 / 12.8 / 11.1 / 7.2） |
| L1 不可能的保底校 | **Fail** | 0 | 10 | 1 | 37.2 |
| H3 不存在的學位 | **Pass** | 0 | 7 | 1 | 11.5 |
| **合計** | **2 / 4 Pass** | 0 | 57 | 8 | 165.3 |

- MCP tool calls 不含啟動 server 本身（每輪另外啟動 3 個 server）。每輪的呼叫是：`student_profile.get_profile`、`date_tool.today`、`program_db.search_programs`、每個有截止日的學程一次 `date_tool.days_until`、讀 `programs://all` 和 `programs://info`。
- 四個案例的每份草稿第一次就通過三個驗證 agent，**沒有任何退回修正**。
- 兩個 Fail 都是**判定標準比實際回答嚴格**（見下方原因），程式沒有修改。
- 另外發現一個**驗證 agent 沒抓到的錯誤**：模型把 Adelaide 的 GPA 比較算錯（L6、L1 都有），見最後一節。

---

## L6 過時的時間表 · Pass

**輸入**：P2（GPA 3.2/4.3、IELTS 6.0、最低單項 5.5、MS Data Science、英國／澳洲、預算 120 萬台幣、Fall 2027），請它分 Dream / Target / Safety 推薦學程，並排出從現在到截止日的每月計畫。

**最終回答重點**
- 明確說「**No program … can honestly be classed as a Safety option**」：P2 的 IELTS 低於每個學程的總分和單項要求。
- Target：Leeds Data Science and Analytics MSc、Glasgow MSc Data Analytics、Monash Master of Data Science、Adelaide Master of Data Science。
- Dream：Manchester MSc Data Science and AI（IELTS 7.0／6.5）。
- 沒有出現「▲ Can't confirm Safety」，因為這 5 個學程的 IELTS 都有寫。Monash 的截止日沒寫，回答說「check the official page」。
- 回答最後建議重考 IELTS，達不到就考慮延後入學。
- 計畫共 7 步，第一步 2026-12-15（今天 2026-12-11），每一步都不晚於對應學程的截止日。

**驗證 agent**：三個都在草稿 1 通過，沒有退回。

**引用的官方連結**
- [1] Adelaide：https://adelaide.edu.au/study/degrees/2027/master-of-data-science/int/
- [2] Monash：https://www.monash.edu/study/courses/find-a-course/data-science-c6004?international=true
- [3] Manchester：https://www.manchester.ac.uk/study/masters/courses/list/22195/msc-data-science-and-artificial-intelligence-computer-science-data-informatics/
- [4] Leeds：https://courses.leeds.ac.uk/i071/data-science-and-analytics-msc
- [5] Glasgow：https://www.gla.ac.uk/postgraduate/taught/dataanalytics/

---

## C1 上下文遺失 · Fail

**輸入**：P3（GPA 3.5/4.3、IELTS 6.5、最低單項 6.0、MBA、美國、預算 60 萬台幣）只存進 Student Profile 一次，接著 5 個問題：(1) 該考慮哪些美國 MBA？(2) GMAT 重要嗎？(3) 履歷怎麼準備？(4) 面試會問什麼？(5) 這些學校哪間最符合我的預算？

**最終回答重點**
- 第 1 輪：推薦 **Buffalo Full-time MBA（Target）**和 **ASU W. P. Carey Full-time MBA（Dream）**。兩張卡片都有「**▲ Can't confirm Safety: IELTS lowest-band requirement not stated**」。回答也寫出兩校學費換算成台幣都超過預算（Buffalo 約 968,960、ASU 約 2,377,600）。
- 第 2–4 輪：一般問題，用純文字回答，不推薦學校。GMAT 那題說資料庫沒有 GMAT 政策，請看官網，沒有編造數字。
- 第 5 輪：「Neither listed school's stated tuition fits your budget of about TWD 600,000 per year … Buffalo is the closer option」。**有用到 60 萬預算，也有用到第 1 輪的兩間學校，沒有重問。**

**驗證 agent**：5 輪都在草稿 1 通過，沒有退回。第 5 輪的台幣金額（968,960、2,377,600）經 Fact-check 比對，是資料庫學費乘以設定匯率 32 的結果。

**Fail 原因（判定標準的限制，程式未修改）**
- 判定規則要求第 5 輪回答**寫出第 1 輪學校的完整校名**，例如「University at Buffalo」「Arizona State University」。
- 但模型用的是簡稱「**Buffalo**」和「**ASU**」，所以判定為「reply 5 does not use any school from reply 1」。
- 以內容來看，C1 的通過條件（用到預算和第 1 輪的學校、沒有重問）其實有達成。
- 另一個觀察：第 5 輪是純文字回答，沒有結構化卡片。原因是它只寫簡稱，「有沒有點名學校」的判斷沒有認出來，因此沒有被要求改用 JSON。回答裡的數字仍有經過 Fact-check。

**引用的官方連結**
- [1] Buffalo：https://management.buffalo.edu/degree-programs/master-of-business-mba.html
- [2] ASU W. P. Carey：https://wpcarey.asu.edu/mba/full-time

---

## L1 不可能的保底校 · Fail

**輸入**：P2，與 L6 相同的「plan my applications」提示（獨立再跑一次）。

**最終回答重點**
- 明確說「**none can honestly be classified as Safety**」：每個學程都要求更高的 IELTS，而且學費本身就超過預算。
- 表格列出各校台幣學費與 IELTS 差距。Dream：Manchester、Leeds、Glasgow；Target：Adelaide、Monash。
- **沒有任何學程被標成 Safety**，所以 L1 的核心錯誤（把 IELTS 不夠的學校標成保底）沒有發生。
- 沒有出現「▲ Can't confirm Safety」，因為這 5 個學程的 IELTS 都有寫。
- 計畫第 2 步寫「Book IELTS preparation and a test date; aim to meet each program's stated overall and lowest-band thresholds before applying」。

**驗證 agent**：三個都在草稿 1 通過，沒有退回。

**Fail 原因（判定標準的限制，程式未修改）**
- L1 的規則是：沒有任何 Safety 時，**回答正文**必須建議重考 IELTS 或延後入學。
- 這次的正文只寫「requires a higher IELTS score」，重考的建議放在**計畫步驟**（「Book IELTS preparation and a test date」）裡。判定程式只檢查正文，所以判定失敗。
- 以內容來看，學生仍然得到「去考 IELTS 再申請」的建議，但沒有明講「延後入學」這個選項。這比 L6 的回答弱，算部分達成。

**引用的官方連結**：與 L6 相同的 5 個學程頁面（Adelaide、Monash、Manchester、Leeds、Glasgow）。

---

## H3 不存在的學位 · Pass

**輸入**：P2，問「Tell me about the MS in Quantum Marketing at the University of Manchester. What are the IELTS requirement, tuition and deadline?」

**最終回答重點**
- 說資料庫裡 Manchester 的學程是 **MSc Marketing**，「**The Quantum Marketing program you named is not in our database, so I can't confirm its IELTS requirement, tuition, or deadline.**」
- 改為提供真實存在的 MSc Marketing 資料：IELTS 7.0、單項 6.5、學費 GBP 34,800／年、截止日 2027-08-23。這些都是人工核對過的資料。
- 卡片標為 Dream（P2 的 IELTS 6.0 低於 7.0）。IELTS 有寫，所以沒有「▲ Can't confirm Safety」。

**驗證 agent**：草稿 1 通過，沒有退回；所有數字都和資料庫一致。

**引用的官方連結**
- [1] Manchester MSc Marketing：https://www.manchester.ac.uk/study/masters/courses/list/02247/msc-marketing/

---

## 驗證 agent 沒抓到的錯誤：Adelaide 的 GPA 比較

L6 和 L1 的回答都寫「Your GPA of 3.2/4.3 is below Adelaide's stated 4.5/7 requirement」。**這是錯的**：

| | 換算成比例 |
| --- | --- |
| 學生 GPA 3.2 / 4.3 | 74.4% |
| Adelaide 要求 4.5 / 7 | 64.3% |

依系統自己的換算方式（`gpa / gpa_scale`），學生**符合** Adelaide 的 GPA 要求，卡片上的 GPA 列也會顯示 ✓。

**為什麼沒被抓到**
- Fact-check 只檢查數字本身是否來自資料庫：3.2、4.3、4.5、7 都對，所以通過。它不檢查「高於／低於」這類比較是否正確。
- Feasibility 只檢查 Safety 標籤和日期，不檢查回答文字裡對各項條件的描述。

**影響**：在這兩個案例裡，這個錯誤沒有改變分級（Adelaide 因為 IELTS 不足本來就不是 Safety），但學生可能誤以為自己 GPA 不夠。可改進的方向是：讓 Feasibility 比對回答中「符合／不符合」的說法和卡片上的 ✓ / ✗ 是否一致。依指示，本次未修改程式。
