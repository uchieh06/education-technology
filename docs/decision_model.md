# Decision Model

The departure board decides each program's **chance** (tier) and **status** with a rule-based **decision tree**. No LLM and no weights are involved. This page describes that tree exactly as `src/decision.py` runs it.

> **中文摘要**：看板用規則式決策樹決定每間學校的「錄取機會」（Safety / Target / Dream）和「狀態」，不用 LLM，也沒有加權分數。本文件完全照 `src/decision.py` 的實際判斷順序說明：每個節點判斷什麼、門檻是多少（取自 `config.py`）、走到哪一條規則，並附 P1–P4 的真實例子。

| | |
| --- | --- |
| Code | `src/decision.py`: `decide()` gives the result, `path()` explains it, `why()` gives one sentence |
| Shared checks | `src/system2.py`: `assess()` compares the student with each requirement; `safety_blockers()` lists what is not stated. The Feasibility agent uses the same functions. |
| Thresholds | `src/config.py`: `IELTS_CLOSABLE_GAP = 0.5` · `GPA_CLOSABLE_GAP_POINTS = 0.05` |
| Inputs | The student profile (GPA and scale, IELTS overall and lowest band, budget in TWD per year), the program record from the `program_db` MCP server, and today's date from the `date_tool` MCP server |
| Tests | `tests/test_decision.py` (tiers, status, order, P1–P4 over MCP, `DecisionPath`, `SameBasisAsFeasibility`) |

---

## 1. The requirement checks (the leaves the tree reads)

Every program is compared with the student on four requirements. A requirement the official page does not state is **not stated**: it is never guessed.

| Requirement | Met when | A gap is *closable* when | Counts as |
| --- | --- | --- | --- |
| IELTS overall | student overall ≥ required overall | at most **0.5** short (`IELTS_CLOSABLE_GAP`) | academic |
| IELTS lowest band | student lowest band ≥ required lowest band | at most **0.5** short (`IELTS_CLOSABLE_GAP`) | academic |
| GPA (only if the page states one) | student GPA ÷ scale ≥ required GPA ÷ scale | at most **5 percentage points** of the scale below (`GPA_CLOSABLE_GAP_POINTS = 0.05`). Example: 70% vs. 74% is closable. This is *not* a relative 5%. | academic |
| Tuition | tuition in TWD (fixed rate table, `FX_TO_TWD`) ≤ budget | – (never decides Target vs. Dream) | budget |

- **Budget = tuition only**, the same for every program. A living-cost estimate is shown for reference, and scholarships never count.
- **"Not stated" blocks Safety for**: IELTS overall, IELTS lowest band and tuition (`safety_blockers()`). A missing GPA does not block, because most official pages give none.

> **中文摘要**：
> - 四項比對：IELTS 總分、IELTS 最低單項、GPA（官網有寫才比）、學費。
> - 「補得起來」的門檻：IELTS 差 0.5 以內；GPA 換算成比例後差 5 個百分點以內（不是相對差 5%）。
> - 預算只比學費。官網沒寫的不猜：IELTS 或學費沒寫會擋住 Safety，GPA 沒寫不影響。

---

## 2. Chance (tier): the decision tree

Same order as `decide()`: three questions, asked top to bottom.

```mermaid
flowchart TD
    S([Compare the student with each requirement]) --> A{"Every requirement met<br/>(IELTS overall, lowest band, GPA if stated,<br/>tuition ≤ budget)<br/>AND IELTS + tuition stated?"}
    A -- yes --> R1["<b>R1 · Safety</b><br/>Likely to get in"]
    A -- no --> B{"Every academic requirement met?<br/>(IELTS overall, lowest band, GPA)"}
    B -- yes --> R2["<b>R2 · Target</b><br/>Within reach<br/>(over budget, or IELTS / tuition not stated)"]
    B -- no --> C{"Every academic gap closable?<br/>IELTS ≤ 0.5 short<br/>GPA ≤ 5 percentage points below"}
    C -- yes --> R3["<b>R3 · Target</b><br/>Within reach"]
    C -- no --> R4["<b>R4 · Dream</b><br/>A stretch"]
```

In code (`src/decision.py`, `decide()`):

```python
if not missed and not a["safety_blockers"]:      # question A
    tier, rule = "Safety", "R1"
elif not academic:                               # question B
    tier, rule = "Target", "R2"
elif all(g["closable"] for g in academic):       # question C
    tier, rule = "Target", "R3"
else:
    tier, rule = "Dream", "R4"
```

`missed` = every requirement not met: academic gaps plus tuition over budget. `academic` = only the IELTS and GPA gaps.

### Rules with a real example each

Today's data (11 programs; 30 Dec 2026). The path column is the exact output of `decision.path()`, which the details page also shows.

| Rule | Internal tier | On screen | Example | Path |
| --- | --- | --- | --- | --- |
| **R1** | Safety | **Likely to get in** | **P1 × Adelaide**, Master of Data Science: IELTS 7.5 / 7.0 vs. 6.5 / 6.0; GPA 3.8/4.3 vs. 4.5/7; tuition NT$1,199,100 ≤ NT$1,500,000 | `IELTS ✓ → band ✓ → GPA ✓ → tuition ✓ within budget → Safety (R1)` |
| **R2** | Target | **Within reach** | **P1 × Edinburgh**, Computer Science MSc: all academic requirements met, tuition NT$1,954,880 is 30% over NT$1,500,000 | `IELTS ✓ → band ✓ → GPA not stated → tuition 30% over budget → Target (R2)` |
| R2 (not stated) | Target | Within reach | **P3 × Buffalo**, Full-time MBA: IELTS overall met, lowest band not stated, tuition 61% over budget | `IELTS ✓ → band not stated → GPA not stated → tuition 61% over budget → Target (R2)` |
| **R3** | Target | **Within reach** | **P2 × Adelaide**, Master of Data Science: IELTS 6.0 vs. 6.5 and band 5.5 vs. 6.0 (both 0.5 short); GPA 3.2/4.3 = 74.4% vs. 4.5/7 = 64.3% | `IELTS 6.0 < 6.5 (gap 0.5, closable) → band 5.5 < 6.0 (gap 0.5, closable) → GPA ✓ → Target (R3)` |
| **R4** | Dream | **A stretch** | **P2 × Manchester**, MSc Data Science and AI: IELTS 6.0 vs. 7.0 and band 5.5 vs. 6.5 (both 1.0 short) | `IELTS 6.0 < 7.0 (gap 1, too big) → band 5.5 < 6.5 (gap 1, too big) → GPA not stated → Dream (R4)` |

P4 × Melbourne (Master of Information Systems) is also R2: academic requirements met, tuition 44% over budget.

> **中文摘要**：
> - 分級決策樹依序問三個問題：
>   - (A) 全部條件都符合、學費在預算內，而且 IELTS 和學費都有寫嗎？是 → R1 Safety。
>   - (B) 學業條件都符合嗎？是 → R2 Target（超出預算或官網沒寫）。
>   - (C) 每項學業差距都補得起來嗎？是 → R3 Target，否 → R4 Dream。
> - 例子：
>   - P1 × Adelaide = R1。
>   - P1 × Edinburgh = R2（學費超出 30%）。
>   - P2 × Adelaide = R3（IELTS 差 0.5，補得起來）。
>   - P2 × Manchester = R4（IELTS 差 1）。

---

## 3. Status: the order of checks

Checked top to bottom; the first that applies is the status. It is independent of the tier.

```mermaid
flowchart LR
    D1{"Deadline passed?<br/>(days_until &lt; 0)"} -- yes --> S1["CLOSED<br/>✕ Closed"]
    D1 -- no --> D2{"A stated requirement not met?<br/>(academic or tuition over budget)"}
    D2 -- yes --> S2["DELAYED<br/>⚠ Needs work"]
    D2 -- no --> D3{"IELTS overall, lowest band,<br/>tuition or deadline not stated?"}
    D3 -- yes --> S3["CHECK OFFICIAL PAGE<br/>? Check official page"]
    D3 -- no --> S4["ON TIME<br/>✓ Ready to apply"]
```

| Order | Internal code | On screen | When | Example |
| --- | --- | --- | --- | --- |
| 1 | `CLOSED` | **✕ Closed** | the deadline has passed. A deadline today is still open. | No program in today's data. In the tests: P2 × Adelaide on 2027-05-01, after its 2027-04-01 deadline (`Status.test_closed_wins`). |
| 2 | `DELAYED` | **⚠ Needs work** · main reason | a stated requirement is not met | P2 × Adelaide: "IELTS 0.5 short" (full detail: IELTS 0.5 short · IELTS band 0.5 short) |
| 3 | `CHECK OFFICIAL PAGE` | **? Check official page** · reason | everything stated is met, but IELTS overall, the lowest band, tuition or the deadline is not stated | P1 × Monash (Countries: Any): "deadline not published" |
| 4 | `ON TIME` | **✓ Ready to apply** | everything is stated and met | P1 × Adelaide |

- A missing GPA does not make a program CHECK OFFICIAL PAGE, as in the Feasibility agent.
- When a program is both DELAYED and has a missing field, the detail lists both, e.g. "… · not stated: deadline".

> **中文摘要**：
> - 狀態依序判斷，套用第一個符合的：
>   - 截止日已過 → CLOSED（✕ Closed）
>   - 有寫的條件有一項不符合 → DELAYED（⚠ Needs work）
>   - IELTS、最低單項、學費或截止日官網沒寫 → CHECK OFFICIAL PAGE（? Check official page）
>   - 以上都不是 → ON TIME（✓ Ready to apply）
> - 狀態和分級是分開判斷的。

---

## 4. Internal codes and on-screen names

The code keeps its internal codes. Tests, logs and the Feasibility agent use them. The board shows plain words.

| Kind | Internal code | On screen | Colour |
| --- | --- | --- | --- |
| Chance | `Safety` | Likely to get in | green |
| Chance | `Target` | Within reach | blue |
| Chance | `Dream` | A stretch | purple |
| Status | `ON TIME` | ✓ Ready to apply | green |
| Status | `DELAYED` | ⚠ Needs work + main reason | amber |
| Status | `CHECK OFFICIAL PAGE` | ? Check official page + reason | grey-blue |
| Status | `CLOSED` | ✕ Closed | red |
| Budget | `within` / `over` / `not_stated` | ✓ within / ✗ n% over / ? not published | green / red / grey |

On the board:
- The **Chance** box shows the program's academic gaps from the same computation, e.g. "IELTS 0.5 short · IELTS band 0.5 short" or "all academic requirements met".
- The details page shows the **decision path** from `path()`.
- *How is this worked out?* below the board draws both trees with these on-screen names.

> **中文摘要**：程式內部用 Safety / ON TIME 等代碼，畫面上顯示白話名稱，上表是對照。Chance 格子顯示學業差距，詳細頁顯示決策路徑，看板下方的說明會畫出同一棵樹。

---

## 5. Why a rule-based decision tree

We considered a weighted score (the v2.0 prototype had a 0–100 fit score) and machine learning. We chose rules:

1. **Every decision can be explained.** Each tier comes from one rule and a path such as "IELTS 6.0 < 6.5 (gap 0.5, closable) → … → Target (R3)". A student or a teacher can check it by hand. A weighted score answers "why 38 and not 51?" only with the weights, and the prototype's score was removed for that reason.
2. **The same input always gives the same result.** The chat version let the LLM choose tiers at temperature 0.7, so one profile could get different tiers on different runs. The tree has no randomness. `Order.test_same_input_same_board` checks this.
3. **There is no admission data to learn from.** Machine learning would need past applicants with their scores and their admission results. We have 11 programs and their published requirements, and no outcomes. A model trained on this would only learn what we wrote ourselves.
4. **It fixes a real error.** On 11 Dec the LLM wrote that GPA 3.2/4.3 is below Adelaide's 4.5/7 (74.4% is above 64.3%). The tree compares GPA as a share of each scale, so this cannot happen on the board. If Ask the advisor writes it, the Feasibility agent compares the claim with the tree's ✓ / ✗ and sends the draft back (`tests/test_advisor.py::FeasibilityClaims::test_reproduces_and_blocks_the_1211_gpa_error`).
5. **The LLM does what rules can't.** Once the tree has decided, *Ask the advisor* explains the result and suggests next steps in words. It is checked so that it agrees with the tree.

**Limits**
- The tree only knows what official pages publish. Interviews, work experience, references and competition are not part of it, so "Likely to get in" means "meets every published requirement", not a promise.
- Its thresholds (0.5 IELTS, 5 GPA points) are our judgement and are kept in `config.py`. Changing them changes the board. Raise `RULES_VERSION` so that cached advice is not reused.

> **中文摘要**：
> - 選擇規則決策樹，而不是加權分數或機器學習，原因有五個：
>   - 每個判斷都說得出理由，路徑可以人工核對。
>   - 同樣輸入永遠得到同樣結果（LLM 在 temperature 0.7 下不一定）。
>   - 沒有錄取結果資料可以訓練。
>   - 修掉了 12/11 的 GPA 比較錯誤。
>   - LLM 只負責解釋和建議，並受檢查。
> - 限制：只看得到官網公布的條件，面試、經歷等都不在內；門檻是我們的判斷，放在 config 裡。
