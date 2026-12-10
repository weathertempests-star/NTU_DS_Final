# WP2 審查報告（非作者 reviewer-fixer）

範圍：`app/backend/data/store.py`、`app/backend/engine/{base,filters,exact}.py`、`app/backend/api/core.py`，以及 `docs/dispatch/batch1/WP2.md`。
結論：核心邏輯正確（filter 邊界、searchsorted、去重、缺值、排序與同分規則都對）。找到 3 個會讓結果默默出錯或回 500 的問題，都已用最小改動修好。另外新增 22 個對抗性測試。

## 已修正的問題

| # | 檔案 | 問題 | 重現 | 修正 |
|---|---|---|---|---|
| 1 | `engine/exact.py` `search()` | query 含 NaN／inf 時，所有分數都變成 NaN，結果**默默回空**，但 `eligible` 仍是 200000。WP3 的 centroid 在空集合上取平均就會得到 NaN，前端會看到「沒有結果」而不是錯誤。 | `search(np.full(384, nan), None, 5)` 回 `rows=[]`、`eligible=200000` | normalize 前檢查 `np.isfinite`，不是有限值就 `raise ValueError` |
| 2 | `engine/filters.py` `_RangeCond` | 超大整數邊界（例如 JSON 整數 `1e400` 寫成整數）會在 `math.isinf(int)` 丟 `OverflowError`，不是契約規定的 `ValueError`，API 會回 500。 | `{"v1_ts":{"range":{"gt":10**400}}}` 丟 OverflowError | 只對非 `Integral` 的值呼叫 `isinf`。超大整數交給原本的 I64 夾住邏輯：`gt` 超大值 → 空集合，`lt` 超大值 → 全部（不含缺值）。`np.float32(inf)` 也能處理。 |
| 3 | `engine/filters.py` `rows` 條件 | 超過 int64 範圍的 row id 在 `np.asarray(dtype=int64)` 丟 `OverflowError`。 | `{"rows":{"match":{"any":[10**30]}}}` 丟 OverflowError | 先在 Python 端濾掉 `[0, n)` 以外的值，再轉成 numpy。語意不變（原本就會丟掉不存在的 row）。 |
| 4 | `data/store.py` `_importance` | 只接 `ImportError`。如果 WP5 模組在 import 時丟出其他例外（例如 sqlite 或 numpy 錯誤），`/papers/{row}` 會變成 500。 | 用 `__getattr__` 會丟 RuntimeError 的假模組 | 改成 `except Exception`，與下一段呼叫時的容錯一致 |

第 1 項是會讓結果默默出錯的阻斷問題；第 2–4 項是錯誤型別或容錯問題，改動很小，所以一併修掉。熱路徑只多了檢查 384 個浮點數是否有限，不影響延遲。

## 檢查過、確認正確的部分

- 範圍邊界：gt/gte/lt/lte 都換成整數閉區間 `[lo, hi]`，`a = searchsorted(lo, left)`、`b = searchsorted(hi, right)`，沒有 off-by-one。浮點邊界用 floor 或 ceil 處理，±0.5 的情況也正確。`lo` 從 0 開始，所以缺值 −1 一定被排除。
- dense 路徑 `searchsorted(elig, [a, b])` 取到的是 `[a, b)`，區塊之間不重複也不遺漏。新測試涵蓋了剛好落在區塊邊界的 row，以及完全沒有 eligible row 的區塊。
- 去重：`rows` 與 `labels.any` 都會經過 `np.unique`。不同區塊的候選不會重複，所以 merge 後不會出現重複的 row。
- 回傳的 row 陣列不會和 store 的 posting list 或排序索引共用記憶體，呼叫端就地修改也不會污染 store（已加測試）。
- 全量衍生資料（在 flock 下讀，只讀了小檔，沒載入向量）：`line_offsets` 嚴格遞增且小於 payload 檔案大小；`arxiv_ids` 行數等於 n；176 個 posting list 都嚴格遞增；`v1_ts` 和 `update_date_ts` 都沒有負值（`v1_missing=0`）。
- 不連網：新測試在所有測試中封鎖 `socket.connect` 和 `create_connection`，並在小型資料上呼叫真正的 WP5 `importance`，結果通過。
- 不洩漏 key：WP2 的五個檔案都沒有 `API_KEY`、`print(` 或 `logging`（已加測試）。
- 記憶體：向量只載入一份並就地 normalize；排序索引每個欄位約 32 MB；gather 每塊約 24 MB。沒有發現無上限的配置，只有呼叫端給超大 k 的情況例外，見下一節。

## 沒有修、不阻斷的問題

1. `BAND_EPS = 3e-5` 在理論最壞情況下不夠：需要 ≥ 2·γ₃₈₄ ≈ 4.6e-5。但在小型資料上實測，BLAS float32 與 float64 的最大誤差只有 9.7e-8，差了 300 倍以上，所以沒有改。若要嚴格保證，可以改成 1e-4，只會多重算少量候選。
2. 缺值時 Paper 的 `v1_ts` 是 `-1`、`v1` 是 `null`。契約沒有寫 JSON 中缺值要用 −1 還是 null。全量資料沒有缺值，實際上不會發生。
3. `_importance` 會靜默吞掉 WP5 的所有錯誤，沒有寫 log，WP5 出問題時不容易察覺。
4. `importance` 讀的是 `config.DATA_CACHE_DIR`，不是 `store.cache_dir`。如果 DataStore 用了和 config 不同的 cache_dir，importance 會來自另一份資料。小型資料是全量的前綴，所以 row 仍然對得上；但測試應該 monkeypatch config。
5. `DataStore.__init__` 沒有檢查 `line_offsets` 和 `arxiv_ids` 的長度是否等於 n。目前兩份資料都已驗證一致。
6. k 沒有上限。k 很大時，會對全部 eligible row 用 float64 重算，速度慢但記憶體有界（約 24 MB/塊）。API 層（WP3、WP4）應限制 k，例如 ≤ 1000。
7. `load_vectors=False` 的 store 交給引擎時，會丟 `AttributeError` 而不是清楚的錯誤訊息。這個模式只在測試中使用。
8. dense 路徑對整個區塊做矩陣乘，即使區塊內的 eligible row 很稀疏。這只影響效能，不影響正確性。

## 測試

新檔：`app/backend/tests/test_wp2_review.py`（22 個測試）。涵蓋 NaN／inf query、query 的各種形狀與 k 的型別、k 大於 eligible、近似同分（分數只差約 1e-7）在 2 種路徑 × 3 種區塊大小下都與 canonical 參考完全一致、dense 路徑的區塊邊界、超大整數邊界、巢狀 and、空的 any、回傳陣列不共用記憶體、Paper JSON 的鍵與型別、`papers([])` 不查 importance、缺值 v1、WP5 import 時出錯、8 執行緒並行讀 payload、API 的 404／422、不連網、不碰 key。

```
.venv/bin/python -m pytest app/backend/tests/test_data_store.py app/backend/tests/test_engine_filters.py app/backend/tests/test_engine_exact.py app/backend/tests/test_wp2_review.py -q
→ 63 passed in 11.3s（原有 41 + 新增 22）
```

修正前用同樣的輸入跑過：NaN query 回空結果，超大整數丟 OverflowError。新測試在修正前會失敗。

## 主 agent 需要在全量資料上確認

1. 在 flock 下重跑 WP2 的全量 smoke（GAN 種子 row 531544 的 all／before／after／before∧cs.LG）：top-k 與延遲應該和 `WP2.md` 的表格相同，因為改動不在熱路徑上。
2. 請 WP3、WP4 的 API 層把 `ValueError`（filter 錯誤、NaN query）轉成 HTTP 400 或 422，並且限制 k。
3. 本次審查沒有載入全量向量。全量只在 flock 下讀了衍生的 npy 和 txt 小檔，每個約 17–25 MB。

## 改動的檔案

- `app/backend/engine/exact.py`（NaN／inf 檢查，+2 行）
- `app/backend/engine/filters.py`（`isinf` 只用在非整數上；`rows` 先濾範圍）
- `app/backend/data/store.py`（`_importance` 的例外範圍）
- `app/backend/tests/test_wp2_review.py`（新檔）
- `docs/dispatch/batch1/review-WP2.md`（本報告）
