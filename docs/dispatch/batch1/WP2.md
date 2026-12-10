# WP2 報告：資料存取與精確引擎

狀態：已實作，小型資料測試全數通過，全量資料 smoke（flock）跑過 1 次。尚未經主 agent 驗證。

## 做了什麼

- `DataStore`／`get_store()`（`app/backend/data/store.py`）
  - `vectors.npy` 用一般 `np.load` 整份載入（不用 mmap），再以每塊 262,144 列就地做 L2 normalize。範數為 0 的列維持全 0，不會產生 NaN。
  - 時間、類別 CSR 和 `first_label` 從衍生資料載入。`arxiv_ids` 存成 bytes 陣列以節省記憶體。
  - `paper()`／`papers()` 依 `line_offsets` 用 `os.pread` 讀單行，多執行緒下也安全。標題、摘要和作者會清掉多餘空白，`v1` 是 UTC 日期，缺值時為 `None`。
  - `importance` 在用到時才 import `app.backend.openalex.store.importance`，每批只查一次。遇到 ImportError 或任何例外時，改用 `{"cited_by_count":None,"percentile":None,"openalex_percentile":None,"source":"none"}`。
  - 另外提供：`label_rows`、`label_count`、`sorted_index(field)`（穩定 argsort，第一次用到才建）、`is_loaded()`，以及測試用的 `set_store()`。
- `eligible_rows`（`app/backend/engine/filters.py`）
  - labels 用 posting list 查，支援 `value` 和 `any`。數值欄位用 argsort + searchsorted；上下界一律換成整數閉區間，下界從 0 起算，所以缺值 −1 不會落在任何範圍內。
  - `rows.match.any` 和 `value` 都支援，不存在的 row 直接略過。
  - 求值方式：先展開筆數最少的條件，其他條件只對這份候選逐筆檢查，不會把百萬筆的區間整個展開。
  - 不認得的欄位或運算子、型別錯誤、NaN、空的 range、`or`／`must` 都會 `ValueError`。
- `ExactEngine` 與註冊表（`engine/exact.py`、`engine/base.py`）
  - 依密度選路徑：符合筆數 / 範圍長度 < 0.25 時，分塊取出符合的列再計算（gather）；否則對連續區塊直接做矩陣乘（block）。
  - **發現的問題**：BLAS 的 float32 內積會因為列在區塊中的位置不同，最後 1 ulp 不一樣。實測同一個向量會得到 1.0 或 0.9999998，同分時的順序因此不穩定。
  - **處理方式**：先用 BLAS 粗算，再把「≥ 第 k 名 − 3e-5」範圍內的候選用 float64 重算後轉回 float32。之後依（分數降冪、row 升冪）排序。
  - query 會自動 normalize；零向量直接回傳前 k 個符合的 row。
  - `get_engine(name)` 回傳單例；WP9 用 `register_engine("planner", factory)` 就能加上新引擎，不必改 `base.py`。
- API（`app/backend/api/core.py`）
  - `GET /api/health`：回傳 `{"status":"ok","n","engine":"exact","offline"}`，第一次呼叫時會觸發載入。
  - `GET /api/papers/{row}`：回傳含 abstract 與 importance 的 Paper；row 超出範圍時回 404。

## 檔案

- `app/backend/data/store.py`
- `app/backend/engine/base.py`、`filters.py`、`exact.py`
- `app/backend/api/core.py`
- `app/backend/tests/test_data_store.py`、`test_engine_filters.py`、`test_engine_exact.py`

## 測試

```
.venv/bin/python -m pytest app/backend/tests/test_data_store.py app/backend/tests/test_engine_filters.py app/backend/tests/test_engine_exact.py -q
→ 41 passed in ~10s
```

### filter 測試

參考實作直接從 `payloads.jsonl` 讀每筆的 labels，並逐列比較原始數值，不用 posting list 或排序索引。共跑 2 組，每組 300 個隨機 filter：一組用原資料，另一組把 5% 的 v1_ts 設成 −1。兩組結果都與參考實作完全相同。

隨機 filter 涵蓋：

- 剛好落在既有時間戳上的 gt/gte/lt/lte 邊界，包括重複值很多的 `update_date_ts`
- ±0.5 的浮點邊界、範圍外的值、±inf
- 未知類別、`any`、超出範圍或重複的 rows
- 空結果，以及超過 5 萬筆的大結果（兩者都有斷言數量下限）

另有獨立測試涵蓋邊界計數（gte − gt = 等值筆數）、缺值永遠不符合、18 種非法 filter 會 raise。

### 引擎測試

- 60 組隨機查詢（含 filter 與各種 k）都和 float64 暴力計算一致。
- 強制只走 block 或只走 gather，結果也都一致。
- 重複向量跨多個區塊時，同分依 row id 排序。
- 其他邊界情況：k > eligible、k = 0、空集合、零向量、維度錯誤。

### 全量 smoke（flock，1 次）

指令：`flock app/data_cache/.realdata.lock .venv/bin/python <scratchpad>/full_smoke.py`

- 載入 2.6 秒（檔案在 page cache 時），RSS 3.30 GiB，抽樣範數落在 0.9999998–1.0000001。
- 種子：row 531544，1406.2661 *Generative Adversarial Networks*，2014-06-10。

| 查詢 | eligible | 延遲 ms（冷 / 熱） | top-3 |
|---|---|---|---|
| all | 2,138,591 | 99 / 97–106 | 1613529 *Generative Adversarial Networks*（2022，1.0000）；531544 種子本身（1.0000）；1679785 *GANs and Other Generative Models*（0.9379） |
| before（v1_ts < 種子） | 945,784 | 146 / 105–111 | 391140 *Layer-wise learning of deep generative models*（0.7177）；487463 *Learning Generative Models with Visual Attention*（0.6611）；1848967 *A generative model for feedback networks*（0.6437） |
| after（v1_ts > 種子） | 1,192,806 | 60 / 61 | 1613529 同名論文（1.0000）；1679785（0.9379）；787120 *Generative Multi-Adversarial Networks*（0.9076） |
| before ∧ cs.LG | 5,014 | 3.7 / 3–4 | 391140；493313 *Stochastic Backpropagation…*；435875 *Deep Generative Stochastic Networks…* |

- before 的 top-10 和全量暴力計算完全相同。所有結果的 v1_ts 都在 [0, 種子)，after 的結果都 > 種子。
- 讀 10 篇 paper 共 3.2 ms。

## 已知問題與注意事項

- 同名論文（1613529）在 all 查詢中排在種子之前。兩者向量的低位元不同，並非真正的同分。WP4 需要自己排除種子並對同名論文去重。
- 「before」中第 1 名 *Layer-wise learning…* 符合 WP4 的驗收預期。
- 第一次 `get_engine` 或 `/health` 會觸發載入，全量資料約 3 秒（冷磁碟會更久）。
- `sorted_index` 第一次用到某個數值欄位時才建。上表 before 的冷查詢（146 ms）比熱查詢多約 40 ms，這段差距包含建索引的時間。

## 需要主 agent 處理

1. 建議在 `main.py` 加 startup hook，呼叫 `get_store()` 並預先建好 `store.sorted_index("v1_ts")`，避免第一個使用者請求等待載入。
2. 給 WP3／WP4：
   - 用 `store.papers(rows, abstract=False)` 一次取列表，importance 會批次查詢。
   - 用 `get_engine("exact").search(q, flt, k)` 搜尋，`SearchResult` 的 `eligible` 和 `latency_ms` 可直接放進 QueryInfo。
   - filter 錯誤會 raise ValueError，API 層要轉成 HTTP 400 或 422。
