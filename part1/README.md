# Part I：WANDS 帶條件的商品搜尋

[Term_Project_Part_I_WANDS.ipynb](Term_Project_Part_I_WANDS.ipynb) 由老師的 `Term_Project_Part_I_template_code.ipynb` 完成，內含全部執行輸出。

- 資料：WANDS，42,994 件商品、480 個 query。編碼器 `all-MiniLM-L6-v2`，文字為「商品名稱. 商品描述」。
- 條件：`product_class == query_class`；另測加上 `average_rating >= 4.5`。
- 12 個 query 沒有任何符合的商品（6 個沒有 query_class、6 個類別底下沒有商品），平均 recall 不計入，其餘指標計入。

## 結果（480 個 query，k = 10）

量測機器：i7-13620H、32 GB RAM、Windows 11、faiss-cpu 1.16.1（2 執行緒）。時間包含計算條件與搜尋，不含編碼與建索引。

| 部分 | 方法 | Recall@10 | 平均 ms | p95 ms | 違反條件 | 不足 k 筆 |
|---|---|---:|---:|---:|---:|---:|
| I-A | Exact（先過濾再全部計分） | 1.0000 | 1.455 | 2.442 | 0 | 0% |
| I-B | FAISS IVF 取 100 個候選再過濾（nlist 128、nprobe 16） | 0.8896 | 3.845 | 5.196 | 0 | 14.4% |
| I-C | **Category IVF（自己的方法）** | **1.0000** | **0.198** | 0.307 | 0 | 0% |
| 對照 | IVF + IDSelector | 0.9395 | 1.559 | 2.470 | 0 | 4.4% |
| 對照 | HNSW + IDSelector（efSearch 100） | 0.9462 | 2.162 | 3.131 | 0 | 2.7% |

加上評分 ≥ 4.5：I-B 降到 0.8530，I-C 維持 1.0000、0.131 ms。

## I-C 的做法

建索引時把向量依（類別，評分由高到低）排序。查詢時，一個類別是連續的一段，評分門檻是這一段的前綴（二分搜尋），直接對這一段做矩陣乘向量後取前 k。

- 符合條件的商品全部計分，所以 recall 是 1。
- 比 Exact 快約 7 倍，因為不必在 42,994 列上比對類別字串，也不必把分散的列收集起來。
- 代價：多一份排序過的向量（66.7 MB），而且只支援「類別＋評分門檻」這種條件。
- 建索引 0.12 秒（IVF 0.91 秒、HNSW 13.5 秒）。

I-B 的問題是候選不夠：把候選加到 3,000、nprobe 加到 128，recall 才到 0.995，時間也增加到 27 ms（見 `part1_recall_latency.png`）。

**同分處理：** 重複上架的商品向量相同，內積會因位置不同而有約 1e-7 的捨入差，所以所有方法的分數都先取到小數第 6 位，同分時 id 小的在前。

## 重跑

```bash
git clone --depth 1 https://github.com/wayfair/WANDS.git Dataset/WANDS   # 沒有時 notebook 會自己下載
pip install faiss-cpu sentence-transformers pandas matplotlib jupyter
jupyter nbconvert --to notebook --execute --inplace part1/Term_Project_Part_I_WANDS.ipynb
```

第一次要編碼全部商品，CPU 約 30 分鐘，之後讀 `Dataset/WANDS/dataset/product_vectors_period_demo.npy`。

| 輸出 | 內容 |
|---|---|
| `part1_benchmark.csv` | 480 個 query × 5 個方法的逐題結果 |
| `part1_benchmark_rating45.csv` | 加上評分 ≥ 4.5 的逐題結果 |
| `part1_sweep.csv`、`part1_recall_latency.png` | 改變 nprobe 與候選數的 recall–時間 |
