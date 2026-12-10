# WP4 縱向查詢服務：報告

狀態：已實作，小型資料的單元測試與全量資料的驗收檢查都已通過（主 agent 尚未重跑）。

## 做了什麼

- `app/backend/services/vertical.py`：`vertical(seed_row, scope="all", scope_value=None, k=10, candidates=30, engine="exact", store=None)`
  - 查詢向量是種子的向量 `store.X[seed]`。filter：前人研究 `{"and":[{"v1_ts":{"range":{"lt":t0}}}, (labels)]}`，後續發展用 `gt`。和種子同一秒投稿的論文兩欄都排除。
  - 範圍 `category`：類別取 `scope_value`，沒給就用種子的 first label。類別不存在、或種子沒有 label 時 raise ValueError。
  - 去重：依分數順序逐筆檢查，移除以下幾種：種子本身、正規化標題（轉小寫、只留英數字）和種子相同、arXiv id 和種子或已收錄的結果重複、和種子或已收錄的結果對應到同一個 OpenAlex work。OpenAlex work 的判斷用 `get_work`，延遲 import，模組或資料表不可用時跳過這項，不丟例外。
  - 補抓：去重後不足 k 筆、而且符合條件的列還沒看完時，候選數加倍再查，上限 400。初始候選數 = `max(candidates, k)`。
  - 每筆結果附 `similarity`、`importance`（`store.papers` 已附）、`evidence`（`citation_evidence`，沒有資料時為 null）。結果列表不含 abstract，種子含 abstract。
  - `check_result_invariants(store, out)`：檢查時間、範圍、去重、排序是否違規。測試會用，WP8 評估也可以用。
- `app/backend/api/vertical.py`：`POST /vertical`，pydantic 驗證（`k` 1–100，`candidates` 1–400，`scope` ∈ all|category）。row 超出範圍回 404，其他參數錯誤回 422。
- `app/backend/tests/test_vertical.py`：20 個測試。

### 回傳比契約多出的欄位（都是新增，沒有改動原有欄位）

- 頂層：`scope: {"scope","category"}`、`total_ms`。
- 每欄：`dropped: [{"row","reason"}]`，reason ∈ `seed|same_title_as_seed|duplicate_arxiv_id|same_openalex_work`；`exhausted: bool`，表示符合條件的列都看過了，不足 k 筆是資料本身不夠（對應 wiki/04 §6「前人研究不足 k 筆並標示」）。
- QueryInfo：`k` 是最後一回合送給引擎的 k（候選數）；另有 `requested_k`、`rounds`；`latency_ms` 是各回合引擎時間的總和；`vector` = `"seed row N"`；`source` = `"live"`。
- request body 可以多帶 `engine`（預設 `"exact"`），讓 WP9 之後可以切到 `planner`。

## 測試

```
.venv/bin/python -m pytest app/backend/tests/test_vertical.py -q   →  20 passed in 2.7s
```

測試內容：
- 基本格式與 QueryInfo（filter 原樣回傳、eligible 和暴力計數相同、前 10 名和暴力 top-k 相同）。
- 時間邊界。小型資料中真實存在的同秒列；合成種子把最近鄰的 v1_ts 分別設成 t0、t0−1、t0+1，預期結果依序是兩欄都沒有、前人研究第 1 名、後續發展第 1 名。另測最早的種子（前人研究為空、exhausted）和只有 3 篇早於種子的情況。
- 去重：同名標題（大小寫、標點不同）、重複 arXiv id（和前面的結果、和種子）、同一個 OpenAlex work（在暫存 SQLite 建表），並檢查引用證據的值。也測了 OpenAlex 不可用的情況。
- 補抓：10 → 20 → 40 三回合；上限（monkeypatch 成 8）。
- 範圍：預設 first label、指定 `scope_value`、`scope=all` 時忽略 `scope_value`、不合法輸入。
- 性質測試：200 個隨機種子，範圍、k、candidates 都隨機，違規數為 0。不足 k 筆時一定是 exhausted 或已達上限。
- API：自建 FastAPI app 只掛這個 router，驗證 200、404、422。

## 全量資料驗證（`flock app/data_cache/.realdata.lock`，執行 1 次，載入 1.7 秒）

- GAN（row 531544，2014-06-10）
  - 前人研究第 1 名是 **Layer-wise learning of deep generative models**（1212.1524，sim 0.718）。**PASS**
  - 後續發展被去重的一筆是 row 1613529「Generative Adversarial Networks」（同名），後續發展結果中沒有同名論文。**PASS**
  - 兩欄違規 0；總時間 270 ms（前人研究 158 ms、後續發展 76 ms）。
- word2vec（row 400371，2013-01-16，範圍 all）
  - 前人研究 top-5：From Frequency to Meaning: Vector Space Models of Semantics；Estimating the Lengths of Memory Words；Two Step CCA: A new spectral method for estimating vector models of words；Efficient Solution of Language Equations Using Partitioned Representations；The weighted words collector。
  - 後續發展 top-5：Non-distributional Word Vector Representations；Efficient Non-parametric Estimation of Multiple Embeddings per Word in Vector Space；Word Representations via Gaussian Embedding；Correlation-based Intrinsic Evaluation of Word Vector Representations；Sparse Overcomplete Word Vector Representations。
  - 改用範圍 category（cs.CL）時，前人研究的雜訊（Memory Words、weighted words collector、Language Equations）消失，第 3 名換成 A Fast and Simple Algorithm for Training Neural Probabilistic Language Models，第 8 名是 Natural Language Processing (almost) from Scratch。後續發展的結果和範圍 all 相同。
  - 這次驗證時，OpenAlex 表裡上述結果都還沒有資料，所以 importance 和 evidence 全是 null。

完整輸出：`/tmp/claude-1000/-home-weita-chen-Desktop-NTU-DS-Final/2925291a-7abf-4e28-97db-ce37acdd0187/scratchpad/fullcheck.log`（暫存，可能被清掉）。

## 已知問題

- 標題去重只和種子比，結果之間同名但 arXiv id 不同、又沒有 OpenAlex 資料的兩篇都會保留，這是依規格。
- `get_work` 每呼叫一次就開一個 SQLite 連線。一般每欄只檢查約 10–15 筆，影響不大；候選很多時可能多出數十毫秒（見下）。
- word2vec 在範圍 all 時，前人研究有字面相似的雜訊，demo 時建議切到同類別，或用 WP6 的關係標籤（`lexical_only`）。

## 需要主 agent 處理

1. 把上面「多出的欄位」和 request 的 `engine` 欄位補進 `docs/contracts/part-d.md`，前端 WP7 才能顯示 `dropped`、`exhausted`。
2. 建議 WP5 提供批次版 `work_ids(rows) -> {row: openalex_id}`，取代逐筆 `get_work`。
3. demo 前確認 GAN 與 word2vec 種子附近的 OpenAlex 資料已抓好，evidence 和 importance 才會有值。
