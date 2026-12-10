# Review：WP-C（Part II C 外掛 FilterRouter）

審查者：非作者 reviewer-fixer｜2026-12-10｜分支 part-d｜範圍：`Term_Project_Part_II_my_method.py`、`partc/`

## 結論

- small 重跑確認：**violations／invalid／errors／incompl 全為 0；vs exact 0.9999（offset 1000 那組 1.0000）**，平均 0.18 ms（Exact 3.3 ms）。與 WP-C 報告一致。
- filter 語意（searchsorted 的 side、NaN、±inf、超大 int、bool／字串界限、Qdrant `key` 寫法、`and`／`must` 單一 leaf、退回路線）逐筆與 `payload.eligible` 相同；harness 丟例外的輸入，外掛也丟同類例外。
- 找到 1 個阻斷問題並已修正：build 時 faiss 丟例外不會退回，會讓整個 benchmark 中斷。其餘沒有正確性 bug。

## 阻斷問題（已修）

1. **build 階段的 faiss 失敗沒有退回路線**（`Term_Project_Part_II_my_method.py` `build()`）
   - 檔頭和 WP-C 報告都說「faiss 版本缺功能時自動改走快速 filter + 精確計算」，但只有 build 之後的 `_self_test` 包在 try 裡。`_build_keyword_ivf`／`_build_range` 裡的 `IndexIVFPQ`、`add_core`、`IndexIVFPQFastScan(ivfpq)` 如果丟例外（例如助教的 faiss 版本較舊，或記憶體不足），harness 的 `m.build(ctx)` 沒有 try，整個 benchmark 會直接中斷，連 Exact／B 的結果都拿不到。
   - 修法（最小改動）：兩個建索引迴圈包進 `try/except Exception`。失敗時清掉 faiss 物件，呼叫既有的 `build_filter_only()` 保留排序索引，設 `degraded=True`，並跳過 self-test。查詢走既有的 degraded 分支：快速 filter 加 `ctx.exact_topk`，慢但正確。
   - 驗證：`partc/test_adversarial.py` 第 6 項把 `faiss.IndexIVFPQFastScan` 換成會丟例外的函式。build 沒有中斷，60 個 query 都合法，而且與 Exact 完全相同。正常路線的結果與速度不變（見下表）。

## 非阻斷問題（未改）

1. **posting list 沒有去重**：harness 的 `PayloadIndex.build` 遇到 list 欄位裡重複的元素（例如 `["cs.CL","cs.CL"]`，或同時有 `1` 和 `True`）時，會把同一個 row 加兩次。`_exact_rows` 和 kw 倒排表都不去重，這時會回傳重複 id，被算成 invalid。**arxiv 沒有這種情況**：small 的 14 個欄位，每個 posting list 都嚴格遞增；全量 2,138,591 行用 flock 串流掃過，沒有任何 list 欄位有重複元素。所以只影響其他資料集，不用為此多付一次 `np.unique` 的成本。
2. **self-test 的 range 是隨機抽的**：落在 `<= exact_below` 時不會走到 faiss 的 range 路線（全量上機率約 0.05%）。如果改成固定取中間一半，偵測會更確定。屬於強化，不是 bug。
3. **`rows` 路線最多 gather 65,536 列**（暫存約 100 MB）：只有非 labels 的大 posting 會走到（例如 `license`）。arxiv 的 tests 只有 labels、submitter、update_date_ts，而且 harness 的 `exact_topk` 每塊也是這個大小，所以不是無上限的記憶體問題。
4. `partc/summarize.py` 讀 tests.jsonl 時不跳過空白行（harness 會跳過）。tests.jsonl 有空白行時分類會錯位；目前的資料沒有空白行。
5. small 上「Exact vs closest_ids 0.093」的 WARNING 是預期的：closest_ids 是用全量資料算的，請看 vs exact。
6. 沒有找到：機密外洩、網路存取、絕對路徑、讀寫檔案。交件檔只依賴標準函式庫、numpy 和 faiss。`partc/` 的腳本只讀 `Dataset/`。

## 新增測試：`partc/test_adversarial.py`

| 項目 | 內容 |
|---|---|
| 1 | 直接呼叫 `_scan`／`_search_range` 跑 15 組 (lo, hi)：chunk 邊界、邊界 ±1、資料尾端的不完整 list、exact_below 門檻 ±1。檢查**精排前**的粗排候選全部落在 [lo, hi)、沒有重複、筆數 = min(hi-lo, R)，以及 recall |
| 2 | 188 個 range 條件：值上有大量重複、±0.5、int／float、2^70、±inf、NaN、bool、字串、`{}`、gt 與 gte 並存、Qdrant 寫法 |
| 3 | 34 個奇怪形狀：`{"and": dict}`、巢狀、重複 leaf、or／not、match 內多個鍵、多個運算、未知運算子、unhashable 欄位名或值、`{"and":[{}]}`；degraded 路線也再跑一次 |
| 4 | float64 和非連續的 query 與 float32 的結果完全相同 |
| 5 | metric l2／ip 各 150 個 query |
| 6 | 模擬 faiss 在 build 時丟例外（上面的阻斷問題） |

突變驗證：拿掉 `IDSelectorRange` 時，第 1 項報 103 個 FAIL（recall 降到 0.74）；把 `lt` 的 searchsorted side 改成 right 時，第 2 項報 81 個 FAIL。

## 測試指令與結果（皆在 small；修正後重跑）

| 指令 | 結果 |
|---|---|
| `.venv/bin/python partc/test_adversarial.py Dataset/arxiv_small` | PASSED。range 邊界 recall 0.9996；l2／ip 1.0000 |
| `.venv/bin/python partc/test_edge_cases.py Dataset/arxiv_small` | PASSED |
| `.venv/bin/python partc/check_filter.py Dataset/arxiv_small --tests 500`（另跑 `--offset 1000`） | 500/500 + 804/804；500/500 + 900/900 |
| `.venv/bin/python Term_Project_Part_II_filtered_bench.py Dataset/arxiv_small --queries 1000 --threads 8 --plugin Term_Project_Part_II_my_method.py --out partc/results/review_small.csv` | FilterRouter：vs exact **0.9999**，0.182 ms（p95 0.52），viol/invalid/errors/incompl = 0/0/0/0；Exact 3.32 ms；B 0.477 ms、vs exact 0.328 |
| 同上加 `--offset 1000 --no-baseline`，輸出 `partc/results/review_small_off1000.csv` | vs exact **1.0000**，0.194 ms，全部 0 |
| `partc/summarize.py`（review_small.csv） | labels 0.9997／0.108 ms；submitter 1.0／0.012 ms；range 1.0／0.433 ms |
| 全量資料只跑了一次（加 flock）：串流掃 `Dataset/arxiv/payloads.jsonl` | 2,138,591 行；list 欄位沒有重複元素；`update_date_ts` 全部是 int |

## 主 agent 要在全量資料上確認的事

1. 照 `docs/dispatch/batch1/WP-C.md` 的「需要主 agent 處理的事」第 1 項跑 (a)–(d)，全部加 flock。重點確認：
   - build 的 log **沒有**出現 `index build failed` 或 `self-test failed`（出現就代表走了精確路線，數字會慢很多）；
   - viol／invalid／errors／incompl 全為 0，range 欄的 vs exact ≥ 0.999。
2. 用 `/usr/bin/time -v` 包一次 (b)，記下 peak RSS。報告估計常駐約 0.45 GB、build 尖峰另加約 1 GB，再加上 harness 本身的 X 3.1 GiB 和 payload pickle。
3. build 時間（估計 30–90 秒）與 pq_m／R 的選擇，依 WP-C 報告的掃參數流程決定。
4. 我沒有改 `Term_Project_Part_II_filtered_bench.py`，也沒有改 `partc/` 和交件檔以外的檔案；沒有 git 操作。
