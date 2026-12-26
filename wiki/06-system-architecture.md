# 06 系統架構：FastAPI + Vue

[← 回首頁](README.md)

## 總覽

```
┌──────────── Vue 3 前端 ────────────┐        ┌──────────────── FastAPI 後端 ─────────────────┐
│ EntitySearch / AuthorCandidates    │  HTTP  │ api/        路由與 pydantic 資料格式            │
│ TimelineView（篇數、轉向、代表作）   │ ─────→ │ services/   timeline · vertical · openalex     │
│ VerticalView（前人研究／後續發展）   │ ←───── │ engine/     FastFilter + SearchStrategy（C）   │
│ QueryInspector（query、filter、ms）  │  JSON  │ data/       向量、v1_ts、posting list、標題    │
└────────────────────────────────────┘        └───────────┬──────────────────────────────────┘
                                                            │ 依需求查詢 + SQLite 快取
                                                            ▼
                                                     OpenAlex REST API
```

## 後端目錄（2026-12-11 實際結構）

前後端都放在 `Final/app/`：後端在 `app/backend/`，前端在 `app/frontend/`。

```
app/backend/
├── main.py              # 建立 FastAPI app、自動掛上 api/*.py 的 router
├── config.py            # 路徑、環境變數（DEMO_OFFLINE、ANTHROPIC_API_KEY、OPENALEX_API_KEY…）
├── data/authors.py      # 作者索引：作者 ↔ rows、姓名詞 → 作者（12/23）
├── data/store.py        # 載入向量、v1_ts、line_offsets、labels posting list；依 row 讀標題與 metadata
├── engine/              # base.py（SearchResult、get_engine）、exact.py、filters.py（Qdrant 風格 filter → rows）
├── services/
│   ├── timeline.py      # 每年篇數、排列檢定、轉向程度、代表作、合併 terms／eras、compare
│   ├── terms.py         # 轉變詞、時期、兩段比較（batch2）
│   ├── authors.py       # 作者搜尋、簡介、論文的作者清單（12/23）
│   ├── search.py        # 文字搜尋（12/14）、共用的 filter 組合與名次合併
│   ├── recommend.py     # 推薦論文：每篇收藏各查一次再合併（12/24）
│   └── vertical.py      # 縱向查詢（前／後）、去重
├── accounts/            # 帳號與收藏（12/24）
│   ├── db.py            # SQLite 連線與資料表（USER_DATA_DIR/accounts.sqlite）
│   ├── security.py      # 密碼雜湊（scrypt）、token、救援碼、試錯次數限制；只用標準函式庫
│   ├── users.py         # 註冊、登入、session、重設密碼、刪除帳號
│   └── library.py       # 收藏、筆記、清單、匯入；依 arXiv ID 對到目前的列
├── openalex/
│   ├── crawler.py       # 背景抓取（免費 DOI 端點、限速、花費檢查）
│   ├── live.py          # 即時補抓（batch2）
│   ├── store.py         # importance、citation_evidence、label_coverage、百分位保護
│   ├── common.py、report.py
├── llm/                 # service.py（Claude 呼叫、驗證重試）、tasks.py（各任務 prompt 與 schema）、cache.py（SQLite）
├── scripts/             # prepare_data.py、make_subset.py、build_title_index.py、build_abstract_terms.py、build_author_index.py、bench_router.py、eval_app.py、eval_recommend.py
└── api/                 # core.py、timeline.py、vertical.py、search.py、llm.py、openalex.py、auth.py、library.py、saved.py
```

每個函式只做一件事；`engine/` 與 Part C 交件的程式共用同一套邏輯。

## API 端點

| 方法 | 路徑 | 參數 | 回傳 |
|---|---|---|---|
| GET | `/api/health` | — | 載入狀態、資料筆數 |
| GET | `/api/categories` | `q` | 符合的類別代碼與篇數 |
| GET | `/api/authors`、`/api/authors/{id}`、`/api/papers/{row}/authors` | `q`、`limit`（預設 8） | 作者候選、單一作者簡介、論文的作者清單；沒有作者索引時 503 |
| GET | `/api/timeline` | `entity_type`（`category`／`author`）、`entity_id`（類別代碼或作者 ID）、`text`（`title`／`title_abstract`，預設 `title`） | 每年篇數、`shift`（obs、null、ratio、p、`level`、`terms`；`title_abstract` 另有 `terms_title`、`abstract_terms`）、`eras` |
| GET | `/api/timeline/compare` | `entity_type`、`entity_id`、`a_from`、`a_to`、`b_from`、`b_to`、`text` | 兩段的篇數與 ↓／↑ 各 ≤ 5 個詞；區間不合法或某段 < 20 篇（作者 < 10 篇）回 400；`title_abstract` 但詞表未建回 409 |
| GET | `/api/timeline/representatives` | 同上 + `year`、`k`（預設 5）、`n_candidates`（預設 20） | 代表作 + 查詢檢視器資料 |
| GET | `/api/papers/{row}` | — | 單篇 metadata + OpenAlex 重要程度 |
| POST | `/api/vertical` | `seed_row`、`scope`（`all`／`category`／`author`）、`scope_value`、`k`（預設 10） | `before`、`after` 兩個列表 + 兩組查詢檢視器資料 |
| POST | `/api/search` | `text`、`category`、`year_from`、`year_to`、`k`（預設 20）、`engine`（預設 `router`） | 模糊標題比對 + filtered ANN 的融合結果、查詢檢視器資料（含更正的詞）。見 [13](13-search-filtered-ann.md) |
| GET | `/api/search/status` | — | 標題索引、router 索引、編碼器狀態；觸發 router 背景建索引 |
| POST | `/api/llm/shift` | `entity_id`、`year`、`prev_year`、`prev_rows`、`rows`、`terms`（可選）、`lang` | 轉變卡：`headline`、`before`／`after`／`continuing`（每點 `{point, cites}`）、`cited_rows`、`summary` |
| POST | `/api/llm/relations` | `seed_row`、`rows` | 每篇的關係（方法前身／延伸／同問題／字面相似）與理由 |
| POST | `/api/llm/related-work` | `seed_row`、`rows` | `paragraph`、`references`、`groups`（2–4 組，可能是 `[]`） |
| POST | `/api/llm/parse-query` | `text` | 首頁自然語言搜尋 → 類別與年份 |
| GET | `/api/openalex/coverage` | `labels`（逗號分隔） | 各類別的 total、fetched、ok、coverage |
| POST | `/api/openalex/enrich` | `rows`（1–60 筆）、`seed_row` | 補抓後的 `importance`、`evidence`、`fetched`、`offline` |
| POST | `/api/saved/resolve` | `items`（`kind`、`key`、`row`；最多 200 筆） | 收藏項目的最新內容，順序相同；資料裡沒有的是 `null`。不需登入 |
| POST | `/api/saved/recommend` | `seeds`（1–12 個 row）、`exclude`、`category`、`year_from`、`year_to`、`k`（預設 20） | 推薦論文 + 查詢檢視器資料。不需登入 |
| GET、POST、PATCH、DELETE | `/api/auth/*` | 見契約 | 註冊、登入、登出、重設與變更密碼、救援碼、裝置、刪除帳號 |
| GET、PUT、POST、PATCH、DELETE | `/api/library/*` | 見契約 | 收藏、筆記、清單、匯入；都要登入 |

batch2 新增端點的詳細規則見 `docs/contracts/part-d.md` 末尾的「batch2 增補」；OpenAlex 端點見 [05](05-openalex.md)；帳號與收藏的格式、錯誤代碼、上限見同一份契約的「帳號與收藏增補」。

### 帳號與收藏的設計（2026-12-24）

| 項目 | 做法 |
|---|---|
| 儲存 | 自己一個 SQLite（`app/user_data/`），和可以重建的 `data_cache/` 分開。不進 git |
| 個資 | 只有帳號與顯示名稱；不收 email，不存 IP 與完整的 User-Agent（裝置名稱只存「Chrome・Windows」這種摘要） |
| 密碼 | scrypt（N = 2^15、r = 8、p = 3）加鹽；救援碼與登入 token 只存 SHA-256 |
| 登入狀態 | HttpOnly、SameSite=Strict 的 cookie，前端程式讀不到。保持登入 30 天，否則閒置 12 小時失效 |
| 跨站請求 | 會改資料的請求只接受同源（`Sec-Fetch-Site`，或比對 `Origin` 與 `Host`） |
| 猜密碼 | 同一帳號＋同一來源 15 分鐘試錯 5 次就暫停；帳號不存在時也做一次雜湊，回應時間看不出帳號存不存在 |
| 收藏的鍵 | 論文用 arXiv ID，不用列號：資料重建後列號可能改變，讀取時再依 ID 對回正確的列 |
| 前端的狀態 | `src/lib/account.js`（目前使用者）、`src/lib/library.js`（收藏）。先改畫面再依序送出，失敗就還原並說明；等待期間換了使用者時，不採用回應 |

### LLM 任務的版本號（`app/backend/llm/tasks.py`）

| 任務 | 版本 | 說明 |
|---|---|---|
| relations | `RELATIONS_PROMPT_VERSION = "v1"` | 快取鍵與改版前逐字相同，舊快取繼續有效 |
| parse-query | `PARSE_PROMPT_VERSION = "v1"` | 同上 |
| shift | `SHIFT_PROMPT_VERSION = "v2"` | 結構化轉變卡；`terms` 正規化後放進快取鍵 |
| related-work | `RW_PROMPT_VERSION = "v2"` | 多回傳 `groups` |

- 原本共用的 `PROMPT_VERSION` 已移除。
- **轉變卡的驗證：** 不合格時回饋重試一次。
  - headline ≤ 30 字，過長時截斷並加「…」，空白算失敗。
  - before、after 各 1–3 點；continuing 0–1 點；每點 ≤ 40 字，至少一個合法引用。
  - before 只能引前一年、after 只能引當年。
  - 第二次仍不合格就丟掉不合格的點；before 或 after 變成空的時回 502 `llm_invalid_output`。
- **「字」的算法：** 中日韓字元一字算 1，英文或數字詞一個詞算 1。
- **實測：** 4 張 demo 卡都第一次就通過驗證。6 次呼叫（4 shift、1 relations、1 related-work）共 0.1748 美元（`app/data_cache/llm_usage.jsonl`）。

回應範例（`POST /api/vertical`，內容為示意）：

```json
{
  "seed": {"row": 531544, "arxiv_id": "1406.2661", "title": "Generative Adversarial Networks",
           "v1": "2014-06-10", "labels": ["stat.ML", "cs.LG"], "percentile": null},
  "before": {
    "query": {"vector": "seed", "filter": {"and": [{"v1_ts": {"range": {"lt": 1402426697}}}]},
              "eligible": 0, "latency_ms": 0.0},
    "results": [{"row": 0, "title": "...", "v1": "...", "labels": [], "similarity": 0.0, "percentile": null}]
  },
  "after": {"query": {"...": "..."}, "results": []}
}
```

每個查詢都回傳 `eligible`（符合筆數）與 `latency_ms`，前端的查詢檢視器直接顯示。

## 前端（Vue 3）

| 項目 | 建議 |
|---|---|
| 建置 | Vite（`npm create vue@latest`） |
| 狀態 | Pinia：目前實體、年份、種子路徑（breadcrumb） |
| 路由 | vue-router：`/timeline/:type/:id`、`/vertical/:row` |
| 圖表 | ECharts（vue-echarts）；長條可點選，觸發代表作查詢 |
| API | `src/api/client.js` 統一呼叫；開發時 Vite proxy 把 `/api` 轉到 `http://localhost:8000` |

元件：`EntitySearch`、`AuthorCandidates`、`CountChart`、`ShiftChart`、`RepresentativeList`、`PaperCard`、`ScopeToggle`、`VerticalColumns`、`QueryInspector`。版面與配色沿用設計畫布。

**實際檔案（2026-12-11；12/23 改版的變動見下）：**

12/23 改版：`components/SearchBox.vue`（頂列與首頁共用的搜尋框）、`MiniTimeline.vue`（首頁的小型時間軸）、`TimeMap.vue`（前後研究頁的時間圖，取代 `TimeAxis.vue`）；`views/Search.vue` 改為左側篩選；路由為 `/timeline/:type(category|author)/:id`。

- **頁面：**
  - `views/Home.vue`：搜尋與建議類別，含覆蓋率標籤。
  - `views/Timeline.vue`：圖表、代表論文、AI 轉變卡、兩段比較。
  - `views/Vertical.vue`：前後兩欄、脈絡圖、草稿抽屜。
- **元件：**
  - `ShiftCard`：轉變卡。
  - `ShiftExplainer`：「怎麼算的？」說明卡。
  - `EraStrip`：時期條。
  - `LineageMap`：縱向脈絡圖。
  - `QueryInspector`：白話句、條件標籤、技術細節。
  - 其他：`ImportanceBadge`、`CiteText`。
- **lib：**
  - `query.js`：`describeFilter`、`describeQuery`，把 filter JSON 轉成中文標籤。
  - `categories.js`：`coverageChip`。
  - 其他：`format.js`、`journey.js`、`theme.js`。
- **API 呼叫：** 統一在 `src/api.js`。

12/24 新增（收藏、推薦論文、帳號）：

- **頁面：** `Library.vue`（`/library`）、`Login.vue`（`/login`、`/register`、`/recover` 共用）、`Account.vue`（`/account`）、`NotFound.vue`。
- **元件：** `SaveButton`（收藏鈕）、`SavedItem`（收藏頁的一列）、`ListPicker`（加入清單）、`Recommend`（推薦論文）、`CopyBib`（複製 BibTeX）、`NoticeBar`（左下角的短訊息）、`AccountMenu`（頂列右側）、`FormField`、`RecoveryCode`、`AiParse`（搜尋框裡的 AI 解析）。
- **lib：** `account.js`、`library.js`、`exporting.js`（BibTeX、JSON、剪貼簿）、`notice.js`、`popover.js`、`title.js`。
- **mock：** `mock/accounts.js`，帳號與收藏端點的模擬，格式依契約。

## 資料載入與預處理

| 檔案 | 產生方式 | 用途 |
|---|---|---|
| `vectors.npy` | 原始資料 | 啟動時整份載入 RAM（約 3.3 GB）；不要對掛載磁碟用 mmap |
| `line_offsets.npy` | `timeline_scan.py` | 依 row 直接讀 payload |
| `v1_ts.npy` | **待新增**（目前只有 `v1_ym.npy`） | 縱向查詢需要秒級時間 |
| labels posting list | 啟動時由 payload 建立，或預存成 `.npz` | 類別篩選 |
| 作者 rows | `build_author_index`（來源是本機 OpenAlex SQLite） | 作者篩選、姓名搜尋 |
| HNSW index | benchmark 的 cache 檔 | 縱向查詢的 ANN |

## 效能預算

| 操作 | 查詢次數 | 主要成本 |
|---|---|---|
| 類別時間軸 | 每年 1 次（重心 + 實體內 top-N） | 實體內的 exact 計算，資料量小 |
| 代表作 | 1 次 + OpenAlex 快取查詢 | 快取未命中時的 API 延遲 |
| 縱向查詢 | 2 次（前、後） | **全部 2.1M 筆上的 range filter**，selectivity 從接近 0% 到接近 100%，最需要 Part C 的方法 |

## 執行方式

```bash
# 一次性準備（在 Final/ 根目錄；Windows 用 .venv\Scripts\activate，Linux/macOS 用 source .venv/bin/activate）
pip install numpy faiss-cpu fastapi uvicorn httpx python-dotenv pydantic anthropic pytest
cp .env.example .env                                   # 填 ANTHROPIC_API_KEY；OPENALEX_API_KEY 選填
python -m app.backend.scripts.prepare_data Dataset/arxiv app/data_cache
python -m app.backend.openalex.crawler --label cs.CL   # 引用證據徽章與重要程度需要；免費、可續抓

# 後端（在 Final/ 根目錄，不是 app/）
uvicorn app.backend.main:app --port 8000

# 前端（在 Final/app/frontend/）
npm install
npm run dev              # http://localhost:5173，/api 代理到 8000
npm run dev:mock         # 不需後端（--mode mock，Windows / Linux 皆可）

# 測試
python -m pytest app/backend/tests -q                   # 需先用 make_subset + prepare_data 建 arxiv_small / data_cache_small
cd app/frontend && npx playwright test                  # mock 版 E2E
cd app/frontend && npx playwright test -c playwright.real.config.js   # 真實後端 E2E（先啟動 uvicorn）
```

後端需在 RAM 足夠（建議 ≥ 16 GB）的本機執行，並能連到 OpenAlex。Windows 可直接執行（`os.pread`、symlink、CRLF 已做相容處理）。

### batch2 補充（2026-12-11）

- **`API_TARGET`：** Vite 的 `/api` 代理目標預設是 `http://localhost:8000`，可以用 `API_TARGET` 改。8000 被其他後端佔用時，就把後端開在別的埠，例如 `API_TARGET=http://127.0.0.1:8010 npx playwright test -c playwright.real.config.js`。
- **`--bypass-lock`：** Vite 8 同一個專案只允許一個 dev server（command lock）。使用者自己開著 `npm run dev` 時，e2e 的 dev server 會起不來，所以兩份 playwright 設定的 webServer 指令都加了 `--bypass-lock`。
- **real e2e 就是 demo 快取的重建工具：** `e2e-real/real.spec.js` 會走完整條 demo 路徑（見 [04](04-application-d.md) §7），發出和簡報時完全相同的請求，所以快取鍵（rows、terms）一定一致。步驟：
  1. 用 `DEMO_OFFLINE=0` 啟動後端，跑一次 real e2e，這次會真的呼叫 Claude，約 0.15–0.2 美元。
  2. 改用 `DEMO_OFFLINE=1` 重啟，再跑一次。`llm_usage.jsonl` 不應新增任何行。
- **pytest 的暫存目錄：** 本機 `%TEMP%\pytest-of-user` 沒有存取權限時，加 `--basetemp=<可寫目錄>`。
