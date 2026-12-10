# WP5 審查：OpenAlex 離線表

2026-12-10｜非作者審查 agent｜分支 `part-d`｜沒有 commit、add 或 stash，也沒有改 `app/backend/openalex/` 以外的既有檔案

範圍：`app/backend/openalex/`（common、crawler、store、report）、`app/backend/tests/test_openalex.py`、`docs/dispatch/batch1/WP5.md`。

## 結論

store 的契約形狀（`get_work`、`importance`、`citation_evidence`、`coverage`）、percentile 的中位排名（`searchsorted` 的 left 和 right 都正確，結果落在 [0, 1]）、`>= MIN_POPULATION` 的邊界、組別隔離、缺值處理，以及唯讀 WAL 連線都沒有問題。WAL 唯讀連線已實測：抓取程式關閉後，`mode=ro` 仍能開啟；寫入者同時寫入時，讀取端也能讀到新資料。

找到 2 個會影響長時間抓取的錯誤，另有 2 個全量資料下的記憶體問題，都已修正。這次沒有發現 key 外漏，單元測試也沒有連網。

## 已修正的問題

1. **crawler：一筆壞回應就會讓整個抓取中止**（`crawler.py` 的 `fetch_one`）。原本只攔 `httpx.TransportError`，但 `httpx.DecodingError`（例如 gzip 損壞）和 `httpx.TooManyRedirects` 是 `RequestError` 的子類別，不屬於 `TransportError`，會一路丟到 `main` 變成 traceback，`--all` 約 30 小時的抓取就會中斷。已改成攔 `httpx.RequestError`，照常退避重試，用完次數後記成 `error`，log 仍然只記型別名稱。測試：`test_decoding_error_and_redirect_loop_do_not_kill_crawl`（修正前失敗）。
2. **crawler：`--limit` 給負數會反過來幾乎全抓**。原本是 `todo[:limit]`，`--limit -1` 會變成「除了最後一筆以外全部抓」。已改成 `todo[:max(0, limit)]`。測試：`test_negative_limit_fetches_nothing`（修正前失敗）。
3. **report：全量資料下記憶體沒有上限**。原本的 `summarize` 會 `fetchall` 整張表，連 `refs_json` 一起讀，每筆再 `json.loads`，接著對所有 ok 的 row 一次呼叫 `importance`。全量 2M 筆時，這會用掉 GB 級的 RAM。已改成逐列串流統計，「參考文獻是否為空」改在 SQL 裡判斷（`refs_json IS NULL OR refs_json = '[]'`；crawler 寫入的空清單一定是 `"[]"`），`importance` 改成每 50,000 筆分塊呼叫。輸出完全不變：在真實的 300 筆表上重跑，數字與 WP5 回報的一致。
4. **store：重建快取時的記憶體尖峰**。原本 `_build_groups` 會把 `fetchall()` 讀出的 2M 個 tuple 轉成陣列，約數百 MB 的暫時記憶體；後端在抓取期間最多每 30 秒重建一次，而且這個程序同時還常駐 3.1 GiB 的向量。已改成用 `np.fromiter(itertools.chain.from_iterable(cursor))` 串流讀取，結果不變。

## 未修正的問題（不阻擋）

- **cost 標頭只在 200 和 404 檢查**。429、5xx 和其他 4xx 回應不讀 `x-ratelimit-cost-usd`。如果額度用完時 OpenAlex 回 429，而且這種回應也會扣費，抓取程式不會發現。建議在任何回應帶有這個標頭且值大於 0 時都中止。
- **超出範圍的 row**（負數或大於等於 N）不會發出請求，但會寫進一筆 `status=error`、`arxiv_id=""` 的資料列，而且每次執行都會再試一次。這對結果無害，只是多了雜訊。可以在 `crawl` 開頭先把這些 row 濾掉。
- **重建 percentile 快取時持有 `_lock`，並掃描所有 ok 的資料列**。全量資料下估計每次 1 到 2 秒，抓取期間最多每 30 秒一次，其他 `importance` 請求要在這段時間等待。抓取完成後就不會再發生。
- **`coverage` 和 report 計算母體的方式不同**：`coverage` 會把重複的 row 重複計算（分子分母都算），report 則先去重。兩者各自一致，但數字可能略有差異。
- **引用證據可能漏判**：OpenAlex 會把預印本合併到正式版的 work（這次的 300 筆裡有 175 筆是這樣）。如果別篇論文的 `referenced_works` 指向另一個沒有合併的預印本 work id，`cites_seed` 會是 False 而不是 True。這是資料來源的限制，前端應該把 False 呈現成「未發現引用」，而不是「確定沒有引用」。
- percentile 的母體只包含已抓到的論文，所以有偏差。WP5 回報的第 6 點已經說明，這次不重複。

## 沒有問題的項目

- **key 外漏**：`httpx` 和 `httpcore` 的 logger 壓在 WARNING，log、進度輸出、統計和 CostError 訊息都不含 URL 或 key。新增的測試在 `caplog` 設為 DEBUG、經過 429 重試和 CostError 的情況下，確認 key 沒有出現在 log record、進度輸出、例外訊息、SQLite 檔和 `-wal` 裡。
- **連網**：測試都用 `MockTransport`，CLI 測試把 `crawl` 換成假的函式。新測試檔用 autouse fixture 擋掉 `socket.connect`、`connect_ex`、`create_connection` 和 `getaddrinfo`。
- **去重**：先保留第一次出現的順序再去重；`skipped` 和 `pending` 的計數也正確。
- **缺值**：ok 但 `cited_by_count` 為 NULL 的論文不會進入母體，自己的 percentile 回 None，source 仍是 `openalex`。v1 為 −1 的論文不屬於任何組別。少了 npy 檔或資料庫損壞時都回空值，不會丟例外。
- **JSON 形狀**：鍵是 Python int，值裡沒有 numpy 型別，可以直接用 `json.dumps`。`data/store.py` 的 `NO_IMPORTANCE` 與 store 回傳的鍵一致。

## 改動的檔案

- `app/backend/openalex/crawler.py`：例外改攔 `httpx.RequestError`；`limit` 負數視為 0。
- `app/backend/openalex/store.py`：`_build_groups` 改用串流讀取，並加上 `import itertools`。
- `app/backend/openalex/report.py`：`summarize` 改成串流統計，並分塊呼叫 `importance`。
- 新增 `app/backend/tests/test_openalex_review.py`：17 個對抗測試，fixture 和 helper 直接從 `test_openalex.py` 匯入。

## 測試

```
.venv/bin/python -m pytest app/backend/tests/test_openalex.py app/backend/tests/test_openalex_review.py -q
→ 35 passed（0.8 s）；修正前新測試有 2 個失敗（DecodingError/TooManyRedirects、負 limit）
.venv/bin/python -m pytest app/backend/tests/ -q
→ 76 passed（11 s）
timeout 120 flock -w 60 app/data_cache/.realdata.lock .venv/bin/python -m app.backend.openalex.report --json
→ 真實 300 筆表：coverage 1.0、percentile_null 0.4067、own_percentile 0.46、empty_refs 0.01、
  doi arxiv 125／published 175、type 分布與 WP5.md 一致
```

新測試涵蓋：

- percentile 的母體剛好 30 篇和 29 篇的邊界、上下界、組別不互相混入。
- ok 但被引數為 NULL 的論文，以及 v1 缺值的論文。
- 超出範圍或負數的 row、輸入為 int32 陣列、可以直接 JSON 化。
- 資料庫損壞、缺少 npy 檔。
- 引用證據的邊界：種子沒有參考文獻、種子是 error、種子本身也在 rows 裡、rows 有重複。
- crawler：超出範圍的 row 不發請求、壞的 JSON 本體、去重後的順序、負數的 limit、DecodingError 和 TooManyRedirects、404 缺 cost 標頭、cost 標頭無法解析。
- key 不外漏，以及 report 的去重、NULL 的 refs 和空的 rows。

## 主 agent 需要在全量資料上驗證

1. 跑長時間抓取（`--label cs.CL` 約 33 分鐘，`--all` 約 30 小時）的時候，看 stderr 有沒有 traceback，以及 summary 裡 `error` 的比例。如果有很多 `http_4xx` 或 `no_arxiv_id`，就去查 id 還原的結果。
2. 抓取期間讓後端同時在跑，確認 `/timeline/representatives` 的延遲。重建 percentile 快取時會持有鎖，每次約 1 到 2 秒，最多每 30 秒一次。
3. 抓完後在 flock 下跑 `report --label cs.CL --json`，確認 `coverage_ok` 和 `ok_with_own_percentile`。後者在抓完 cs.CL 以後應該明顯高於 0.46。
4. 決定是否要採用「任何回應的 cost 標頭大於 0 都中止」的建議（見上方「未修正的問題」第 1 項）。要長跑 `--all` 之前建議先加上。
