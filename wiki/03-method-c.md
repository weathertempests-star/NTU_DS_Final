# 03 Part II C：自己的 Filtered Search 方法

[← 回首頁](README.md)

## 目標與評分

- 介面固定：`build(self, ctx)`（不計時）與 `search(self, query, conditions, k)`（計時，**包含計算 filter**）。回傳的每個 id 都必須符合 filter。
- 在 ≥ 1,000 個 query 上和 B 比較。
- TA 會在挑選的 query 上執行 C：能跑得 5 分；全班排名再得 1–5 分，**recall 與時間各占 50%**。
- 交件：Part II C 的 `.py`（照 `Term_Project_Part_II_my_method.py` 的格式，`METHODS = [...]`）。

## 核心觀察

| 觀察 | 影響 |
|---|---|
| 每個 test 只有一個條件，三種類型各約 1/3 | 可以先判斷類型，再走專用路線 |
| `ctx.payload.mask()` 每次都對 2.1M 筆產生 bool mask | 這段時間被計時，應盡量避免 |
| `ctx.payload.inverted[field][value]` 已經是排序好的 int32 posting list | keyword filter 可以 O(1) 拿到 row ids |
| `ctx.payload.numeric["update_date_ts"]` 是 float64 欄 | 在 `build()` 裡 argsort 一次，range 就能用 `searchsorted` |
| selectivity 差很大：submitter 中位數 35 筆、labels 1.1 萬筆、range 57.5 萬筆 | 單一策略無法同時兼顧 recall 與速度 |

## 架構：filter 層 + search 層

```python
class FastFilter:
    """filter 層：只做一件事，把 conditions 轉成 row ids。"""
    def build(self, ctx): ...                       # 取得 posting list、排序時間欄
    def eligible(self, conditions) -> np.ndarray:   # 回傳 int64 row ids（可不排序）
        ...

class SearchStrategy:
    """search 層：只做一件事，在 eligible ids 內找 top-k。"""
    def build(self, ctx): ...
    def search(self, query, eligible_ids, n_total, k) -> list:
        ...
```

- 單一條件且形狀已知時走快速路徑；其他形狀退回 `ctx.payload.eligible(cond)`，確保正確性。
- 開發時兩層可以分開測：FastFilter 的輸出要與 `ctx.payload.eligible(cond)` 完全一致。

## 各類 filter 的建議路線

| 類型 | filter 層 | search 層 | 理由 |
|---|---|---|---|
| submitter（約 35 筆） | `inverted["submitter"][v]` | 直接 `ctx.scores_rows(ids, q)` 後取 top-k | 幾十筆的 exact 幾乎不花時間，recall = 1 |
| labels，符合筆數 ≤ T（例如 5–10 萬） | `inverted["labels"][v]` | 同上，exact | 1.1 萬 × 384 維的內積約 437 萬次乘加，遠小於 1 ms 等級 |
| labels，符合筆數 > T | posting list → bitmap | HNSW + `IDSelectorBitmap`，`efSearch` 隨 selectivity 放大 | 大類別（最多 16.7 萬筆）用 exact 太慢 |
| range，selectivity 高（例如 > 10%） | 不建 mask | **自適應 post-filter**：HNSW 取 k′ ≈ c·k / selectivity 個候選，用 `numeric` 欄直接檢查時間 | 只檢查 k′ 筆，不必建 2.1M 的 mask |
| range，selectivity 低 | `searchsorted` 取出 row ids | 筆數少就 exact，否則 HNSW + selector | 窄範圍時 post-filter 會找不到 k 筆 |

**安全網**：任何路線回傳少於 k 筆時，改用 exact 補齊（範本 `PlannerHNSW` 已有這個做法）。

## 要調的參數

| 參數 | 範圍建議 | 影響 |
|---|---|---|
| exact 門檻 T | 2 萬、5 萬、10 萬 | recall 與時間的交界 |
| post-filter 係數 c | 2、3、5 | range 的 recall |
| range 改走 post-filter 的 selectivity 門檻 | 5%、10%、20% | range 的時間 |
| `efSearch` 基準與上限 | 64–256、1,024–4,096 | HNSW 路線的 recall |
| HNSW `M`、`efConstruction` | 範本預設 32、80 | 建置時間與 recall；改了要重建 cache |

做法：在 `METHODS` 放多個變體，一次跑完，畫出 recall–latency 曲線（報告要用）。

## 開發與驗證

1. 先在 subset（例如前 20 萬筆）開發。注意 `closest_ids` 是用全部資料算的，subset 上要看 `vs exact` 欄。
2. 用 `--check-filter` 與自己的單元測試確認 FastFilter 與 `ctx.payload.eligible()` 結果一致。
3. 最後在全部資料、**同一台電腦**、固定 `--threads` 跑 1,000 個以上的 query；`viol` 必須為 0。
4. 記錄 build 時間（例如排序時間欄）。

## 記憶體

| 項目 | 估計 |
|---|---|
| 向量 | 約 3.3 GB |
| HNSW（含向量副本） | 約 3.3 GB + graph |
| `PayloadIndex` | 會把**所有**欄位（含 title、abstract）建成反向索引，可能再多數 GB，**需實測** |

建議在 RAM 24 GB 以上的電腦跑；不足時先用 subset 開發。

## 與 D 共用

D 的時間軸與縱向查詢也是「keyword + range」filter，只是欄位不同（類別、作者、v1 時間）。FastFilter 應設計成**通用的**：keyword 欄位用 posting list，數值欄位用排序陣列。這樣 D 的後端可以直接重用 C 的引擎（見 [06](06-system-architecture.md)）。

app 實際接上的 filtered ANN 見 [13](13-search-filtered-ann.md)：Part C 的 4-bit PQ fast-scan 需要 AVX2 版 faiss，
Windows 的 pip faiss-cpu 1.16.1 是 generic 版本（`faiss.get_compile_options()` 為空），fast-scan 每列約 200 ns，
反而比精確計算慢。交件檔 12/23 起會自動改用二元碼（見下方）；app 則 改用「pre-filter ＋ PCA 96 維壓縮掃描 ＋ 原始向量精排」，只依賴 numpy。

## 實作結果（2026-12-10）

交件檔 `Term_Project_Part_II_my_method.py`，`METHODS = [FilterRouter()]`。實作與上面的初步構想有兩點不同：

- 寬條件不走 HNSW post-filter，改成對符合的資料列掃描 4-bit PQ 壓縮碼（`pq_m=128`），取前 512 名再用原始向量重排。
- 日期範圍：`update_date_ts` 只有 4,628 個不同的值，排序後用 `searchsorted` 取連續區段。

| filter 類型 | Recall@10 | 平均 ms | p95 ms |
|---|---|---|---|
| labels | 1.0000 | 0.387 | 0.890 |
| submitter | 1.0000 | 0.046 | 0.063 |
| update_date_ts 範圍 | 1.0000 | 3.287 | 5.696 |
| 全部 | 1.0000 | 1.221 | 4.241 |

- 符合筆數 ≤ 1,024 時直接 exact。
- filter 結果與 harness 在 500 題真實測試與 804 個邊界案例上完全一致（`partc/check_filter.py`）。
- 建置 7.3 秒，額外記憶體約 0.45 GB，搜尋單執行緒。
- 開發紀錄與參數掃描指令：`partc/NOTES.md`、`docs/dispatch/batch1/WP-C.md`。

## 沒有 AVX2 時的壓縮碼（2026-12-23）

助教的機器不一定有 AVX2 版 faiss，所以交件檔預設 `codec="auto"`：建索引時各試掃一次，選較快的壓縮碼。

| 壓縮碼 | 做法 | 每列時間（有 AVX2 / 沒有 AVX2） | 精排名次 |
|---|---|---|---|
| `pq` | 4-bit PQ fast-scan，每筆 64 bytes | 2–4 ns / 約 230 ns | 512 |
| `bin` | 隨機正交投影到 512 維取正負號，每筆 64 bytes，用 Hamming 距離 | 未量 / 約 16 ns | 1,024 |

Windows 筆電（i7-13620H、32 GB、faiss-cpu 1.16.1）的全量結果見 [02](02-benchmark-a-b.md)。位元數與精排名次的取捨（同一次執行，毫秒只能互相比較）：

| 變體（二元碼位元數、精排名次） | Recall@10 | 平均 ms | 1k–10k | 10k–100k | >100k |
|---|---:|---:|---:|---:|---:|
| bin256、R=2048 | 0.9910 | 3.85 | 0.992 | 0.969 | 0.992 |
| bin512、R=512 | 0.9942 | 3.41 | 0.987 | 0.983 | 0.996 |
| **bin512、R=1024（交件設定）** | **0.9981** | **4.23** | 0.997 | 0.993 | 0.999 |
| bin512、R=2048 | 0.9992 | 4.88 | 1.000 | 0.996 | 0.999 |
| bin768、R=1024 | 0.9991 | 6.00 | 1.000 | 0.998 | 0.999 |

圖：[part2_recall_latency.png](../reports/evidence/part2_recall_latency.png)。R 加到 2,048 只多 0.0011 的 recall，時間多 15%，所以維持 1,024。
