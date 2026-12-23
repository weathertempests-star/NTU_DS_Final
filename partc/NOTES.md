# Part II C 開發紀錄（WP-C）

> 2026-12-10｜只在 `Dataset/arxiv_small`（前 200,000 筆）上量測。`closest_ids` 是用全量資料算的，所以 small 上一律看 `vs exact` 欄。機器是共用的，load average 常在 20–30，毫秒數只能做相對比較。

## 最後的設計（`Term_Project_Part_II_my_method.py`）

| 層 | 做法 |
|---|---|
| filter | keyword：直接取 `ctx.payload.inverted[field][value]`。range：build 時穩定 argsort，查詢兩次 `searchsorted` 得 `[lo, hi)`，rows = `perm[lo:hi]`。其他形狀退回 `payload.mask` + `exact_topk`。 |
| 小集合 | 符合筆數 ≤ `exact_below`（1024）：取原始向量精確算。 |
| labels | 每個類別一個 IVF list（4-bit PQ fast-scan，`pq_m=128`，每筆 64 bytes），`search_preassigned` 掃整個 list。 |
| range | 向量依時間排序後每 4,096 筆一個 list，存的 id 是時間位置；range = 連續 lists，兩端不完整時加 `IDSelectorRange(lo, hi)`。 |
| 精排 | 粗排前 `rerank`（512）名用 `ctx.X` 精確重算，依（分數降冪、row 升冪）取 top-k。k 很大時候選深度 = max(R, 2k + R/2)。 |
| 保險 | build 後自我測試；faiss 版本缺功能時自動改用「快速 filter + 精確計算」。 |

## 量測摘要（small，1,000 queries，`--threads 8`）

交件檔單獨跑（`results/final_small.csv`）：

| 方法 | vs exact | mean ms | p95 ms | labels ms | submitter ms | range ms | build s |
|---|---:|---:|---:|---:|---:|---:|---:|
| Exact | 1.0000 | 3.228 | 12.42 | 0.559 | 0.095 | 9.196 | 0 |
| B：HNSW post-filter | 0.3278 | 0.468 | 0.69 | 0.416 | 0.392 | 0.599 | 0.2 |
| **FilterRouter** | **0.9999** | **0.180** | 0.52 | 0.107 | 0.012 | 0.428 | 0.7 |

violations、invalid、errors、incomplete 全為 0。唯一沒對上的是 query 55：兩個完全相同的向量（row 114895、150609）同分落在第 10 名邊界，Exact 的 float32 BLAS 依列位置差 1 ulp 決定順序，無法對齊（WP2 也記錄了同一現象）。

## 走過的路（依時間）

1. **時間序 SQ8 IVF + 查詢內 OpenMP 平行（`parallel_mode=1`）**：單獨量 0.085 ms，放進 harness 變成 11.6 ms（range 29 ms）。原因是 harness 每個 query 先跑 Exact，OpenBLAS 的執行緒跑完大型 sgemv 後還在 spin，此時 OpenMP barrier 會被搶 CPU。`partc/profile_paths.py --interleave-exact` 重現：threads=2 時 3.8 ms、threads=4 時 13 ms。**結論：查詢內一律單執行緒。**
2. **k-means 分群 IVF-SQ8 + `IDSelectorRange(assume_sorted=True)`**：每個 list 內的 id（時間位置）遞增時，faiss 會在 list 內二分搜尋出 `[lo, hi)`，只掃那一段（`scratchpad` 實測：4k 筆的窄區間從 0.58 ms 降到 0.05 ms）。但分群剪枝的 recall 不夠：range 探測 48 群（共 1024）時 vs exact 0.94，96 群 0.965；labels 在類別內探測 24 群只有 0.955。
3. **各路線比較**（`analyze_range_paths.py`，671 個 range query，符合筆數中位數 38k）：

   | 路線 | recall | mean ms |
   |---|---:|---:|
   | 分群 IVF 探測 256/1024 群 | 0.988 | 0.29 |
   | 全掃 SQ8 | 1.000 | 0.87 |
   | HNSW + selector，ef=512 | 0.988 | 1.12 |
   | HNSW post-filter，ef=512 | 0.967 | 1.12 |
   | HNSW ef=128 + IVF 64 群的聯集 | 0.986 | 0.54 |

   這份 MiniLM embedding 的鄰居很不集中，ANN 要到 0.99 以上很貴。
4. **壓縮碼全掃**：每個 filter 值的向量放在連續的 lists，全掃壓縮碼不會漏，誤差只來自壓縮。單執行緒掃描速度（`bench_codec_speed.py`，200k 列、碼在 L3 內）：

   | 碼 | bytes／列 | ns／列（R=256–1024） |
   |---|---:|---:|
   | PQ64x4 fast-scan | 32 | 1.0–1.4 |
   | PQ96x4 fast-scan | 48 | 1.4–1.8 |
   | PQ128x4 fast-scan | 64 | 1.8–2.2 |
   | PQ192x4 fast-scan | 96 | 3.2–3.7 |
   | SQ8 | 384 | 22–29 |

   注意：`IndexIVFPQFastScan` 不能直接 `add_core`（碼沒有正確打包，結果是亂的）。要先建 `IndexIVFPQ`（`by_residual=False`）、`add_core`，再用 `IndexIVFPQFastScan(ivfpq)` 轉換。fast-scan 支援 `params.sel`，但不會利用 `assume_sorted` 跳過，所以 range 用「時間連續的 lists」而不是分群 lists。
5. **精排深度**（`analyze_rerank_depth.py`、`analyze_depth_scaling.py`：精確 top-10 在粗排中最深的名次）：

   | 碼 | labels 最深 | range 最深 | 隨符合筆數 25k→200k |
   |---|---:|---:|---|
   | PQ96 | 744 | 583 | max 361→572（p99 161→337） |
   | PQ128 | 349 | 161 | max 94→182（p99 76→121） |
   | PQ192 | — | — | max 53→58 |
   | SQ8 | 10 | 13 | — |

   最深的幾個都是「第 10 名分數很低（0.15–0.2）」的 query：分數擠在一起，fast-scan 的 8-bit LUT 量化分不開。深度幾乎不隨筆數成長，所以預設 R=512（PQ128）。
6. **順序效應**：同一設定排在 Exact／B 之後第一個時，比排後面的慢約 40%（0.185 vs 0.128 ms）。原因主要是 Exact 掃過幾百 MB 把 L3 洗掉（small 上 PQ 碼原本可整份放進 L3）。交件時我們一定排第一個，所以 small 上的實際數字是 0.18 ms 左右。`variants.py` 第一個放 `spacer(ignore)` 吸收這個效應，比較變體時忽略它。全量資料的碼本來就放不進快取，這個效應會變小。

## 全量資料（2,138,591 筆）推估

- 主 agent 的 A/B（`results/ab_full_q1000.csv`）：Exact 平均 50.2 ms（range 137.7 ms），B 2.52 ms、recall 0.325。
- 本方法：range 中位數 575k 列 × 64 bytes ≈ 37 MB／query，屬記憶體頻寬瓶頸，預估 2–3 ms；labels 中位數 11k 列約 0.1 ms，最大 167k 列約 0.6 ms；精排 512 列（從 3.2 GB 的 `ctx.X` 隨機取）約 0.1–0.3 ms。整體預估平均約 1 ms，recall ≈ 0.999 以上。
- 記憶體：PQ128 常駐約 0.45 GB（labels 3.58M × 72 bytes ≈ 0.26 GB、時間 2.14M × 72 bytes ≈ 0.15 GB、perm 與排序值 34 MB）；build 尖峰另加約 1 GB。不需要 HNSW。
- build：PQ 訓練兩次（20 萬筆樣本）、編碼約 570 萬筆，預估 30–90 秒。

## 檔案

| 檔案 | 用途 |
|---|---|
| `../Term_Project_Part_II_my_method.py` | 交件檔，`METHODS` 只有一個實例 |
| `variants.py` | 可調變體；`PARTC_VARIANTS=前綴,...` 挑選 |
| `check_filter.py` | 快速 filter 與 `payload.eligible` 逐筆比對（500 個真實條件 + 約 800 個邊界案例） |
| `test_edge_cases.py` | k ≤ 0、k = 1／100／700、空集合、未知值、退回路線、degraded 路線 |
| `summarize.py` | 依 filter 類型彙整 harness 的 CSV |
| `profile_paths.py` | 各路線時間；`--interleave-exact` 模擬 harness 的干擾 |
| `profile_range_breakdown.py` | range 時間拆成 plan／掃描／精排 |
| `analyze_*.py`、`bench_*.py` | 上面各節的分析 |
| `results/*.csv` | 各次 harness 輸出（`ab_full_q1000.csv` 是主 agent 的，不是本工作包產生的） |

## 沒有 AVX2 的 faiss：二元碼（2026-12-23，Windows，i7-13620H）

- 問題：pip 的 Windows `faiss-cpu 1.16.1` 是 generic 版本，4-bit PQ fast-scan 每列約 230 ns（Linux／AVX2 是 2–4 ns），原本的設定平均 40.9 ms。
- 做法：`codec="auto"`。build 時在同一批碼上各試掃一次，選較快的：
  - `pq`：原本的 PQ128 fast-scan，取前 512 名精排。
  - `bin`：(x − 平均) 經隨機正交投影到 512 維後取正負號（每筆 64 bytes），用 `faiss.knn_hamming` 取前 1,024 名精排。這台機器約 16 ns／列。
- 兩種碼掃的都是**全部**符合的列，誤差只來自壓縮。
- 全量變體（`reports/evidence/part2_variants_q0-999.txt`，同一次執行；那次整台機器比較慢，毫秒只能互相比較）：

| 變體（二元碼位元數、精排名次） | Recall@10 | 平均 ms | 1k–10k | 10k–100k | >100k |
|---|---:|---:|---:|---:|---:|
| bin256、R=2048 | 0.9910 | 3.85 | 0.992 | 0.969 | 0.992 |
| bin512、R=512 | 0.9942 | 3.41 | 0.987 | 0.983 | 0.996 |
| **bin512、R=1024（交件設定）** | **0.9981** | **4.23** | 0.997 | 0.993 | 0.999 |
| bin512、R=2048 | 0.9992 | 4.88 | 1.000 | 0.996 | 0.999 |
| bin768、R=1024 | 0.9991 | 6.00 | 1.000 | 0.998 | 0.999 |

- R 從 1,024 加到 2,048：recall +0.0011，時間 +15%，中位數 1.6 → 2.6 ms。評分 recall 與時間各半，維持 1,024。
- 損失集中在 1k–100k 筆的 labels；小於 1,024 筆一律精確。
