# WP5 OpenAlex 離線表：回報

2026-12-10｜實作 agent（WP5）｜分支 `part-d`｜沒有 commit、add 或 stash

## 做了什麼

- `app/backend/openalex/crawler.py`：非同步抓取程式（httpx.AsyncClient、所有 worker 共用一個限速器、以 asyncio.Queue 分派工作）。
  - CLI：`python -m app.backend.openalex.crawler --rows-file <npy|txt> | --label cs.CL | --all`，另有 `--limit N`（最多抓 N 筆待抓的 row）、`--db`、`--rps`、`--concurrency`、`--batch-size`（預設 500）、`--no-key`。
  - 只打 `GET /works/doi:10.48550/arXiv.<id>?select=...`。有 key 時帶 `api_key`，速率 20 rps；沒有 key 時 8 rps。有設定 `OPENALEX_MAILTO` 就帶 `mailto`。
  - 可續抓：status 為 `ok` 或 `not_found` 的 row 會跳過，`error` 的下次重抓。輸入的 row 會先去重。
  - 429 和 5xx 以指數退避重試（1、2、4、8、16 秒，最多 5 次，也會參考 Retry-After）。遇到 429 時所有 worker 一起暫停。其他 4xx 直接記成 `error`。
  - 費用檢查：每個 200 或 404 回應都讀 `x-ratelimit-cost-usd`。只要一次大於 0，就丟 `CostError`，把已抓到的結果寫入後中止，以結束碼 2 結束，並在 stderr 印出醒目的訊息。缺這個標頭超過 20 次也視為無法確認免費而中止。
  - 每 1,000 筆印一行進度（ok、not_found、error、速率、重試次數、累計費用、剩餘額度、ETA），結束時印 JSON 摘要。
  - key 不外漏：httpx 和 httpcore 的 logger 壓到 WARNING（INFO 等級會記錄含 key 的 URL）。連線錯誤只記錄例外型別名稱，不記錄訊息。所有輸出都不含 URL。
- `app/backend/openalex/store.py`：實作契約規定的 `get_work`、`importance`、`citation_evidence`、`coverage`。另外加了 `reset_cache()` 供測試使用。資料庫以唯讀連線（`mode=ro`）開啟，所以不會建立空檔。表不存在或沒有資料時一律回空值。
- `app/backend/openalex/report.py`：`python -m app.backend.openalex.report [--label X | --rows-file F] [--json]`，輸出狀態計數、覆蓋率、OpenAlex percentile 為空的比例、自算 percentile 有值的比例、referenced_works 為空的比例、DOI 比對方式（arXiv DOI 或已發表版本）和 type 分布。
- `app/backend/openalex/common.py`：資料表結構（與契約相同，另加 `status` 索引）、WAL 模式、路徑，以及讀取 arxiv_ids、labels posting list 和 rows 檔的函式。

## 語意上的決定（請主 agent 確認）

1. **percentile 的算法**：採中位排名，`(小於的篇數 + 小於等於的篇數) / (2n)`，同分取平均。母體是同一個 v1 年（UTC）乘同一個 first_label、且 `status=ok`、`cited_by_count` 不為空的論文，母體包含該論文本身。母體少於 30 篇時回 None。
2. **`importance` 和 `citation_evidence` 對每個輸入的 row 都回一筆**。沒有資料時值為 None，`source` 為 `"none"`，所以 `.get(row)` 和迭代都能用。
3. **`citation_evidence`**：只要任一方沒有 ok 的資料，結果就是 None。引用方的 referenced_works 為空時，也回 None 而不是 False，因為空清單代表 OpenAlex 沒有解析出參考文獻，不代表沒有引用。
4. **`coverage`**：rows 中 `status=ok` 的比例。rows 為空時回 0.0。
5. **快取**：各組排序後的被引數陣列會快取。資料庫檔案或 `-wal` 的 mtime 或大小有變動時才重建，而且最多每 30 秒重建一次，這樣背景抓取期間後端也能讀。
6. **注意 percentile 的偏差**：母體只包含「已抓到的」論文。如果只抓 cs.CL 的 posting list，first_label 為 cs.CL 的組別會完整，但 first_label 是其他類別（例如 cs.LG）的 cs.CL 論文，母體只有交叉列在 cs.CL 的那一小部分，會有偏差。要讓這個數字公平，需要抓完同年、同 first_label 的所有論文，或抓全量資料。

## 測試

`.venv/bin/python -m pytest app/backend/tests/test_openalex.py -q` 的結果是 **18 passed（0.6 秒）**。測試使用小型資料（依契約設定環境變數）、暫存的 DATA_CACHE_DIR（以符號連結指向 `app/data_cache_small` 的 npy 檔）、暫存 SQLite 和 httpx.MockTransport，不連網。

測試涵蓋：

- 欄位解析，以及請求的參數與路徑（確認沒有用到 `/works/arxiv:`）。
- ok、not_found 和其他 4xx 的處理，以及續抓與 `--limit`。
- 429 和 503 的退避重試，持續 5xx 時記成 error。
- 連線錯誤不會讓 key 出現在 log 裡。
- 遇到付費請求時中止，且先前的結果有保留；缺費用標頭時中止；CLI 的結束碼為 2。
- 限速器的請求間隔。
- 讀取 rows 檔的函式。
- 沒有表時回空值。
- percentile 的值、同分處理、母體不足時回 None、快取更新。
- 引用證據、覆蓋率和報告。

## 真實小量 smoke test（全量資料，不需要 flock）

- 樣本：從全量資料 cs.CL 的 posting list（38,147 筆）以 seed 0 隨機抽 300 筆（`np.random.default_rng(0).choice`，排序後存在 scratchpad），以 `--rows-file` 抓取。寫入 `app/data_cache/openalex.sqlite`。
- 結果：300 次請求，ok 300、not_found 0、error 0、重試 0，費用 0（每個回應都是 `x-ratelimit-cost-usd: 0`，`remaining-usd` 維持 1），耗時 15.6 秒，約 19.2 rps。
- 再跑一次同一個指令：0 次請求，300 筆全部跳過，續抓功能正常。
- 報告數字（300 筆）：
  - 覆蓋率 1.00。
  - OpenAlex percentile 為空的有 40.7%。
  - 自算 percentile 有值的有 46%（目前只抓了 300 筆，多數組別的母體不到 30 篇；抓完全量的 cs.CL 後會上升）。
  - referenced_works 為空的有 1%。
  - DOI 比對：arXiv DOI 125 筆、已發表版本 175 筆（OpenAlex 把預印本合併到正式版）。
  - type：conference-paper 138、preprint 122、article 37、book-chapter 2、review 1。
  - 被引數中位數 15，最大 13,889。
- 抓取前另外實測：舊式 id（例如 `hep-th/9901001`）也能用 DOI 查到；不存在的 id 回 404，費用為 0。帶 key 時，免費請求不會減少 `x-ratelimit-remaining`。

## 檔案

- `app/backend/openalex/common.py`、`crawler.py`、`store.py`、`report.py`（`__init__.py` 維持原樣）
- `app/backend/tests/test_openalex.py`
- 資料：`app/data_cache/openalex.sqlite`（300 筆，不進 git）

## 需要主 agent 處理

- **長時間抓取**：在 20 rps 下，cs.CL 全部約 33 分鐘：`.venv/bin/python -m app.backend.openalex.crawler --label cs.CL`。全量 2,138,591 筆約 30 小時：`--all`。中斷後重跑同一個指令即可續抓。
- 如果 percentile 要用於 cs.CL 以外的 first_label 組別，需要抓那些組別的完整母體（見決定 6）。
- 契約只寫「percentile（0–1）」，第 1 點的中位排名定義如果要寫進契約，需要由主 agent 更新。
- 沒有缺少的套件，也沒有修改擁有範圍以外的檔案。
