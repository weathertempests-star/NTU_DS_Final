# WP-C 報告：Part II C 方法（FilterRouter）

狀態：已實作，只在 `Dataset/arxiv_small` 上驗證；**沒有跑全量資料**（依交接卡，由主 agent 跑）。尚未經主 agent 驗證。

## 結論

- 交件檔 `Term_Project_Part_II_my_method.py`：`METHODS = [FilterRouter()]`，只依賴標準函式庫、numpy、faiss。
- small（1,000 queries，`--threads 8`，單獨跑）：**vs exact 0.9999、平均 0.180 ms、p95 0.52 ms**。Exact 3.23 ms，B 0.47 ms（vs exact 0.33）。viol／invalid／errors／incompl 全為 0，build 0.7 s。
  - labels 0.107 ms（0.9997）、submitter 0.012 ms（1.0）、range 0.428 ms（1.0）。
  - 唯一的誤差是 query 55：兩個完全相同的向量同分落在第 10 名邊界，Exact 的 float32 BLAS 依列位置差 1 ulp 決定誰先，無法對齊。
- 全量推估：平均約 1 ms（range 2–3 ms 主導），recall ≈ 0.999 以上。常駐記憶體約 0.45 GB，build 尖峰另加約 1 GB，不需要 HNSW。

## 做了什麼

1. **filter 層**（查詢時不建 N 長度 mask）
   - keyword：直接取 `ctx.payload.inverted[field][value]`。
   - `update_date_ts`：build 時穩定 argsort，查詢用兩次 `searchsorted` 得到 `[lo, hi)`。`gt`→right、`gte`→left、`lt`→left、`lte`→right；NaN 界限回空集合；界限先轉 float，與 harness 的 float64 比較一致。
   - 只接受單一葉節點（`{"and":[leaf]}`、`{"must":leaf}`、bare leaf、Qdrant `{"key":...}`）。其他形狀退回 `ctx.payload.mask` + `ctx.exact_topk`；奇怪輸入（unhashable、overflow）也退回。
2. **search 層**（全部單執行緒）
   - 符合筆數 ≤ 1024 時直接精確算。
   - labels：每類別一個 IVF list。range：時間排序後每 4,096 筆一個 list，id 存時間位置，兩端用 `IDSelectorRange`。
   - 壓縮碼用 4-bit PQ fast-scan（`pq_m=128`，64 bytes／列）。掃描全部符合列後，取前 512 名用 `ctx.X` 精排。
   - build 後跑自我測試；這版 faiss 缺功能時，自動改走「快速 filter + 精確計算」。
3. **為什麼這樣選**（詳見 `partc/NOTES.md`）
   - 查詢內 OpenMP 平行在 harness 裡會慢 10–100 倍。Exact 剛跑完時 OpenBLAS 執行緒還在 spin，平行區段搶不到 CPU；單獨量 0.085 ms 的設定，在 harness 裡變成 11.6 ms。
   - 這份資料用 ANN 要做到高 recall 很貴：在 small 的 range 上，HNSW+selector 用 ef=512 只有 0.988（1.1 ms），k-means IVF 探測 25% 也只有 0.988。
   - 全掃 fast-scan 碼每列約 2 ns，是 SQ8 的十分之一，recall 不受 ANN 影響。

## 檔案

- `Term_Project_Part_II_my_method.py`（交件檔，改寫）
- `partc/variants.py`：可調變體，用 `PARTC_VARIANTS` 挑選，第一個 `spacer(ignore)` 用來吸收順序效應。
- `partc/check_filter.py`：快速 filter 與 `payload.eligible` 的比對。
- `partc/test_edge_cases.py`：邊界案例測試。
- `partc/summarize.py`：依 filter 類型彙整 CSV。
- `partc/NOTES.md`：開發紀錄。
- 分析腳本：`partc/profile_paths.py`、`profile_range_breakdown.py`、`analyze_codec_recall.py`、`analyze_range_paths.py`、`analyze_rerank_depth.py`、`analyze_depth_scaling.py`、`bench_codec_speed.py`、`bench_rerank_blas.py`
- `partc/results/*.csv`：small 的 harness 輸出。`ab_full_q1000.csv` 是主 agent 的，我沒有動。

## 測試指令與結果（small）

| 指令 | 結果 |
|---|---|
| `.venv/bin/python partc/check_filter.py Dataset/arxiv_small --tests 500` | real 500/500 一致（全走快速路線）；edge 804/804 一致 |
| `... check_filter.py Dataset/arxiv_small --tests 500 --offset 1000` | 500/500、900/900 一致 |
| `.venv/bin/python partc/test_edge_cases.py Dataset/arxiv_small` | PASSED。涵蓋 k = 0／1／10／100／700、空集合、未知值、`match.any`、多條件 AND、OR、`{}`，degraded 路線也測過 |
| `.venv/bin/python Term_Project_Part_II_filtered_bench.py Dataset/arxiv_small --queries 1000 --threads 8 --plugin Term_Project_Part_II_my_method.py --out partc/results/final_small.csv` | 見「結論」 |
| 同上加 `--metric l2`／`--metric ip --no-baseline --queries 300` | vs exact 1.0000，0 違規 |
| `.venv/bin/python Term_Project_Part_II_filtered_bench.py Dataset/arxiv_small --queries 1000 --threads 8 --no-baseline --plugin partc/variants.py --out partc/results/final_variants_small.csv` | 全部 0 違規。pq96-R1024、pq128-R1024、pq192-R256 的 vs exact 為 1.0000 |

## 需要主 agent 處理的事

### 1. 全量驗證與掃描參數

全部用 flock，每組都在 10 分鐘內。HNSW 已有快取，但掃參數時可加 `--no-baseline`，省下 B 的時間。

```bash
# (a) filter 正確性：只載入 payload
flock app/data_cache/.realdata.lock .venv/bin/python partc/check_filter.py Dataset/arxiv --tests 500

# (b) 交件檔單獨跑（正式情境：排在 Exact、B 之後）
flock app/data_cache/.realdata.lock .venv/bin/python Term_Project_Part_II_filtered_bench.py Dataset/arxiv \
    --queries 1000 --threads 8 --plugin Term_Project_Part_II_my_method.py --out partc/results/full_final.csv
.venv/bin/python partc/summarize.py Dataset/arxiv partc/results/full_final.csv

# (c) 掃參數：分三組，每組約 4 個實例，每個常駐約 0.45 GB
for g in "spacer,default,pq96-R1024,pq96-R512" "spacer,pq128-R256,pq128-R1024,pq192-R256" "spacer,t-ex256,t-ex4k,t-ch16k"; do
  PARTC_VARIANTS=$g flock app/data_cache/.realdata.lock .venv/bin/python Term_Project_Part_II_filtered_bench.py \
    Dataset/arxiv --queries 1000 --threads 8 --no-baseline --plugin partc/variants.py \
    --out partc/results/full_sweep_$(echo $g | cut -d, -f2).csv
done
.venv/bin/python partc/summarize.py Dataset/arxiv partc/results/full_sweep_<name>.csv

# (d) 選定後，用不重疊的 query 確認
flock app/data_cache/.realdata.lock .venv/bin/python Term_Project_Part_II_filtered_bench.py Dataset/arxiv \
    --queries 1000 --offset 1000 --threads 8 --plugin Term_Project_Part_II_my_method.py --out partc/results/full_final_off1000.csv
```

選法：看 `summarize.py` 的 range 欄，在 vs exact ≥ 0.999 的設定裡挑平均時間最低的。比較變體時忽略 `spacer(ignore)` 那一列。改設定只需要改交件檔最後的 `FilterRouter(...)` 參數。

### 2. 放大 10 倍後可能要調的參數

- **`pq_m`（碼大小）**：small 的碼可以整份放進 L3，全量時 range 掃描受記憶體頻寬限制（中位數約 37 MB／query）。所以全量時碼越小相對越有利，pq96（48 B）可能勝過 pq128（64 B）；small 上低估了掃描成本。
- **`rerank` R**：small 上的精排深度從 25k 到 200k 列幾乎沒有成長，但全量的鄰居更密，可能需要更深。看 range／labels 的 vs exact：pq128 低於 0.999 時改 R=1024，pq96 至少要 R=1024。
- **`exact_below`**：全量從 3.2 GB 隨機取列的成本較高，最佳值可能在 512–4096 之間（`t-ex256`／`t-ex4k`）。
- **`chunk`**：4096 和 16384 差異很小（邊界多掃的列數對每個 list 的固定成本）。
- **順序效應**：small 上排第一個慢約 40%（L3 被 Exact 洗掉）；全量時碼本來就放不進快取，影響應該變小。

### 3. 其他

- `wiki/03-method-c.md` 和診斷報告 §5 建議的「HNSW + bitmap／post-filter」路線，實測 recall 不足。建議依 `partc/NOTES.md` 更新 wiki 03，並在 wiki 08 補一條發現：「Exact 之後 OpenBLAS spin 會拖慢查詢內平行」。
- WP9（C 引擎接入 `app/`）：`FilterRouter` 依賴 `ctx.X`、`ctx.payload.inverted/numeric`、`ctx.scores_rows`、`ctx.exact_topk`、`ctx.faiss_metric`。轉接時可以把 `DataStore` 包成這個介面。注意 `app` 的 filter 語法有 `v1_ts`（缺值 −1）和 `rows`，跟 harness 的語法不同。
- 沒有需要安裝的套件，也沒有修改自己範圍以外的檔案。`Dataset/arxiv_small/.cache/` 裡的 payload pickle 和 HNSW 快取是 harness 自己產生的。
