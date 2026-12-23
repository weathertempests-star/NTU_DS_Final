# 02 Part II A／B：Ground truth 與 Baseline

[← 回首頁](README.md)

## 要做甚麼

| 項目 | 方法 | 用途 |
|---|---|---|
| A | Exact filtered top-k | Recall@k 的 ground truth |
| B | FAISS HNSW + post-filtering | 和 C 比較的 baseline |

兩者都已內建在 `Term_Project_Part_II_filtered_bench.py`（類別 `Exact`、`HNSWPostFilter`），**不要修改這個檔案**。

## 步驟

在 `Final/` 資料夾執行：

| 步驟 | 指令 | 目的 |
|---|---|---|
| 1 | `python Term_Project_Part_II_filtered_bench.py Dataset/arxiv --survey` | 列出 filter 形狀與 payload 欄位 |
| 2 | `python Term_Project_Part_II_filtered_bench.py Dataset/arxiv --check-filter 50` | 確認 fast filter 與 reference filter 一致 |
| 3 | `python Term_Project_Part_II_filtered_bench.py Dataset/arxiv --queries 1000 --threads 4` | 產生 A 與 B 的結果 |
| 4 | 另跑 `--offset 1000 --queries 1000` 等 | 檢查結果是否穩定（可選） |

- 預設 `--k 10`、`--metric cosine`、`--candidates 100`（B 的 candidate 數）。
- 每個 query 的結果寫到 `results_arxiv.csv`（檔名取資料夾名稱；可用 `--out` 指定）。
- **固定 `--threads`**，並在同一台電腦跑所有方法，時間才能比較。
- HNSW 第一次建置後 cache 成 `hnsw_cosine_M32_efc80_n2138591.faiss`，之後直接載入。

## 輸出怎麼讀

Summary 表每個方法一列：

| 欄位 | 意義 | 期望 |
|---|---|---|
| `recall@k` | 對照 `closest_ids` 的召回率 | 越高越好 |
| `vs exact` | 對照本機 exact 結果的召回率 | 越高越好 |
| `mean ms`／`p50 ms`／`p95 ms`／`QPS` | 查詢時間 | 越低越好 |
| `incompl` | 回傳不足 k 筆的比例 | 0 |
| `viol` | 回傳了不符合 filter 的 id 的數量 | **必須是 0** |
| `invalid`／`errors` | 無效 id、例外 | 0 |
| `build s` | build 時間 | 分開報告 |

第二張表依「符合條件的筆數」分組（0、1–1k、1k–10k、10k–100k、>100k），列出每組的 recall／mean ms。對應關係大致是：submitter 落在 1–1k、labels 多在 1k–100k、range 多在 >100k。

最後會印出 `Exact vs closest_ids agreement`。低於 0.99 時，要檢查 `--metric` 或跑 `--check-filter`。

## 計時規則

| 項目 | 是否計時 |
|---|---|
| query 向量的 normalize | 不計時 |
| `search()` 內的一切，**包含計算 filter** | 計時 |
| `build()` | 只計一次，分開報告 |

## B 的預期表現

B 只取 100 個 candidate 再過濾。若相似度與 filter 無關，100 個中符合條件的數量約為 100 × selectivity（以下是估計，以實測為準）：

| 類型 | 預期符合數 | B 的 Recall@10 |
|---|---|---|
| submitter | 約 0.002 | ❌ 接近 0 |
| labels | 約 0.5（中位數） | ❌ 大多很低 |
| range | 約 27（中位數） | ✅ 大多可以，窄範圍除外 |

這正好說明 C 為甚麼要依 filter 類型走不同路線（見 [03](03-method-c.md)）。

## 報告要放的證據

檔案都在 [reports/evidence](../reports/evidence/README.md)。

- [x] `--survey` 輸出截圖
- [x] `--check-filter` 通過的截圖
- [x] A、B、C 同一次執行的 Summary 表截圖（recall@k、mean／p50／p95 ms、viol）
- [x] 依符合筆數分組的 recall 與時間表截圖
- [x] 硬體與參數：CPU、RAM、`--threads`、HNSW `M`／`efConstruction`、`efSearch`、candidates
- [x] HNSW build 時間（第一次建置後會 cache）

## 實測結果（2026-12-10，NetDB-09，8 執行緒，1,000 題，k=10）

A、B、C 在同一次執行中測得；逐題結果在 `partc/results/abc_full_q1000.csv`，依 filter 類型的彙總在 `partc/results/abc_full_q1000_summary.txt`。

| 方法 | Recall@10 | 平均 ms | p95 ms | labels recall | submitter recall | 日期範圍 recall |
|---|---|---|---|---|---|---|
| A：Exact | 1.0000 | 43.3 | 181.7 | 1.0000 | 1.0000 | 1.0000 |
| B：HNSW post-filter（候選 100） | 0.3250 | 1.97 | 3.75 | 0.0550 | 0.0003 | 0.9367 |
| C：FilterRouter | 1.0000 | 1.22 | 4.24 | 1.0000 | 1.0000 | 1.0000 |

- B 有 69.4% 的題目回傳不足 k 筆：先取 100 個候選再過濾，窄條件下幾乎全被濾掉。
- 建置時間：payload index 39.1 秒、HNSW 196.5 秒（都有快取）。

## Windows 筆電的結果（2026-12-23，i7-13620H、32 GB、8 執行緒、k=10）

兩組各 1,000 題，沒有重疊。`viol`、`invalid`、`errors` 全為 0；Exact 與 `closest_ids` 一致率 1.0000。

| 題目 | 方法 | Recall@10 | 平均 ms | p95 ms | labels | submitter | 日期範圍 | 不足 k 筆 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1–1,000 | A：Exact | 1.0000 | 67.0 | 312.8 | 1.0000 | 1.0000 | 1.0000 | 0% |
| | B：HNSW post-filter | 0.3250 | 5.70 | 9.24 | 0.0550 | 0.0003 | 0.9367 | 69.4% |
| | C：FilterRouter | 0.9981 | 2.33 | 7.48 | 0.9953 | 1.0000 | 0.9991 | 0% |
| 1,001–2,000 | A：Exact | 1.0000 | 111.6 | 453.4 | 1.0000 | 1.0000 | 1.0000 | 0% |
| | B：HNSW post-filter | 0.3453 | 8.99 | 14.07 | 0.0466 | 0.0000 | 0.9283 | 67.0% |
| | C：FilterRouter | 0.9986 | 3.97 | 12.28 | 0.9956 | 1.0000 | 0.9997 | 0% |

- 兩組的毫秒不能互比：筆電持續負載後會降頻。各跑兩次，recall 完全相同，C 比 A 快 28–30 倍、比 B 快 2.3–2.4 倍，見 [證據說明](../reports/evidence/README.md)。
- 與 NetDB-09 的差別：那台的 faiss 有 AVX2，C 用 4-bit PQ，recall 1.0000；這台沒有，C 自動改用二元碼（[03](03-method-c.md)）。
- 參數：HNSW `M=32`、`efConstruction=80`、候選 100；C 為 `codec="auto"`、512 位元、精排 1,024 名。HNSW 從快取載入約 6 秒，第一次建置時間見上一節。

![依符合筆數分組](../reports/evidence/part2_by_selectivity.png)
