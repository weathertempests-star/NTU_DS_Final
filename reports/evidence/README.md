# 執行證據（2026-12-23）

報告要用的執行輸出、逐題結果與圖。機器：i7-13620H、32 GB RAM、Windows 11、faiss-cpu 1.16.1（generic，沒有 AVX2）。

| 檔案 | 內容 |
|---|---|
| `part1_execution.txt`、`.png` | Part I notebook 的執行輸出：環境、建索引、正確性檢查、結果表（第一張為類別條件，第二張加評分 ≥ 4.5） |
| `part2_survey.*`、`part2_check_filter.*` | `--survey` 與 `--check-filter 50` 的輸出 |
| `part2_abc_q0-999.*` | A、B、C，第 1–1,000 題；`.csv` 為逐題結果 |
| `part2_abc_q1000-1999.*` | A、B、C，第 1,001–2,000 題 |
| `part2_abc_*_run2.*` | 同樣兩組再跑一次 |
| `part2_variants_q0-999.*` | C 的壓縮碼位元數與精排名次變體 |
| `part2_d_eval.txt` | D 的 E1–E3 |
| `part2_d_recommend.txt` | D 的 E8（推薦論文），以及整批與逐一查詢的時間（12/24） |
| `part2_recall_latency.png`、`part2_by_selectivity.png` | 圖，由上面的 CSV 產生 |

`*.png` 的文字圖由 `python reports/evidence/make_figures.py` 從 `.txt` 產生，只略過中間的進度列。

## 讀時間時要注意

這台筆電持續負載一段時間後會降頻，四次執行的絕對時間差到約 2 倍，recall 則完全相同。**只有同一次執行裡的方法可以互相比較**；倍數穩定：

| 執行 | A 平均 ms | B 平均 ms | C 平均 ms | C 比 A 快 | C 比 B 快 | 狀況 |
|---|---:|---:|---:|---:|---:|---|
| q0–999 | 67.0 | 5.70 | 2.33 | 28.8× | 2.4× | 安靜 |
| q1000–1999 | 111.6 | 8.99 | 3.97 | 28.1× | 2.3× | 同時在編譯前端 |
| q0–999 run2 | 127.5 | 10.40 | 4.47 | 28.5× | 2.3× | 安靜，CPU 已降頻 |
| q1000–1999 run2 | 137.8 | 10.45 | 4.64 | 29.7× | 2.3× | 安靜，CPU 已降頻 |

## 重跑

```bash
python Term_Project_Part_II_filtered_bench.py Dataset/arxiv --survey
python Term_Project_Part_II_filtered_bench.py Dataset/arxiv --check-filter 50
python Term_Project_Part_II_filtered_bench.py Dataset/arxiv --queries 1000 --threads 8 --plugin Term_Project_Part_II_my_method.py
python Term_Project_Part_II_filtered_bench.py Dataset/arxiv --queries 1000 --offset 1000 --threads 8 --plugin Term_Project_Part_II_my_method.py
python -m app.backend.scripts.eval_app
python -m app.backend.scripts.eval_recommend
python reports/evidence/make_figures.py
```
