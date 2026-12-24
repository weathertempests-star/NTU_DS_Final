# 開發契約（Part II C 與 D）

所有實作 agent 必讀。背景與決策見 `reports/2026-12-10-part-d-direction-and-agent-plan.md`、`wiki/`。本檔與 `app/backend/config.py`、`app/backend/main.py` 只有主 agent 能改；需要改就寫在回報裡。

## 環境

- Python：`.venv/bin/python`（3.12；numpy、faiss-cpu、fastapi、uvicorn、httpx、anthropic、sentence-transformers、pytest）。缺套件不要自己裝，寫在回報裡。
- 從 repo 根目錄執行；模組路徑是 `app.backend.*`。測試：`.venv/bin/python -m pytest app/backend/tests/<你的檔案> -q`。
- 設定一律從 `app.backend.config` 讀（`ARXIV_DATA_DIR`、`DATA_CACHE_DIR`、`USER_DATA_DIR`、`DEMO_OFFLINE`、`ANTHROPIC_API_KEY`、`OPENALEX_API_KEY`、`OPENALEX_MAILTO`、`LLM_MODEL`）。
- **key 絕不可印出、寫進 log、測試、程式碼或回報。不要 `cat .env`。**

## 資料

| 用途 | 原始資料 | 衍生資料 |
|---|---|---|
| 全量（2,138,591 筆） | `Dataset/arxiv/` | `app/data_cache/` |
| 小型（前 200,000 筆，測試用） | `Dataset/arxiv_small/` | `app/data_cache_small/` |

- **單元測試一律用小型資料**：測試裡設 `ARXIV_DATA_DIR=Dataset/arxiv_small`、`DATA_CACHE_DIR=app/data_cache_small`（用 `monkeypatch` 或在 import config 前設環境變數；建議做成 `conftest.py` 之外的自有 fixture，放在自己的測試檔）。
- **全量資料很吃記憶體（向量 3.1 GiB），共用機器上多個 agent 同時載入會出事。** 要用全量資料跑任何東西，必須包在鎖裡：`flock app/data_cache/.realdata.lock <指令>`，而且每個工作包最多跑幾次做最後驗證。不要啟動超過 10 分鐘的工作，需要就寫在回報裡交給主 agent。
- `Dataset/`、`app/data_cache*/`、`app/user_data/` 不進 git。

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
| POST | `/search` | 文字搜尋 | body `{"text","category":null,"year_from":null,"year_to":null,"k":20,"engine":null}` → `{"query":QueryInfo+{"purpose":"search","text","mode":"hybrid\|lexical\|vector","vector_source":"anchor\|encoder\|null","terms":[{"token","prefix","variants":[{"word","sim","df"}]}],"corrections":[{"from","to"}],"lexical_matched","ann_latency_ms","citation_prior"},"results":[Paper+{"score","similarity","lexical","lexical_rank","vector_rank","exact_title"}]}`；標題索引未建 503 `search_index_missing`（見 wiki/13） |
| GET | `/search/status` | 文字搜尋 | → `{"engine","title_index":{"status","n","vocab",…},"router":{"status","dims","explained_variance",…},"encoder"}`；會觸發 router 背景建索引 |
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
  - `query.path`：`joint`（exact 引擎：先套範圍、對範圍內的列算一次分數，再依 v1_ts 分前後；補抓取已排好的前段，不重查）
    或 `per_column`（其他引擎：前後各查一次）。`joint` 另有 `query.shared_ms`（兩欄共用的內積時間，
    已含在兩欄各自的 `latency_ms` 中，所以兩欄相加會重複計算這一段）。結果與 `per_column` 完全相同。
- `GET /api/timeline`：`shift` 多 `null_sd`、`prev_year`；`entity` 多 `count`、`dated`、`n_perm`、`min_papers`、`source`、`latency_ms`。
- `GET /api/timeline/representatives`：多 `rank_by`、`year`、`year_count`；每筆結果多 `semantic_rank`（依相似度的原始名次）。
- `importance`：`{cited_by_count, percentile, openalex_percentile, source}`。`percentile` 是自算值：同 v1 年份 × `first_label` 群組內 `cited_by_count` 的百分位（同分取中位名次），群組少於 30 篇時為 null。
- LLM 端點：請求可選 `lang`；`/llm/shift` 可選 `prev_year`；所有回應帶 `model`、`source`（`live`／`cache`）。
- LLM 錯誤碼（以 `app/backend/api/llm.py` 為準）：
  - `503 llm_unavailable`：無 key、key 無效、或離線且快取未命中。前端視為「這個功能在本次工作階段不可用」。
  - `503 llm_rate_limited`（上游 429）、`503 llm_connection`（連線失敗或逾時）：暫時性錯誤，前端顯示「暫時失敗」並保留「重試」按鈕。
  - `502 llm_refused`、`502 llm_truncated`、`502 llm_invalid_output`、`502 llm_api_error`：本次產生失敗，前端同樣提供重試。
  - 前端只看 `detail === "llm_unavailable"` 決定是否隱藏功能，不看狀態碼（503 不一定代表離線）。
  - 逾時：單次請求 45 秒、SDK 自動重試 1 次（`app/backend/llm/service.py` 的 `API_TIMEOUT_S`、`API_MAX_RETRIES`）。
- 離線重播：快取鍵含完整請求內容。同一組 `rows` 才會命中；換子集視為新請求。

## batch2 增補（2026-12-11，契約 C1–C3 的實作結果）

原始契約見 `docs/dispatch/batch2/README.md` §3。以下以實作後的行為為準，括號內是與原契約不同或多出的地方。各工作包的回報在 `docs/dispatch/batch2/`。

### C1 時間軸（`services/timeline.py`、`services/terms.py`、`api/timeline.py`）

- `GET /timeline`：舊欄位不變。
  - `years[].shift` 多 `level`（`major`／`moderate`／`stable`）與 `terms: {"down": [...], "up": [...]}`（每邊 0–3 個）。`shift` 為 null 時沒有 level。
  - 頂層多 `eras: [{"from","to","count","label","vs_prev"}]`。（`count` 是多出的欄位；只有一個時期時 `label = []`。）
- `level`：`major` = ratio ≥ 3 且 p ≤ 0.01；`moderate` = ratio ≥ 1.5 且 p ≤ 0.05；其他為 `stable`。
- **詞的計算：**
  - 標題去 LaTeX、轉小寫，取單字與雙字詞。（雙字詞只在同一片語內取，標點是邊界；`X-based` 視為 `X`。）
  - 濾掉停用詞、含數字的詞、長度 ≤ 2 的詞。（另有 `GENERIC_UNIGRAMS` 103 個：這些詞不單獨入選，但保留在雙字詞裡。）
  - 每篇標題同一個詞只算一次。z 分數用 log-odds 加 informative Dirichlet prior，α₀ = 10。兩邊合計 < 8 次的詞不選。（另加 |z| ≥ 1.96 的門檻 `Z_MIN`。）
- **選詞規則：**
  - (a) 不同時回傳單字和包含它的雙字詞。（較嚴：共用單字的兩個詞只留一個，單複數視為同一個詞。）
  - (b) 兩個入選單字合成同一邊 z > 0 的雙字詞時改回傳雙字詞。（有篇數時，另要求雙字詞篇數 ≥ `MERGE_SHARE` 0.5 × 較少那個單字的篇數。）
  - (c) 結果固定。(d) 不含數字。
- **`eras`：**
  - 候選分界 = major 且資料完整的年份，依 ratio 取前 3 個。會讓任一時期 < 2 年的分界丟掉，保留較早的那個。
  - `label` 取 2 個詞；`vs_prev` 每邊 ≤ 2 個詞。
- `GET /timeline/compare?entity_type=&entity_id=&a_from=&a_to=&b_from=&b_to=` → `{"a": {"from","to","count"}, "b": {...}, "terms": {"down","up"}}`，每邊 ≤ 5 個詞。
  - `a_to ≥ b_from`、某段 < 20 篇（或 from > to）→ 400；未知類別 → 404；缺參數 → 422。
- **快取：**
  - 詞的結果存在 `<cache>/timeline/terms_<type>_<id>_<hash>.json`，鍵含資料簽章、參數、停用詞雜湊與 `TERMS_VERSION = 1`。
  - 排列檢定的 `CACHE_VERSION` 沒有改。
  - cs.LG 第一次計算 4.9 秒。

### C1 增補：用詞依據（2026-12-15，`text` 參數）

- `GET /timeline` 與 `GET /timeline/compare` 多可選參數 `text=title|title_abstract`（預設 `title`；其他值 422）。不帶或 `title` 時回應與先前逐字相同（`entity` 另多 3 個欄位，見下）。
- `text=title_abstract`：轉變詞與時期 label 改用標題＋摘要（詞彙以標題為錨，只出現在摘要的詞權重 0.5，摘要另濾停用詞）。轉向強度、`level`、時期分界不變。
  - `years[].shift` 多 `terms_title: {"down","up"}`（標題模式的詞）與 `abstract_terms: [str]`（`terms` 裡不在 `terms_title` 同一邊的詞）。`eras[]` 多 `abstract_terms`。
  - `/llm/shift` 應送 `terms_title`，快取鍵與標題模式相同。
- `entity` 一律多 `text`（實際採用）、`text_requested`、`abstract_status`（標題模式 null；`ready`；`missing` = 類別 > 2 萬篇又沒有預先建好的詞表，退回標題模式，`text = "title"`）。
- `/timeline/compare?text=title_abstract` 多 `terms_title`、`abstract_terms`、`text`；詞表缺少時回 **409** `abstract_terms_missing`。
- 快取：`<cache>/timeline/termtable_ta_<type>_<id>_<hash>.npz`（詞頻表，`scripts/build_abstract_terms.py` 建立）與 `terms_ta_<type>_<id>_<hash>.json`（結果）。鍵含 `ABSTRACT_TERMS_VERSION`、權重與摘要停用詞雜湊；`TERMS_VERSION` 沒有改。

### C2 LLM（`llm/tasks.py`、`api/llm.py`）

- **版本號：** `SHIFT_PROMPT_VERSION = "v2"`、`RW_PROMPT_VERSION = "v2"`；`RELATIONS_PROMPT_VERSION`、`PARSE_PROMPT_VERSION` 維持 `"v1"`，快取鍵與改版前逐字相同。（共用的 `PROMPT_VERSION` 已移除。）
- **`POST /llm/shift` 請求：** 多可選欄位 `terms: {"down": [str], "up": [str]} | null`（每邊 ≤ 5 個、每個 ≤ 60 字元，超過或型別錯誤回 422）。
  - 處理：`<>[]{}` 換成空白、去重。兩邊都空時視同 null，與 null 共用快取鍵。
  - terms 正規化後放進快取鍵，所以離線重播時送出的 terms 必須完全相同。
- **`POST /llm/shift` 回應：** `{"headline", "before": [{"point","cites"}], "after", "continuing", "cited_rows", "summary", "prev_year", "year", "model", "source"}`。
  - cites 依 before → after → continuing 中第一次出現的順序重新編號為 1..m。
  - `summary` 由程式組出，不經過模型。
- **驗證：** 不合格時回饋重試一次。
  - headline ≤ 30 字；before、after 各 1–3 點；continuing 0–1 點；每點 ≤ 40 字且至少一個合法引用；before 只能引前一年、after 只能引當年。
  - 第二次仍不合格：headline 太長就截斷並加「…」，空白算失敗；不合格的點整點丟掉；before 或 after 變成空的 → 502 `llm_invalid_output`，不寫快取。
  - 「字」：中日韓字元一字算 1，英文或數字詞一個詞算 1。（每點的引用數沒有上限。）
- **`POST /llm/related-work`：** 回應多 `groups: [{"name", "cites"}]`，cites 與 `references[].n` 同一套編號，由小到大排序。
  - 規則：2–4 組，每篇最多出現在一組，名稱 ≤ 20 字。
  - 不合格時重試一次，重試會連段落一起重寫。（清理後不足 2 組，或模型沒有給 `groups` 欄位時，回 `[]`。）

### C3 OpenAlex（`openalex/store.py`、`openalex/live.py`、`api/openalex.py`）

- **`GET /openalex/coverage?labels=cs.CL,cs.CV`** → `{"labels": {"cs.CL": {"total","fetched","ok","coverage"}}}`。
  - fetched = ok + not_found；類別用 any-label。未知類別略過，結果最多 30 秒更新一次。
  - （重複的類別只算一次；`labels` 為空時回 `{"labels": {}}`；超過 200 個回 422。）
- **`POST /openalex/enrich`**，body `{"rows": [int], "seed_row": int | null}`（rows 1–60 筆）→ `{"importance", "evidence", "fetched", "offline"}`。
  - **查詢：** 只查沒有紀錄或 status = error 的 row，種子先查。沿用爬蟲的 `fetch_one`、`parse_work` 與花費檢查。
  - **速率與逾時：** （每秒 4 次，契約上限 5 次；網路階段逾時 12 秒，契約上限 15 秒。）
  - **寫入：** 只寫 ok／not_found，不覆蓋既有的 ok／not_found；busy timeout 10 秒。
  - **`fetched`：** （這次實際寫入的筆數。）
  - **停用：** 花費 > 0 時停止，並在這個行程內停用。（缺費用標頭的回應在整個行程累計超過 3 次也停用。）
  - **`offline: true`：** （涵蓋 `DEMO_OFFLINE=1`、已停用、沒有網路後的 60 秒冷卻期三種情況。）
  - **錯誤：** rows 超出範圍回 404（seed_row 超出範圍也回 404）；rows 為空或超過 60 筆回 422；`seed_row` 為 null 時 `evidence` 為 null。
  - （前端會把種子放進 rows 以更新種子的標章，後端接受。）
- **百分位保護：** 同時滿足兩項才計算 percentile：「v1 年 × first_label」群組的覆蓋率 ≥ 0.9（`COVERAGE_MIN`），以及母體 ≥ 30。
  - 覆蓋率 = 群組中 ok 或 not_found 的筆數 ÷ 資料集中該群組的總筆數。not_found 不算進母體。
  - `importance` 多 `group_coverage`（0–1 或 null），**只出現在 `source = "openalex"` 的紀錄**；`source = "none"` 維持原本 4 個鍵。前端讀取時用 `imp.group_coverage ?? null`。
  - 讀取連線的 busy timeout 是 10 秒。已有快照時，改在背景執行緒重建。

### 前端與測試

- 新的 `data-testid`：`era-strip`、`shift-explain`、`shift-explainer`、`ai-headline`、`ai-before`、`ai-after`、`compare`、`compare-result`、`lineage`、`draft-groups`、`coverage-chip`。
  - 另有：`year-count`、`shift-line`、`compare-go`、`query-line`、`query-tech`、`query-filter`、`enrich-note`、`lineage-node`、`lineage-<relation>`。
  - `ai-summary`、`query-inspector` 保留。
  - 12/15 用詞依據切換：`text-mode`、`text-title`、`text-abs`、`text-note`；加入摘要後才出現的詞有 class `from-abs`。
  - 12/13 移除資料來源註記後，`coverage-chip`、`enrich-note`、`rank-coverage` 已不存在（`/openalex/coverage` 端點保留，前端不再呼叫）。介面用詞見 `docs/ui-glossary.md`。
- `vite.config.js` 的代理目標可用 `API_TARGET` 改；兩份 playwright 設定的 webServer 指令都加了 `--bypass-lock`。

## 作者與介面改版增補（2026-12-23）

### 作者索引（`data/authors.py`、`scripts/build_author_index.py`）

- 來源是本機的 OpenAlex 表（`works.authors_json`），不連網。作者以 OpenAlex 作者 ID 區分（`A` + 數字），只收在本資料集有兩篇以上的作者。
- 全量：683,618 位作者、約 3 分鐘、90 MB，放在 `<DATA_CACHE_DIR>/authors/`。資料筆數不符時視為沒有索引。
- 沒有索引時，下列端點與 `scope=author` 回 503；其他功能不受影響，前端不顯示作者相關項目。

| 端點 | 回傳 |
|---|---|
| `GET /authors?q=&limit=8` | `[{id, name, count, first_year, last_year, labels}]`；每個詞都要是姓名中某個詞的開頭，不分順序與重音符號；依完整相符、篇數排序；`limit` 上限 20 |
| `GET /authors/{id}` | 同上的單一物件；沒有這位作者回 404 |
| `GET /papers/{row}/authors` | `[{id, name, count}]`，依列名順序；只有一篇的作者 `id = null` |

### 既有端點的變動

- `/timeline`、`/timeline/representatives`、`/timeline/compare`：`entity_type` 接受 `author`，`entity_id` 為作者 ID。
  - `entity` 多 `label`（類別代碼或作者姓名）與 `compare_min_papers`；作者另有 `author`（同 `/authors/{id}`）。
  - 作者的門檻：每年 5 篇才計算轉向程度、每段 10 篇才能比較（類別分別是 20、20）。
- `/vertical`：`scope` 接受 `author`，`scope_value` 為作者 ID；回應的 `scope` 多 `author`。
- filter 多一個欄位：`{"authors": {"match": {"value": "A5086198262"}}}`。
- `/llm/shift`：可帶 `entity_type`（預設 `category`，快取鍵不變）；作者用另一份提示，不影響既有快取。
- `/search`：拼字更正後的文字才送去編碼。原本裝了 sentence-transformers 時會直接編碼拼錯的字，「atention」因此找不到 *Attention Is All You Need*。

## 帳號與收藏增補（2026-12-24）

程式：`app/backend/accounts/`（`db`、`security`、`users`、`library`）、`api/auth.py`、`api/library.py`、`api/saved.py`、`services/recommend.py`；前端 `src/lib/account.js`、`src/lib/library.js`。既有端點都不需要登入，行為不變。

### 儲存與登入狀態

- 帳號與收藏存在 `USER_DATA_DIR/accounts.sqlite`（預設 `app/user_data/`，不進 git）。這是使用者資料，不是快取，刪掉就無法復原。
- 不收 email。密碼以 scrypt（N = 2^15、r = 8、p = 3）加鹽雜湊；session token 與救援碼只存 SHA-256；不存 IP 與完整的 User-Agent。
- 登入狀態是 cookie `session`：HttpOnly、SameSite=Strict、Path=/api，https 時加 Secure。勾選「保持登入」為 30 天，否則閒置 12 小時失效；使用時順延。每個帳號最多 20 個 session。
- `/auth/*`、`/library/*` 中會改資料的請求只接受同源：看 `Sec-Fetch-Site`，沒有這個標頭時比對 `Origin` 與 `Host`。不符回 403 `cross_origin`。
- 密碼或救援碼試錯：同一帳號＋同一來源 15 分鐘 5 次、同一來源 50 次，超過回 429（附 `Retry-After`）。
- 所有 `*_at` 都是毫秒。

### 錯誤格式

這兩組端點的 `detail` 是物件 `{"code", "message", "field"}`：`message` 是可直接顯示的中文，`field` 是出錯的欄位（沒有則 null）。其他端點的 `detail` 仍是字串。

| 狀態碼 | code |
|---|---|
| 401 | `auth_required`、`bad_credentials`、`bad_recovery` |
| 403 | `wrong_password`（已登入時再確認密碼）、`cross_origin` |
| 404 | `unknown_session`、`unknown_item`、`unknown_list` |
| 409 | `username_taken`、`item_removed`、`library_full`、`too_many_lists`、`list_exists` |
| 422 | `bad_username`、`bad_display_name`、`weak_password`、`same_password`、`bad_list_name`、`note_too_long` |
| 429 | `too_many_attempts` |

### 帳號端點

| 方法 | 路徑 | body → 回傳 |
|---|---|---|
| GET | `/auth/me` | → `{"user": null \| {"username","display_name","created_at"}}`；沒登入不是錯誤 |
| POST | `/auth/register` | `{"username","password","display_name"?,"remember"?}` → 201 `{"user","recovery_code"}`，並登入 |
| POST | `/auth/login` | `{"username","password","remember"}` → `{"user"}` |
| POST | `/auth/logout` | → `{"ok": true}` |
| POST | `/auth/recover` | `{"username","recovery_code","new_password"}` → `{"user","recovery_code"}`；舊救援碼作廢、所有裝置登出、這個裝置登入 |
| PATCH | `/auth/me` | `{"display_name"}` → `{"user"}` |
| POST | `/auth/password` | `{"current_password","new_password"}` → `{"signed_out"}`（被登出的其他裝置數） |
| POST | `/auth/recovery-code` | `{"password"}` → `{"recovery_code"}`；舊的作廢 |
| GET | `/auth/sessions` | → `[{"id","device","remember","created_at","last_seen_at","current"}]` |
| DELETE | `/auth/sessions`、`/auth/sessions/{id}` | 登出其他裝置、登出指定裝置 |
| POST | `/auth/delete` | `{"password"}` → `{"ok": true}`；連同收藏、清單、筆記一起刪除 |

帳號 3–30 個字元（英文字母、數字、`_`、`-`、`.`，不分大小寫）；密碼 8–128 個字元，擋掉常見密碼與「與帳號相同」；顯示名稱最多 40 個字。

### 收藏的格式

一筆收藏以 `(kind, key)` 辨識，訪客（瀏覽器的 localStorage）與帳號用同一種格式。

| kind | key | 說明 |
|---|---|---|
| `paper` | arXiv ID | `row` 只是提示；資料換過、列號變了時依 arXiv ID 重新對到正確的列 |
| `author` | OpenAlex 作者 ID | |
| `category` | 類別代碼 | |
| `search` | JSON 陣列 `[文字, 類別 \| null, 起始年 \| null, 結束年 \| null]` | |

上限：5,000 筆收藏、100 個清單、筆記 2,000 字、清單名稱 40 字。

### 收藏端點（都要登入）

| 方法 | 路徑 | body → 回傳 |
|---|---|---|
| GET | `/library` | → `{"items": [Item], "lists": [{"id","name","created_at"}]}`；`Item` = `{"kind","key","row","label","note","saved_at","lists": [清單 id]}` |
| PUT | `/library/items` | `{"kind","key","row"?,"note"?,"lists"?,"saved_at"?,"create": true}` → `Item`；沒給的欄位維持原值。`create: false` 只更新已收藏的，不在時回 409 `item_removed` |
| POST | `/library/items/remove` | `{"items": [{"kind","key"}]}` → `{"removed"}` |
| POST | `/library/lists` | `{"name"}` → 201 清單 |
| PATCH、DELETE | `/library/lists/{id}` | 改名；刪除清單（裡面的收藏留著） |
| POST | `/library/lists/{id}/items` | `{"items","add": bool}` → `{"changed"}` |
| POST | `/library/import` | `{"items": [Item，lists 是清單名稱],"lists": [名稱]}`（一次最多 2,000 筆）→ `{"added","updated","skipped"}`；已有筆記的不覆蓋，清單取聯集，資料裡沒有的略過 |

### 收藏用的查詢（不需要登入）

| 方法 | 路徑 | body → 回傳 |
|---|---|---|
| POST | `/saved/resolve` | `{"items": [{"kind","key","row"?}]}`（最多 200 筆）→ `{"items": [內容 \| null]}`，順序相同 |
| POST | `/saved/recommend` | `{"seeds": [1–12 個 row],"exclude": [row],"category"?,"year_from"?,"year_to"?,"k": 20,"engine"?}` → `{"query": QueryInfo,"seeds": [{"row","title"}],"results": [Paper + {"best_rank","similarity","near": [{"row","similarity"}],"near_count"}]}` |

- 推薦：每篇收藏的標題向量各做一次 filtered ANN（同一個 filter，整批查一次），再合併名次：先比在各份名單裡最好的名次（`best_rank`），相同時比 RRF 分數。`near` 是名單裡有這篇的收藏（最多 3 篇，總數是 `near_count`）。
- 已收藏的論文寫在 filter 裡排除，不是查完再丟掉，所以收藏再多也不會讓結果變少。
- `query` 是 QueryInfo 加上 `purpose: "recommend"`、`seeds`、`excluded`、`requested_k`、`ann_latency_ms`；`query.k` 比 `requested_k` 多 10，用於去除同名論文。

### filter 多一種條件

`{"not": <條件或 {"and": [...]}>}`：取補集。例：排除已收藏的論文。

```json
{"and": [
  {"labels": {"match": {"value": "cs.CL"}}},
  {"not": {"rows": {"match": {"any": [400371, 858497]}}}}
]}
```
