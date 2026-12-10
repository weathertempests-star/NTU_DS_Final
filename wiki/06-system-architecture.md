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

## 後端目錄（建議）

前後端都放在 `Final/app/`：後端在 `app/backend/`，前端在 `app/frontend/`。

```
app/backend/
├── main.py              # 建立 FastAPI app、掛上路由、啟動時載入資料
├── config.py            # 路徑、環境變數（OPENALEX_API_KEY）
├── models.py            # pydantic 回應格式
├── data/
│   ├── store.py         # 載入向量、v1_ts、line_offsets；依 row 讀標題與 metadata
│   └── indexes.py       # labels posting list、作者 rows、排序後的 v1_ts
├── engine/
│   ├── filters.py       # 通用 FastFilter：keyword → posting list，數值 → 排序陣列
│   └── search.py        # SearchStrategy：exact／HNSW + selector／自適應 post-filter
├── services/
│   ├── timeline.py      # 每年篇數、重心、轉向強度、代表作
│   ├── vertical.py      # 縱向查詢（前／後）、去重
│   └── openalex.py      # API client、限速器、重試、SQLite 快取
└── api/
    ├── entities.py
    ├── timeline.py
    └── vertical.py
```

每個函式只做一件事；`engine/` 與 Part C 交件的程式共用同一套邏輯。

## API 端點

| 方法 | 路徑 | 參數 | 回傳 |
|---|---|---|---|
| GET | `/api/health` | — | 載入狀態、資料筆數 |
| GET | `/api/categories` | `q` | 符合的類別代碼與篇數 |
| GET | `/api/authors/candidates` | `name` | OpenAlex 候選作者（ID、名字、機構、論文數、被引數） |
| GET | `/api/timeline` | `entity_type`（`category`／`author`）、`entity_id`、`granularity`（預設 `year`） | 每個時間窗的篇數、轉向強度 |
| GET | `/api/timeline/representatives` | 同上 + `year`、`k`（預設 5）、`n_candidates`（預設 20） | 代表作 + 查詢檢視器資料 |
| GET | `/api/papers/{row}` | — | 單篇 metadata + OpenAlex 重要程度 |
| POST | `/api/vertical` | `seed_row`、`scope`（`all`／`category`／`author`）、`scope_value`、`k`（預設 10） | `before`、`after` 兩個列表 + 兩組查詢檢視器資料 |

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

## 資料載入與預處理

| 檔案 | 產生方式 | 用途 |
|---|---|---|
| `vectors.npy` | 原始資料 | 啟動時整份載入 RAM（約 3.3 GB）；不要對掛載磁碟用 mmap |
| `line_offsets.npy` | `timeline_scan.py` | 依 row 直接讀 payload |
| `v1_ts.npy` | **待新增**（目前只有 `v1_ym.npy`） | 縱向查詢需要秒級時間 |
| labels posting list | 啟動時由 payload 建立，或預存成 `.npz` | 類別篩選 |
| 作者 rows | OpenAlex 對應結果（SQLite 快取） | 作者篩選 |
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
