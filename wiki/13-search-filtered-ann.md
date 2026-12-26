# 13 文字搜尋與 filtered ANN

[← 回首頁](README.md)

> 2026-12-14 新增。程式：`app/backend/engine/lexical.py`、`engine/router.py`、`services/search.py`、`api/search.py`、
> 前端 `views/Search.vue` 與首頁的論文建議。

## 1. 問題

原本的「搜尋」只有首頁的類別篩選：前端對 176 個類別代碼與名稱做子字串比對（`includes`）。

- 打錯一個字（`trasformer`、`cs.CLL`）就找不到任何東西。
- 不能用論文標題的詞找論文；種子只能從「類別 → 年份 → 代表論文」一路點進去。
- `/llm/parse-query` 會解析出 `query_text`，但前端把它丟掉，只用類別與年份。
- 向量只來自「某篇論文自己的向量」或「某年的重心」，從來不來自文字。

## 2. 做法：兩段式搜尋 ＋ 融合

```
文字 ──► 斷詞 ──► 每個詞展開成變體（拼錯容錯、前綴補全）
                         │
類別、年份 ──► filter ──► eligible rows（pre-filter）
                         │
        ┌────────────────┴────────────────┐
        ▼                                 ▼
  標題詞比對（BM25，只在 eligible 內）     查詢向量 → filtered ANN（engine="router"）
        │                                 │
        └──────► Reciprocal Rank Fusion ◄─┘ ──► 前 k 篇（一定符合 filter）
```

### 2.1 標題詞索引（`engine/lexical.py`）

- 建置：`python -m app.backend.scripts.build_title_index`，掃一次 `payloads.jsonl` 的標題（全量 66 秒）。
  斷詞沿用 `terms.clean_title`（去 LaTeX、重音、轉小寫），再切英數字片段、去英文虛詞、做輕量複數還原
  （networks → network）。
- 格式與 labels 相同：詞 → 遞增 row ids 的 CSR posting list。全量 189,689 個詞、16,234,457 筆 posting，約 74 MB。
- 模糊比對：另存「字元 trigram → 詞」的 CSR（trigram 取自 `$詞$`，字元只有 37 種，直接編成整數）。
  查詢詞先用 trigram 召回候選，再用 Damerau–Levenshtein（相鄰對調算 1 次）確認距離：4–7 字 ≤ 1、8 字以上 ≤ 2。

| 情況 | 處理 |
|---|---|
| 詞表沒有這個詞 | 距離內的詞都當變體；排序 `log(1+df) − 2 × 距離`，最佳者回報為「已更正」 |
| 有，但 df < 20 | 只收 df ≥ 50 × 原詞 df 的變體（例：df 2 的 `trasformer` 旁有上萬篇的 `transformer`）；正確的罕見詞（`generative`）不會被改掉 |
| 常見詞 | 不展開 |
| 最後一個詞、輸入還沒結束 | 前綴補全（`netw` → network），優先於拼錯更正（不會把 `netw` 改成 `net`） |
| 太罕見的變體 | df 不到最佳變體 1% 的不收（多半也是拼錯） |

- 評分：BM25（標題的 tf 幾乎都是 1，只剩 IDF 與長度正規化）。同一個查詢詞只用一個 IDF（代表詞的），
  變體依相似度打折（距離 1：0.85、距離 2：0.7、前綴：0.8），所以罕見的拼錯變體不會因為 IDF 高而排到前面。
- filter：posting 先與 eligible rows 求交集，結果一定符合 filter。

全量實例（無 filter）：

| 查詢 | 更正 | 第一名 |
|---|---|---|
| `atention is all you need` | atention → attention | Attention Is All You Need |
| `trasformer languag model` | trasformer → transformer、languag → language | Language Models with Transformers |
| `convolutonal nueral network` | → convolutional、→ neural | Convexified Convolutional Neural Networks |
| `graph neural netw` | （前綴補全 network） | Network In Graph Neural Network |

### 2.2 查詢向量（`services/embed.py`、`services/search.py`）

資料的向量是 all-MiniLM-L6-v2 對標題的 embedding。

- 有裝 `sentence-transformers`（選用）：直接用同一個模型編碼查詢文字。12/23 起先套用拼字更正再編碼：原本編碼的是原始輸入，「atention」因此把 Graph Attention Networks 排到 *Attention Is All You Need* 前面。
- 沒裝（預設）：**錨點質心**。取全資料的詞比對前 20 篇，向量依分數加權平均後正規化（pseudo-relevance feedback）。
  錨點不受 filter 限制：它代表文字的語意，filter 只限制要找的論文。
  所以「在 cs.CV 2015–2017 找 attention」會用全資料的 attention 論文定出方向，再在 cs.CV 那幾年裡找最接近的論文。

### 2.3 filtered ANN（`engine/router.py`，引擎名稱 `router`）

ExactEngine 的成本是把符合的列的 float32 向量全部讀一遍（每列 1.5 KB）。在這台機器上，矩陣乘的記憶體頻寬約 11 GB/s，
多執行緒分塊也沒有更快（頻寬已滿），唯一的槓桿是少讀位元組。

1. **pre-filter**：`eligible_rows` 算出符合的列（與 ExactEngine 共用，結果一定符合 filter，沒有 post-filter 的 recall 損失）。
2. **路由**：符合筆數 ≤ max(8192, 4 × R) → 精確計算（recall = 1）。精排 R 列有固定成本，符合的列不夠多時壓縮路線省不到時間。
3. **壓縮掃描**：Z = X · P，P 是 384 → 96 維的 PCA 主成分（20 萬筆樣本的共變異矩陣特徵分解，保留 68.2% 變異）。
   讀取量是原本的 1/4。符合的列夠密就對連續區塊做矩陣乘（切片不複製），否則只取符合的列；取壓縮分數前 R = max(4096, 40k) 名。
4. **精排**：候選用原始 float32 向量重算（`exact._block_topk`：BLAS 粗算，只把邊界附近的列用 float64 重算），分數與同分規則和 ExactEngine 完全相同。

**同一個 filter 查多個向量（`search_many`，12/24）：** 推薦論文要用最多 12 篇收藏各查一次，filter 都相同。符合的列只算一次，壓縮向量也只掃一遍（各查詢共用同一次記憶體讀取，那是主要成本），之後各自精排，路線與結果和逐一呼叫 `search` 完全相同。量測見 §3。

索引（P 與 Z，全量約 820 MB）在第一次查詢時於背景執行緒建立（全量單獨跑約 3 秒；伺服器剛啟動、與其他請求同時進行時實測 21 秒），建好前查詢走精確路線
（`engine` 欄位寫 `router/exact (building)`）。`SearchResult.engine` 寫出實際路線：`router/exact`、`router/pca96`。

**為什麼不用 Part C 的 FilterRouter**：它的 4-bit PQ fast-scan 依賴 faiss 的 AVX2 版本。pip 在 Windows 上的
faiss-cpu 1.16.1 只有 generic 版本（`faiss.get_compile_options()` 為空），fast-scan 每列約 200 ns，
全量掃一次要約 400 ms，比精確計算還慢。PCA 投影只用 numpy／BLAS，每台機器的行為一致。

### 2.4 融合

Reciprocal Rank Fusion：`score = Σ 1 / (60 + rank)`，兩份清單（詞比對前 200、向量前 200）。
兩邊都出現的論文排前面；只出現在向量清單的論文（標題用詞不同但語意相近）也會進入結果。
每筆結果附 `lexical_rank`、`vector_rank`、`similarity`，前端寫成「標題詞比對第 n 名・向量相似第 m 名」。

### 2.5 被引數先驗與標題完全相符（12/15 加入）

只打一個常見詞時（`attention`），有 5,024 篇標題含這個詞，BM25 只看詞與標題長度，上千篇同分；
原本的前幾名是「Area Attention」「On the Regularity of Attention」這類短標題，Attention Is All You Need 不在前面。

- 先驗：`prior = min(1, log(1 + 被引數) / log(1 + 10000))`，被引數來自 OpenAlex（`openalex/store.citation_counts()`，
  與重要程度徽章共用同一份快照，不另外掃 SQLite）。
- 詞比對分數 × (1 + 0.3·prior)：主要排開同分；融合分數 × (1 + 0.5·prior)。
- 標題完全相符：查詢（套用拼字更正後）至少 3 個詞、且與某篇標題逐字相同（忽略大小寫與標點）時排第一，
  否則「Not All Attention Is All You Need」會被更有名的 Attention Is All You Need 壓下去。結果附 `exact_title`。
- 沒有 OpenAlex 資料時略過先驗（`query.citation_prior = false`），行為與原本相同。

| 查詢 | 原本第一名 | 加入先驗後第一名 |
|---|---|---|
| attention／atention | On the Regularity of Attention（被引 18） | Attention Is All You Need（131,663） |
| transformer | Transformer++（4） | A Survey of Transformers（2,260） |
| diffusion model | Random Diffusion Model（7） | Denoising Diffusion Probabilistic Models（21,508） |
| graph neural network | Network In Graph Neural Network（28） | A Comprehensive Survey on Graph Neural Networks（16,372） |
| not all attention is all you need | Not All Attention Is All You Need | 同左（標題完全相符） |

## 3. 量測（全量 2,138,591 篇）

`python -m app.backend.scripts.bench_router`：60 個隨機資料列當查詢，兩個引擎輪流跑同一個查詢，
recall = |router ∩ exact| / |exact|。延遲含 filter 計算，取中位數。

| filter | 符合筆數 | k | 路線 | recall@k | router 中位數 ms | exact 中位數 ms | 加速 |
|---|---:|---:|---|---:|---:|---:|---:|
| 無 filter | 2,138,591 | 10 | router/pca96 | 1.0000 | 122.4 | 296.9 | 2.4× |
| 無 filter | 2,138,591 | 100 | router/pca96 | 0.9905 | 128.8 | 305.2 | 2.4× |
| 類別 hep-ph | 167,267 | 10 | router/pca96 | 1.0000 | 59.9 | 190.6 | 3.2× |
| 類別 hep-ph | 167,267 | 100 | router/pca96 | 0.9995 | 57.5 | 187.5 | 3.3× |
| 類別 cs.CL | 38,147 | 10 | router/pca96 | 1.0000 | 18.2 | 41.2 | 2.3× |
| 類別 cs.CL | 38,147 | 100 | router/pca96 | 0.9975 | 19.0 | 41.7 | 2.2× |
| 時間 ≥ 2015 | 1,137,288 | 10 | router/pca96 | 0.9967 | 90.7 | 174.3 | 1.9× |
| 時間 ≥ 2015 | 1,137,288 | 100 | router/pca96 | 0.9937 | 107.6 | 185.4 | 1.7× |
| cs.LG ∧ 2015–2017 | 11,310 | 10 | router/exact | 1.0000 | 14.7 | 14.4 | 1.0× |
| cs.LG ∧ 2015–2017 | 11,310 | 100 | router/exact | 1.0000 | 16.1 | 15.7 | 1.0× |

- 寬的 filter（≥ 3.8 萬篇）快 1.7–3.3 倍；recall@10 ≥ 0.996、recall@100 ≥ 0.99。
- 窄的 filter（cs.LG ∧ 2015–2017，1.1 萬篇）走精確路線，與 exact 一樣快、recall = 1。
- 絕對延遲受機器狀態影響大（同一設定不同次可差 2 倍），倍數穩定。
- 縱向查詢、代表論文等既有端點的預設引擎仍是 `exact`（recall = 1，demo 結果不變）；需要時可在 request 帶 `"engine": "router"`。

整批與逐一查詢（`python -m app.backend.scripts.eval_recommend --groups 0`；k = 30，各 20 次取中位數，2026-12-24）：

| filter（都另外排除收藏的論文） | 符合筆數 | 查詢數 | 逐一 ms | 整批 ms | 加速 | 結果相同 |
|---|---:|---:|---:|---:|---:|---|
| 全 arXiv | 2,138,590 | 1 | 173 | 186 | 0.9× | 是 |
| 全 arXiv | 2,138,585 | 6 | 1096 | 344 | 3.2× | 是 |
| 全 arXiv | 2,138,579 | 12 | 2083 | 485 | 4.3× | 是 |
| 類別 cs.CL | 38,146 | 1 | 21 | 20 | 1.0× | 是 |
| 類別 cs.CL | 38,141 | 6 | 121 | 74 | 1.6× | 是 |
| 類別 cs.CL | 38,135 | 12 | 249 | 103 | 2.4× | 是 |
| 2020 年以後 | 498,643 | 1 | 65 | 65 | 1.0× | 是 |
| 2020 年以後 | 498,643 | 6 | 354 | 134 | 2.6× | 是 |
| 2020 年以後 | 498,641 | 12 | 716 | 192 | 3.7× | 是 |

文字搜尋整體延遲（無 filter）：詞比對 5–50 ms、錨點質心 < 1 ms、filtered ANN 見上表；整體約 0.07–0.3 秒。

冷啟動：後端啟動時在背景預熱（`main.py` 的 lifespan；`APP_PREWARM=0` 關閉）——載入資料、標題索引、
OpenAlex 快照，並開始建 router 的壓縮向量。全量約 1 分鐘內完成；預熱完成前的第一個請求會等它（12/15 實測未預熱時第一次搜尋 58 秒）。

## 4. API 與前端

- `POST /api/search`、`GET /api/search/status`：見 [06](06-system-architecture.md) 與 `docs/contracts/part-d.md`。
- 首頁：輸入 3 個字以上即在下拉選單列出前 4 篇論文（含「已更正」提示）與「在論文中搜尋」連結；
  類別沒有子字串符合時，改用編輯距離列出拼法相近的類別；Enter 在沒有類別完全符合時進入 `/search`。
  AI 解析不到類別但有主題詞或年份時，也改進 `/search`（不再丟掉 `query_text`）。
- `/search?q=&cat=&from=&to=`：條件都在網址上；查詢檢視器寫「在 [條件] 的 N 篇中，依標題詞比對（容錯）與向量相似度取前 k 篇」，
  技術細節有 filter JSON、查詢向量來源、引擎路線。點結果進入該論文的前後研究。

## 5. 測試

| 檔案 | 內容 |
|---|---|
| `tests/test_lexical.py` | CSR 與逐篇斷詞一致、trigram CSR、拼錯更正、罕見正確詞不被改、前綴補全、filter 限制、空查詢 |
| `tests/test_engine_router.py` | 四種 filter 形狀 × k=10／50：結果符合 filter、與 exact 的 recall ≥ 0.99、分數等於精確分數、小 filter 走精確路線、建索引中退回精確 |
| `tests/test_library.py` | 推薦論文：條件一定成立、已收藏的不出現、只收藏一篇的主題也有結果、整批與逐一查詢的名單相同 |
| `tests/test_search.py` | 標題查回自己、類別與年份一定成立、更正、向量帶入詞比對沒有的論文、編碼器路線、422／503、被引數先驗、標題完全相符 |
| `tests/test_openalex.py` | `citation_counts()`：ok 列為被引數，not_found／未抓為 -1 |
| `e2e/main.spec.js` | 首頁論文建議 → `/search`、更正提示、類別與年份條件、不存在的類別、點結果進縱向頁；後端回 404（舊版後端）／503（索引未建）時顯示原因 |
| `e2e-real/real.spec.js` | 真實後端：`atention` 第一篇是 Attention Is All You Need、標題完全相符排第一、filter 一定成立 |

## 6. 限制

- 詞比對只看標題（資料集沒有摘要向量，payload 有摘要但未索引）。
- 錨點質心依賴詞比對有命中；整句都沒有命中又沒有編碼器時，只回空結果。
- 中文查詢沒有翻譯：中文句子走 AI 解析（`/llm/parse-query`；12/24 起在搜尋框按 Enter 就執行），`/search` 頁會提示標題是英文。
- 被引數先驗偏好舊而有名的論文；新論文被引數少，排序會靠後（可加類別／年份條件縮小範圍）。
- PCA 壓縮掃描在 recall@100 有約 0.5–1% 的損失；需要 recall = 1 的地方請用 `exact`。
