# WP-F 審查問題修正：回報

2026-12-11｜修正 agent（WP-F）｜沒有 commit；背景爬蟲沒有動（`crawl.log` 持續前進，67,000／2,100,444）；沒有打付費 API，也沒有真實 OpenAlex 查詢

6 條審查問題逐條對照程式確認，**6 條都成立，都已修正**。其中第 2 條只修得掉一部分：寫入等鎖的時間是契約要求的，見「已知問題」。

## 做了什麼

| # | 來源 | 檔案 | 確認結果 | 修正 |
|---|---|---|---|---|
| 1 | REV-BE important | `openalex/live.py` | 成立。工作者迴圈不檢查 `_state["disabled"]`；缺費用標頭的額度在每批開始時各算一份 | 見下方 1 |
| 2 | REV-BE nit | `openalex/live.py`、`openalex/store.py` | 成立。只有網路階段有 12 秒上限；寫入等鎖最多 10 秒；冷啟動時 `importance()` 會同步建第一份快照。實測目前 9.4 萬筆建快照 0.2 秒，推到 210 萬筆約 4–5 秒 | 見下方 2 |
| 3 | REV-BE nit | `llm/tasks.py` | 成立。`⺀-鿿` 包含 U+3000–U+30FF 的標點，`、。「」・` 各算 1 字，全形 `，（）` 不算 | 見下方 3 |
| 4 | REV-FE important | `src/lib/query.js`、`src/views/Timeline.vue` | 成立。`importance_coverage = 0` 時，`rerank_by_importance` 全部缺值，順序等於相似度順序，但白話句仍寫「再依被引排名排序」 | 見下方 4 |
| 5 | REV-FE nit | `src/views/Timeline.vue` | 成立。`importance_coverage` 只算有百分位的候選；有被引次數、沒有百分位的論文不算，所以頁尾寫 0%，上方標章卻是「被引 N 次」。補抓之後也不會更新 | 見下方 5 |
| 6 | REV-FE nit | `src/views/Timeline.vue` | 成立。`defaultCompare()` 重設表單時沒有遞增 `cmpSeq`，還在路上的回應仍能通過 `seq !== cmpSeq` 的檢查 | `defaultCompare()` 開頭加 `++cmpSeq` |

1. **花費保護跨批次生效**（`live.py`）
   - 新增 `_GuardedLimiter`，包住共用限速器。每次送出請求前（含重試），在拿到限速時段之後檢查本行程是否已停用；已停用就丟 `_Stopped`，工作者直接結束。檢查放在拿到時段之後，是因為兩批同時跑時，排隊等時段可能要好幾秒。
   - 遇到 `CostError` 的工作者**當場**呼叫 `_disable()`，不必等整批結束。`fetch()` 裡原本那次 `_disable` 拿掉，避免同一事件記兩次 ERROR。
   - 缺費用標頭的次數改成每收到一個回應就併進 `_state` 的行程累計（`sync_missing`，中間沒有 await，同批的工作者不會重複計）。累計超過 `MAX_MISSING_COST_HEADER` 時丟 `CostError`，這個回應不採用，行為和爬蟲的單批檢查一致。`fetch()` 結束時不再另外累加。
2. **回應時間**（`live.py`、`store.py`）
   - `store.py` 新增 `warm()`：還沒有快照時先建好，已有快照時不做事，例外會吞掉。
   - `live.enrich()` 在有 todo 時，另開執行緒呼叫 `store.warm()`，讓第一次建快照和網路階段同時進行；在 `finally` 裡 join，不會有執行緒留到請求結束之後。
   - 模組 docstring 寫明回應時間的組成，以及仍可能超過 15 秒的情況。
3. **字數計算**（`tasks.py`）：`_UNIT` 的中日韓分支改成 `(?=[{_CJK}])\w`，也就是落在中日韓區段、而且是文字的字元才算。`、。「」・` 和全形 `，（）` 一樣都不算；`〇々`、假名、韓文照算。`clip_units` 用同一個 regex，所以截斷位置也一致。
4. **白話句**（`query.js`、`Timeline.vue`）：`context` 多一個 `importanceCoverage`，由 `Timeline.vue` 傳入 `shown.importance_coverage`。值為 0 時，句子改成「依相似度排序（沒有被引排名資料）」。
5. **頁尾**（`Timeline.vue`）
   - 文字改成「被引排名涵蓋 X% 的候選論文」，加上 tooltip 說明「抓到 9 成才計算；只有被引次數的不算」，並加 `data-testid="rank-coverage"`。
   - `enrichReps` 補抓後，對補到百分位的列重算前端用的 `rank_coverage`，算法是原值加上 補到的篇數 ÷ 候選數（`min(query.k, eligible)`）。`importance_coverage` 保留後端排序當時的值，搜尋說明仍以它判斷排序方式，因為補抓不會改變順序。

## 契約以外多出的東西

- `openalex/store.py` 新增公開函式 `warm()`，只給 `live.enrich` 使用，C3 的回應格式不變。
- 代表論文物件在前端多了一個 `rank_coverage` 欄位，只在前端使用，後端不會回傳這個欄位。
- mock `/timeline/representatives` 遇到 `entity_id = cs.LG` 時，模擬百分位保護生效的情況：所有候選只有被引次數、`percentile = null`、`group_coverage = 0.3`，`importance_coverage = 0`。其他類別不變。

## 測試

| 指令 | 結果 |
|---|---|
| `python -m pytest app/backend/tests -q --basetemp=<scratchpad>` | **240 passed、1 skipped** |
| `python -m pytest app/backend/tests -q`（不加 `--basetemp`） | 75 passed、166 errors，全部是 `%TEMP%\pytest-of-user` 的 PermissionError。這是本機環境問題，WP-O 已回報過，和程式無關 |
| `python -m pytest app/backend/tests/test_openalex_live.py -q` 連跑 5 次 | 5 次都是 33 passed，沒有不穩定 |
| `npm run build`（app/frontend） | 通過，只有既有的 chunk 大小警告 |
| `npx playwright test`（mock，5199） | **4 passed** |

新增與調整的測試：

- `test_openalex_live.py`
  - `test_cost_stop_reaches_concurrent_batches`：B 批 20 列在另一個執行緒跑，A 批遇到付費回應。驗證停用之後 B 批最多只再送 1 筆，沒有跑完整個佇列。
  - `test_missing_cost_header_budget_shared_by_concurrent_batches`：兩批同時開始，用 Barrier 同步。驗證合計寫入不超過 `MAX_MISSING_COST_HEADER`，並且停用。
  - `test_first_snapshot_overlaps_network`：建快照與網路各慢 0.6 秒，驗證總時間 < 1.05 秒，而且沒有遺留 `openalex-warm` 執行緒。
  - 三個新測試都先套回修正前的行為確認會失敗，再還原，`live.py` 已比對與修正版一致。
- `test_llm.py::test_text_units_and_clip`：`「BERT」、「GPT」與 ELMo 比較` 與全形括號版本都算 6 字；`cs.CL・2013。` 算 2 字；`〇々カタ한국` 算 6 字。
- `e2e/main.spec.js`
  - 主流程多檢查兩點：白話句含「再依被引排名排序」，頁尾為「被引排名涵蓋 75%」。
  - 新增測試「候選都沒有被引排名時，搜尋說明寫依相似度排序」：cs.LG 的白話句、頁尾 0%，以及標章「被引 22,000 次」。
- 第 6 條（比較結果的競態）沒有加自動測試。這個問題要讓回應晚於重設才會出現，用 mock 很難穩定重現；修正只有一行。

## 已知問題

- **第 2 條只修掉一部分。** 契約 C3 同時要求「寫入的 busy timeout ≥ 10 秒」和「整體 ≤ 15 秒」。網路階段已經用到 12 秒，加上寫入等鎖，最壞情況仍會超過 15 秒。實際上背景爬蟲每 500 筆 commit 一次，每次只持有寫入鎖幾毫秒，所以只有爬蟲異常長時間持有鎖時才會發生。我沒有縮短 busy timeout，因為那會違反契約。如果要完全符合 15 秒，請主 agent 決定二選一：
  - (a) 把網路階段縮到約 4 秒，每次大約只能補 16 篇；
  - (b) 修改契約，讓寫入等鎖不計入 15 秒。
- **快照可能少算剛補抓的列。** 冷啟動時，預熱的快照在寫入前就建好，所以剛補抓的列不會算進該組的 `group_coverage`，30 秒後快照更新才會納入。已有快照時本來就是這樣，影響很小：每次最多 61 篇，相對於門檻 0.9 的分母可以忽略。
- **白話句只處理覆蓋率為 0 的情況。** 部分候選有百分位時（0 < 覆蓋率 < 1），後端會把有百分位的排前面，其餘依相似度排序，句子仍寫「再依被引排名排序」。這大致正確，所以沒有改。
- **e2e 會重拍截圖。** 這次跑 e2e 重拍了 git 追蹤中的 `e2e/screenshots/01-04.png`。

## 需要主 agent 處理的事

1. 第 2 條剩下的部分，在上面 (a) 和 (b) 之間做決定。我建議 (b)：在契約 C3 註明「15 秒指網路階段與讀取；寫入等鎖另計，上限 10 秒」。
2. REV-FE 可以順便看一下 `Timeline.vue` 的 `enrichReps`，用 `rank_coverage` 與 `importance_coverage` 兩個欄位分工：前者給頁尾，後者給搜尋說明。
3. WP-D 更新 wiki 04／05 時，可以寫進以下三點：頁尾改為「被引排名涵蓋」；覆蓋率為 0 時白話句寫「依相似度排序」；花費保護跨批次生效。
4. 整合備註中提到的 demo 快取過期、8000 埠被舊的 uvicorn（PID 26936）占用、轉變詞雜訊、stat.ML 2021 等問題，不屬於這次的審查問題，我沒有處理。
