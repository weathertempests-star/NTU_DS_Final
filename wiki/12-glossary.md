# 12 名詞表

[← 回首頁](README.md)

| 名詞 | 英文 | 說明 |
|---|---|---|
| 帶篩選的近似最近鄰搜尋 | Filtered ANN | 在符合條件（filter）的資料中，找出與查詢向量最相似的 k 筆 |
| 篩選條件 | Filter／conditions | 例如 `labels = cs.CL`、時間範圍；本專案用 Qdrant 風格的 JSON |
| 選擇性 | Selectivity | 符合條件的筆數 ÷ 全部筆數；越低代表條件越嚴格 |
| 精確搜尋 | Exact search | 對所有符合條件的資料逐一算相似度；結果正確但較慢 |
| 後過濾 | Post-filtering | 先不加條件搜尋，再丟掉不符合條件的結果（Part II B） |
| HNSW | Hierarchical Navigable Small World | 圖結構的 ANN 索引；`M`、`efConstruction` 影響建置，`efSearch` 影響查詢 |
| Bitmap selector | `faiss.IDSelectorBitmap` | 讓 HNSW 只回傳 bitmap 中標記的 rows |
| 倒排列表 | Posting list | 某個值（例如某個類別）對應的所有 row ids |
| 召回率 | Recall@k | 回傳的 k 筆中，有多少在正確答案的 top-k 裡 |
| 篩選違規 | Filter violation | 回傳了不符合條件的結果；必須為 0 |
| v1 投稿日 | v1 date | `versions[0].created`，論文第一版投到 arXiv 的時間 |
| 實體 | Entity | 時間軸的主角：一個類別或一位作者 |
| 時間窗 | Time window | 時間軸上的一段（年、季、月） |
| 重心 | Centroid | 一組向量的平均，再 L2 normalize |
| 漂移 | Drift | 相鄰兩個時間窗重心的 cosine 距離 |
| 排列檢定 | Permutation test | 把兩組資料混合後隨機重分，估計「沒有差別」時的數值分布 |
| 轉向強度（倍數） | Topic shift index（ratio） | 實際漂移 ÷ 排列檢定的漂移平均；> 1 代表超過抽樣雜訊。會隨篇數變大，不同年份不能比大小 |
| 轉向程度 | Shift level | 依倍數與 p 值分三級：明顯轉向（≥ 3 且 p ≤ 0.01）、有變化（≥ 1.5 且 p ≤ 0.05）、平穩 |
| 扣雜訊差距 | Excess drift（obs − null） | 實際漂移減掉排列檢定的平均；D1 的備選指標 B，只當補充 |
| 轉變詞 | Shift terms | 相鄰兩年標題中，前一年（↓）與當年（↑）相對較常出現的詞；log-odds 加 informative Dirichlet prior |
| 用詞依據 | Text mode | 轉變詞只看標題（預設），或「標題＋摘要」：以標題詞為詞彙，只在摘要出現的詞以 0.5 計入 |
| 時期 | Era | 依明顯轉向的年份切出的區段（最多 4 段、每段 ≥ 2 年），各有 ≤ 2 個代表詞 |
| 轉變卡 | Shift card | AI 說明的結構化呈現：headline、舊重心、新重心、延續，每點附引用編號 |
| 引用資料覆蓋率 | OpenAlex coverage | 某類別已抓到 OpenAlex 資料（ok 或 not_found）的比例 |
| 百分位保護 | Percentile guard | 群組（v1 年 × first_label）覆蓋率 < 0.9 時不算被引百分位 |
| 即時補抓 | Enrich | 畫面上沒有 OpenAlex 資料的論文，當下用免費 DOI 端點查詢並寫入快取 |
| 代表作 | Representative works | 每個時間窗中，先依語意取 top-N，再依重要程度排序的論文 |
| 種子論文 | Seed paper | 使用者在時間軸上點選、作為縱向查詢起點的論文 |
| 縱向查詢 | Vertical query | 以種子論文為查詢向量，分別找「之前」與「之後」的相似論文 |
| 前人研究 | Prior work | 縱向查詢中 v1 早於種子的結果 |
| 後續發展 | Follow-up work | 縱向查詢中 v1 晚於種子的結果 |
| 被引百分位 | `citation_normalized_percentile` | OpenAlex 依類型、年份、子領域正規化的被引百分位（0–1） |
| OpenAlex 作者 ID | OpenAlex author ID | OpenAlex 經姓名消歧後的作者識別碼，例如 `A50…` |
| 推薦論文 | Recommendation | 以收藏的每篇論文各做一次 filtered ANN（排除已收藏的），再合併名次 |
| 名次合併 | Rank fusion（RRF） | 把多份排名合成一份；Reciprocal Rank Fusion 的分數是 Σ 1 ÷ (60 + 名次) |
| 救援碼 | Recovery code | 註冊時顯示一次的代碼，忘記密碼時用來重設 |
| 查詢檢視器 | Query inspector | 介面上顯示查詢向量來源、filter JSON、符合筆數與查詢時間的區塊 |
