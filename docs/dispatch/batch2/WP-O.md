# WP-O OpenAlex 補抓、覆蓋率與百分位保護（C3）：回報

2026-12-11｜實作 agent（WP-O）｜沒有 commit；背景爬蟲沒有動到（`crawl.log` 持續前進）；真實 `openalex.sqlite` 只有唯讀

## 做了什麼

- `app/backend/openalex/store.py`
  - **百分位保護**：percentile 要同時滿足兩個條件：「v1 年 × first_label」組的抓取覆蓋率 ≥ `COVERAGE_MIN = 0.9`，以及原本的母體 ≥ 30。覆蓋率 = 組內 status 為 ok 或 not_found 的篇數 ÷ 資料集中該組的總篇數。not_found 算進覆蓋率，但不算進母體；error 兩邊都不算。
  - `importance` 中 `source = "openalex"` 的紀錄多一個 `group_coverage`（0–1，取 4 位小數）。該列沒有組別時（v1 缺值或 npy 讀不到）為 null。
  - **快照**：掃一次表就得到每列的抓取狀態、各組排序後的被引數，以及各組覆蓋率。`importance` 和 `label_coverage` 共用這份快照。重建條件和原本一樣：檔案有變動，而且距上次超過 30 秒。改變的是，已經有快照時改在背景執行緒重建，請求先拿到舊快照，不必等全表掃描。`reset_cache()` 會丟掉還在進行的背景重建結果。
  - 讀取連線加上 `PRAGMA busy_timeout=10000`。
  - 新增 `label_coverage(labels)`：以 any-label 的 posting list 為母體，回傳 `{total, fetched, ok, coverage}`，未知類別略過。
  - 新增 `statuses(rows)`：回傳 `{row: status}`。表不存在時回 `{}`；讀取失敗時回 None，讓呼叫端分得出「沒資料」和「讀不到」。
- `app/backend/openalex/live.py`（新）：依需求補抓。
  - 只查沒有紀錄或 status = error 的 row，種子排第一個查，其餘依輸入順序。查詢沿用爬蟲的 `fetch_one`，所以免費 DOI 端點、`parse_work`、花費檢查和退避都和爬蟲一致。
  - 速率：所有執行緒共用一個限速器，`LIVE_RPS = 4`；同時 4 條連線。網路階段整體逾時 `LIVE_TIMEOUT_S = 12` 秒，留 3 秒給讀寫 SQLite；逾時沒查完的 row 直接略過。
  - 花費 > 0，或缺 `x-ratelimit-cost-usd` 的回應在整個行程累計超過 3 次：立刻停止這一批，在這個行程內停用即時查詢，並記一筆 ERROR log。已經查到的結果照常寫入；付費的那一筆不寫入。
  - 以下情況不查，回 `offline: true` 和現有資料：`DEMO_OFFLINE=1`、已停用、還沒收到任何回應就連續 2 次連線錯誤（判定沒有網路，之後冷卻 60 秒）。
  - 寫入：用一個 `BEGIN IMMEDIATE` 交易，busy timeout 10 秒。只寫 ok／not_found。upsert 只會新增，或覆蓋 status = error 的列，不會蓋掉爬蟲已經寫入的 ok／not_found。寫入失敗（例如被鎖超過 10 秒）只記 WARNING，回應照常。
  - 同一個行程內，同時進行的兩個請求不會重複查同一列（in-flight 集合）。查詢過程出現非預期例外時只記例外型別，回現有資料，不會變成 500。key 不會進 log。
- `app/backend/api/openalex.py`（新）：
  - `GET /api/openalex/coverage?labels=…`：重複的類別只算一次；`labels` 為空時回 `{"labels": {}}`；超過 200 個類別回 422。
  - `POST /api/openalex/enrich`：rows 為空或超過 60 筆回 422；rows 或 seed_row 超出範圍回 404。回應的鍵是字串化的 row。
- 測試：
  - 新 `tests/test_openalex_live.py`，30 個測試。
  - `tests/test_openalex.py`：fixture 改成同步重建快照；新增 `complete_groups()` 輔助函式，把組內其餘的列標成 not_found，讓既有的百分位測試達到覆蓋率門檻。
  - `tests/test_openalex_review.py`：配合新增的 `group_coverage` 欄位調整。

## 契約以外多出的東西（請主 agent 確認）

1. **`group_coverage` 只出現在 `source = "openalex"` 的紀錄。** `source = "none"` 的紀錄維持原本 4 個鍵，理由是和 `data/store.NO_IMPORTANCE` 一致，而且 `test_wp2_review.py` 檢查的正是這 4 個鍵。前端讀取時請用 `imp.group_coverage ?? null`。
2. **`offline: true` 涵蓋三種情況：** `DEMO_OFFLINE=1`、本行程因為花費停用、偵測到沒有網路後的冷卻期。三種情況都代表「這次沒有即時查詢」。
3. **`fetched` 是這次實際寫入的筆數（ok + not_found）**，用 SQLite 的 `total_changes` 計算。查詢結果是 error 的列不寫入，維持原狀，下次再查。
4. 網路階段逾時 12 秒，速率 4 次／秒（契約上限分別是 15 秒、5 次／秒）。爬蟲用 25 次／秒，加上補抓也低於 key 的 30 次／秒上限。
5. 缺費用標頭的容忍次數是整個行程累計 3 次；爬蟲是每次執行 20 次。
6. seed_row 超出範圍也回 404。契約只寫了 rows。
7. `live.status()` 會回傳即時查詢的狀態（enabled、停用原因、累計請求數與費用），沒有掛成端點。

## 測試

- `python -m pytest app/backend/tests/test_openalex_live.py app/backend/tests/test_openalex.py app/backend/tests/test_openalex_review.py app/backend/tests/test_vertical.py app/backend/tests/test_wp2_review.py app/backend/tests/test_data_store.py app/backend/tests/test_review_wp346.py -q --basetemp=<scratchpad>`：**129 passed、1 skipped**。skip 的是既有測試，原因是小型資料沒有未標類別的列。
- `python -m pytest app/backend/tests -q`：**234 passed、1 skipped、1 failed**。失敗的是 `test_terms.py::test_z_scores_match_formula_and_min_count`，屬於 WP-T 正在改的範圍，我沒有動。
  - 本機的 `%TEMP%\pytest-of-user` 沒有權限，所以要加 `--basetemp` 才能跑。
- 新測試涵蓋：
  - 契約常數。
  - 覆蓋率門檻：剛好 0.9 時會算百分位；not_found 算覆蓋率、error 不算；母體 < 30 的規則仍然有效。
  - source = none 的紀錄維持 4 個鍵。
  - 快照：同步與背景重建、reset 會丟掉舊的背景重建結果。
  - `label_coverage` 的計數與 any-label 母體、`statuses`（含壞檔）。
  - 補抓：只查缺資料的列、種子先查、引用證據、不寫入 error、不覆蓋既有的 ok、資料庫不存在時自動建立（WAL）。
  - 花費 > 0 時停止並停用、缺費用標頭的累計額度、`DEMO_OFFLINE`。
  - 沒有網路：3 秒內回應並進入冷卻。整體逾時：保留已完成的列。in-flight 去重、非預期例外。
  - 跨執行緒限速。
  - SQLite 併發：另一條連線持有寫入鎖 0.5 秒時，寫入會等它釋放；鎖超過 busy timeout 時優雅失敗；寫入方持有鎖時，讀取不會被擋。
  - 兩個端點的格式與 422／404。
  - 所有測試都用 `httpx.MockTransport`，並由 autouse fixture 擋掉對外連線。

### 真實 OpenAlex 煙霧測試（26 次請求，上限 50）

- 寫入 scratchpad 裡的暫存資料庫，沒有寫入真實的 `app/data_cache/openalex.sqlite`。腳本：`C:/Users/user/AppData/Local/Temp/claude/s/636442169959/scratchpad/smoke_live.py`。
- 查詢對象：種子 word2vec（row 400371）、stat.ML 隨機 18 篇、cs.CV 隨機 6 篇、舊式 id `acc-phys/9411001`（row 1724474）。帶 key 查詢。
- 結果：
  - 26 次請求，花 7.0 秒，約 3.7 次／秒。ok 26、not_found 0、error 0，費用 0，沒有停用。
  - 種子 W1614298861 被引 45,484 次，有 26 篇參考文獻。舊式 id 也查得到。
  - 這 25 篇的 percentile 全部是 null：暫存資料庫只有零星幾篇，覆蓋率門檻正確擋下了計算。
  - 同一批再查一次：0 次請求，fetched 0。

### 在背景爬蟲寫入時唯讀檢查真實資料庫

- `label_coverage` 第一次 0.25 秒，之後 0.4 毫秒。當時的數字：

| 類別 | 已抓／總數 | 覆蓋率 |
|---|---|---|
| cs.CL | 38,147／38,147 | 1.0 |
| cs.CV | 24,104／82,771 | 0.29 |
| cs.LG | 13,242／120,711 | 0.11 |
| stat.ML | 3,813／56,138 | 0.07 |

- 當時表內約 6 萬筆，強制重建快照一次要 0.11 秒。依每筆約 1.5 µs 推算，全量 2.1M 筆約 3 秒。這段時間在背景執行緒跑，不會卡住請求。
- word2vec 的 percentile 是 0.998，group_coverage 1.0。
- **保護對 cs.CL 的影響：** 有 percentile 的 cs.CL 論文從 95.8% 降到 79.6%（30,355／38,147）。原因是 first_label 不是 cs.CL 的交叉列論文，所在組別目前覆蓋率只有約 0.01–0.2。之前這些論文的百分位是在偏差的母體上算的。爬蟲往下抓之後，這個比例會回升。

## 已知問題

- 爬蟲寫入時自己用預設的 5 秒 busy timeout。補抓的寫入交易只有幾毫秒，理論上不會讓爬蟲等太久。不過為了不碰真實資料庫，我沒有和正在跑的爬蟲實際對寫。寫入鎖競爭的行為只用另一條 SQLite 連線模擬測過。
- in-flight 去重只在同一個行程內有效。多個後端行程同時補同一列會重複查詢，但結果一樣，不影響正確性。
- `/openalex/enrich` 透過 `Depends(get_store)` 取得 n 與 arXiv id。後端剛啟動、還沒載入資料時，第一次呼叫會觸發載入全量資料。正常流程下，前端是在顯示結果之後才呼叫，那時資料早已載入。`/openalex/coverage` 不需要載入資料。
- 冷卻期內（60 秒）即使網路恢復也不會查詢。

## 需要主 agent 處理的事

1. **WP-D：** 把以下寫進 `docs/contracts/part-d.md` 的 batch2 增補與 wiki 05：`group_coverage` 只出現在 openalex 紀錄、`offline` 的三種情況、`fetched` 的定義、網路階段逾時 12 秒與 4 次／秒。
2. **WP-I：** 百分位保護會改變 cs.CL 代表論文的排序（約 20% 的列暫時沒有 percentile，會排到後面），demo 截圖與 e2e-real 的預期可能要更新。`DEMO_OFFLINE=1` 時 enrich 不連網，回 `offline: true`。
3. **WP-FT／WP-FV（可選）：** `percentile` 為 null 而且 `group_coverage < 0.9` 時，標章的 tooltip 可以說明「同年同類別只抓了 x%，暫不計算百分位」。mock 的 importance 也可以加上 `group_coverage`。
4. `test_terms.py` 目前有 1 個失敗，屬於 WP-T 的範圍。
