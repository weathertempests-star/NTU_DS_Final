# 開發契約（Part II C 與 D）

所有實作 agent 必讀。背景與決策見 `reports/2026-12-10-part-d-direction-and-agent-plan.md`、`wiki/`。本檔與 `app/backend/config.py`、`app/backend/main.py` 只有主 agent 能改；需要改就寫在回報裡。

## 環境

- Python：`.venv/bin/python`（3.12；numpy、faiss-cpu、fastapi、uvicorn、httpx、anthropic、sentence-transformers、pytest）。缺套件不要自己裝，寫在回報裡。
- 從 repo 根目錄執行；模組路徑是 `app.backend.*`。測試：`.venv/bin/python -m pytest app/backend/tests/<你的檔案> -q`。
- 設定一律從 `app.backend.config` 讀（`ARXIV_DATA_DIR`、`DATA_CACHE_DIR`、`DEMO_OFFLINE`、`ANTHROPIC_API_KEY`、`OPENALEX_API_KEY`、`OPENALEX_MAILTO`、`LLM_MODEL`）。
- **key 絕不可印出、寫進 log、測試、程式碼或回報。不要 `cat .env`。**

## 資料

| 用途 | 原始資料 | 衍生資料 |
|---|---|---|
| 全量（2,138,591 筆） | `Dataset/arxiv/` | `app/data_cache/` |
| 小型（前 200,000 筆，測試用） | `Dataset/arxiv_small/` | `app/data_cache_small/` |

- **單元測試一律用小型資料**：測試裡設 `ARXIV_DATA_DIR=Dataset/arxiv_small`、`DATA_CACHE_DIR=app/data_cache_small`（用 `monkeypatch` 或在 import config 前設環境變數；建議做成 `conftest.py` 之外的自有 fixture，放在自己的測試檔）。
- **全量資料很吃記憶體（向量 3.1 GiB），共用機器上多個 agent 同時載入會出事。** 要用全量資料跑任何東西，必須包在鎖裡：`flock app/data_cache/.realdata.lock <指令>`，而且每個工作包最多跑幾次做最後驗證。不要啟動超過 10 分鐘的工作，需要就寫在回報裡交給主 agent。
- `Dataset/`、`app/data_cache*/` 不進 git。

### 衍生資料（`prepare_data.py` 產生，row i 對應 `vectors.npy` 第 i 列）

| 檔案 | 內容 |
|---|---|
| `line_offsets.npy` | int64[N]，`payloads.jsonl` 每行的 byte offset；`seek` 後 `readline` + `json.loads` 取單筆 |
| `v1_ts.npy` | int64[N]，v1 投稿時間（UTC 秒），缺值 −1 |
| `update_date_ts.npy` | int64[N] |
| `arxiv_ids.txt` | 每行一個還原後的 arXiv id |
| `labels_vocab.json`、`labels_indptr.npy`、`labels_rows.npy` | 類別的 posting list（CSR）：第 j 個類別的 rows 是 `labels_rows[indptr[j]:indptr[j+1]]`，int32、遞增 |
| `first_label.npy` | int16[N]，第一個 label 在 vocab 的索引，無則 −1 |
| `meta.json` | `n`、`v1_missing`、`labels` |
| `openalex.sqlite` | OpenAlex 離線表（WP5 定義，見下） |
| `llm_cache.sqlite` | LLM 快取（WP6） |

payload 欄位：`id`、`title`、`abstract`、`authors`、`authors_parsed`、`categories`、`labels`、`versions`、`doi`、`journal-ref`、`submitter`、`update_date_ts`。標題與摘要要用 `" ".join(text.split())` 清掉換行。

## 引擎介面（`app/backend/engine/`，WP2 擁有）

```python
# app/backend/data/store.py
class DataStore:
    n: int; X: np.ndarray            # float32 (N, 384)，已 L2 normalize，整份在 RAM
    v1_ts: np.ndarray; update_date_ts: np.ndarray; first_label: np.ndarray
    labels_vocab: list[str]
    def label_rows(self, label: str) -> np.ndarray      # int32 遞增；未知類別回空陣列
    def paper(self, row: int) -> dict                   # row, arxiv_id, title, abstract, authors, labels, v1_ts, v1(ISO 日期), doi
    def papers(self, rows) -> list[dict]
def get_store() -> DataStore                            # 行程內單例，第一次呼叫才載入

# app/backend/engine/base.py
@dataclass
class SearchResult:
    rows: np.ndarray      # int64，依分數由高到低
    scores: np.ndarray    # float32，cosine 相似度
    eligible: int         # 符合 filter 的筆數
    latency_ms: float     # 含計算 filter
    engine: str
class SearchEngine(Protocol):
    name: str
    def search(self, query: np.ndarray, flt: dict | None, k: int) -> SearchResult
def get_engine(name: str = "exact") -> SearchEngine     # "exact"；之後加 "planner"（C 的方法）

# app/backend/engine/filters.py
def eligible_rows(store, flt) -> np.ndarray | None      # 遞增 row ids；None 代表全部
```

Filter 語法與課程 harness 相同（Qdrant 風格），所有條件 AND：

```json
{"and": [
  {"labels": {"match": {"value": "cs.CL"}}},
  {"v1_ts": {"range": {"gt": 1402426697, "lt": 1500000000}}},
  {"rows": {"match": {"any": [1, 2, 3]}}}
]}
```

支援欄位：`labels`（keyword）、`v1_ts`、`update_date_ts`（數值，`gt/gte/lt/lte`）、`rows`（明列的 row 集合，作者時間軸用）。`v1_ts` 缺值（−1）的列不符合任何 `v1_ts` 範圍。不認得的欄位或運算子要 `raise ValueError`，不可默默忽略。

## API（前綴 `/api`；每個 `app/backend/api/*.py` 匯出 `router = APIRouter()`，`main.py` 會自動掛上）

共用物件：

```json
// Paper
{"row": 400371, "arxiv_id": "1301.3781", "title": "...", "authors": "...", "labels": ["cs.CL"],
 "v1": "2013-01-16", "v1_ts": 1358300000, "abstract": "...（列表中可省略）",
 "importance": {"cited_by_count": 45484, "percentile": 0.999, "openalex_percentile": null, "source": "openalex|none"}}
// QueryInfo（查詢檢視器）
{"vector": "seed row 400371 | centroid cs.CL 2013 | text: ...", "filter": {...}, "eligible": 123,
 "k": 10, "engine": "exact", "latency_ms": 85.2, "source": "live|cache"}
```

| 方法 | 路徑 | 擁有者 | 參數 → 回傳 |
|---|---|---|---|
| GET | `/health` | WP2 | → `{"status","n","engine","offline"}` |
| GET | `/categories?q=` | WP3 | → `[{"label","count"}]`（依篇數） |
| GET | `/papers/{row}` | WP2 | → Paper（含 abstract） |
| GET | `/timeline?entity_type=category&entity_id=cs.CL` | WP3 | → `{"entity":{...},"years":[{"year","count","shift":{"obs","null","ratio","p","prev_year"}\|null,"incomplete":bool}]}` |
| GET | `/timeline/representatives?entity_type=&entity_id=&year=&k=5&n_candidates=20` | WP3 | → `{"query":QueryInfo,"results":[Paper+{"similarity","semantic_rank"}],"importance_coverage":0.8}` |
| POST | `/vertical` | WP4 | body `{"seed_row","scope":"all\|category","scope_value":null,"k":10,"candidates":30}` → `{"seed":Paper,"before":{"query":QueryInfo,"results":[VResult]},"after":{...}}` |
| POST | `/llm/relations` | WP6 | body `{"seed_row","rows":[...]}` → `{"results":[{"row","relation","reason"}],"model","source"}` |
| POST | `/llm/shift` | WP6 | body `{"entity_id","year","prev_rows":[...],"rows":[...]}` → `{"summary","cited_rows":[...],"model","source"}` |
| POST | `/llm/parse-query` | WP6 | body `{"text"}` → `{"entity_type","entity_id","year_from","year_to","query_text"}` |
| POST | `/llm/related-work` | WP6 | body `{"seed_row","rows":[...]}` → `{"paragraph","references":[{"n","row","citation"}]}` |

`VResult` = Paper + `{"similarity": 0.71, "evidence": {"cites_seed": bool|null, "cited_by_seed": bool|null}}`。`null` 代表沒有 OpenAlex 資料。LLM 的關係標籤由前端另外呼叫 `/llm/relations` 取得。

`relation` 的值：`method_precursor`（方法前身／基礎）、`same_problem`（同問題不同方法）、`extension`（延伸或應用）、`lexical_only`（僅標題字面相似）。

LLM 端點在沒有 key 或離線且無快取時回 HTTP 503 `{"detail":"llm_unavailable"}`，前端要能優雅隱藏。

## OpenAlex 離線表（WP5 擁有 `app/backend/openalex/`）

- 只用免費查詢：`GET https://api.openalex.org/works/doi:10.48550/arXiv.<arxiv_id>?select=id,doi,publication_year,type,cited_by_count,citation_normalized_percentile,authorships,referenced_works`。**不要用 `/works/arxiv:<id>`（會扣額度）。** 有 `OPENALEX_API_KEY` 就加 `api_key=`（每秒上限 30，請限速在 20；沒有 key 限速在 8）。404 要存成「查無」避免重抓；429／5xx 指數退避重試。
- 表 `works(row INTEGER PRIMARY KEY, arxiv_id TEXT, status TEXT, openalex_id TEXT, doi TEXT, pub_year INT, type TEXT, cited_by_count INT, oa_percentile REAL, authors_json TEXT, refs_json TEXT, fetched_at TEXT)`；`status` ∈ `ok|not_found|error`；`authors_json` = `[{"id":"A…","name":"…"}]`；`refs_json` = `["W…", …]`。
- 對外函式（`app/backend/openalex/store.py`）：
  ```python
  def get_work(row: int) -> dict | None
  def importance(rows) -> dict[int, dict]     # {"cited_by_count","percentile","openalex_percentile","source"}；percentile = 同 v1 年 × 同 first_label、且已抓到的論文中，被引數的百分位（0–1）；母體少於 30 篇回 None
  def citation_evidence(seed_row: int, rows) -> dict[int, dict]   # {"cites_seed","cited_by_seed"}，缺資料為 None
  def coverage(rows) -> float
  ```
  表不存在或沒資料時，這些函式回空值而不是丟例外。

## Part II C（WP-C 擁有 `Term_Project_Part_II_my_method.py`、`partc/`）

介面與規則見 `Term_Project_Part_II_my_method.py` 檔頭、`wiki/03-method-c.md`、`reports/2026-12-10-project-diagnosis.md` §5。**不可修改 `Term_Project_Part_II_filtered_bench.py`。** 交件檔只能依賴標準函式庫、numpy、faiss；不可依賴 `app/`、網路、絕對路徑。

## 回報格式

工作結束時把報告寫到 `docs/dispatch/batch1/<工作包>.md`（做了什麼、檔案清單、測試指令與結果、已知問題、需要主 agent 處理的事），最終回覆只要 200 字內的結論與路徑。不要 `git commit`、`git add`、`git stash`、切換分支。

## 附錄：實作後補記的欄位（2026-12-10，以真實後端回應為準）

以下欄位是實作時新增、已由前端對真實後端的端到端測試（`app/frontend/e2e-real/`）驗證不影響既有介面：

- `POST /api/vertical`
  - 請求可選 `engine`。
  - 回應頂層多 `scope`（`{scope, category}`）、`total_ms`。
  - `before`／`after` 各多 `dropped`（被去重排除的項目）、`exhausted`（候選是否已取盡）。
  - `query` 多 `requested_k`（使用者要的 k）、`rounds`（補抓輪數）；`query.k` 是實際抓取的候選數。
- `GET /api/timeline`：`shift` 多 `null_sd`、`prev_year`；`entity` 多 `count`、`dated`、`n_perm`、`min_papers`、`source`、`latency_ms`。
- `GET /api/timeline/representatives`：多 `rank_by`、`year`、`year_count`；每筆結果多 `semantic_rank`（依相似度的原始名次）。
- `importance`：`{cited_by_count, percentile, openalex_percentile, source}`。`percentile` 是自算值：同 v1 年份 × `first_label` 群組內 `cited_by_count` 的百分位（同分取中位名次），群組少於 30 篇時為 null。
- LLM 端點：請求可選 `lang`；`/llm/shift` 可選 `prev_year`；所有回應帶 `model`、`source`（`live`／`cache`）。
- LLM 錯誤碼：`503 llm_unavailable`（無 key、離線且快取未命中）、`502 llm_refused`、`502 llm_truncated`、`429 llm_rate_limited`。
- 離線重播：快取鍵含完整請求內容。同一組 `rows` 才會命中；換子集視為新請求。
