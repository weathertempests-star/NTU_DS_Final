# 05 OpenAlex 整合

[← 回首頁](README.md)

## batch2 更新（2026-12-11）

下面各節若與本節衝突，以本節為準。

### 全量抓取（D2、D3）

- **背景程式：** `app/data_cache/run_crawl.sh` 背景執行 `python -m app.backend.openalex.crawler --rows-file app/data_cache/crawl_priority.npy --rps 25 --batch-size 500`。
  - 依優先順序抓全部 2,138,591 筆。只用免費的單筆 DOI 端點；遇到花費就以 exit 2 停止；其他錯誤等 60 秒後續抓，最多 40 次。
  - **不要停它，也不要刪除 `openalex.sqlite`、`crawl_priority.npy`、`crawl.log`。**
- **D3 = 免費額度內盡量多抓：** 單筆 DOI 查詢費用為 0，所以全量也不花錢。速率上限是免費 key 的每秒 30 次：爬蟲設 25 次（實測約 21 次），即時補抓 4 次。
- **優先順序（`crawl_priority.npy`）：**

| 段 | 內容 | 列數 | 扣掉已抓的 cs.CL 後要抓 |
|---|---|---|---|
| 1 | 首頁建議的 cs.CV、cs.LG、stat.ML（any-label） | 189,688 | 178,294 |
| 2 | 其餘 cs、stat、eess（累計） | 515,367 | 477,220（累計） |
| 3 | 其他全部 | 2,138,591 | 2,100,444（累計） |

- **進度快照（2026-12-11 17:42 台北，唯讀查 `openalex.sqlite`）：**
  - 85,152 筆，全部 ok；not_found 0、error 0，費用 0。
  - 依目前速度推估（約每秒 21 筆）：cs.CV 覆蓋率 18:00 前後到 0.9；cs.LG、stat.ML 約 19:10–19:25 到 0.9；cs／stat／eess 約 12/11 23:20 抓完；全量約 12/12 20:45 抓完（爬蟲自己估 1,625 分鐘）。

| 類別 | 已抓／總數 | 覆蓋率 |
|---|---|---|
| cs.CL | 38,147／38,147 | 1.000 |
| cs.CV | 49,104／82,771 | 0.593 |
| cs.LG | 21,524／120,711 | 0.178 |
| stat.ML | 6,801／56,138 | 0.121 |

### 覆蓋率端點

`GET /api/openalex/coverage?labels=cs.CL,cs.CV` → `{"labels": {"cs.CL": {"total", "fetched", "ok", "coverage"}}}`

- fetched 是 status 為 ok 或 not_found 的筆數，coverage = fetched ÷ total。類別用 any-label，與時間軸相同。
- 未知類別略過；`labels` 為空時回 `{"labels": {}}`；超過 200 個類別回 422。結果最多 30 秒更新一次。
- 首頁用它決定標籤：
  - ≥ 0.9：「含引用證據」。
  - 0 到 0.9 之間：「引用資料 63%」（無條件捨去）。
  - 0：「尚無引用資料」。
  - 請求失敗時不顯示標籤。

### 百分位保護（`openalex/store.py`）

- **條件：** 要同時滿足兩項才計算自算百分位：「v1 年 × first_label」群組的抓取覆蓋率 ≥ 0.9（`COVERAGE_MIN`），以及原本的母體 ≥ 30。
  - 覆蓋率 = 群組中 ok 或 not_found 的筆數 ÷ 資料集中該群組的總筆數。not_found 算進覆蓋率，但不算進母體；error 兩邊都不算。
- **原因：** 只補抓畫面上的幾篇時，母體會偏向「相似結果」，百分位會失真。
- **`group_coverage`：** `importance` 多這個欄位（0–1，或 null），**只出現在 `source = "openalex"` 的紀錄**。`source = "none"` 的紀錄維持原本 4 個鍵。
- **影響：** cs.CL 有百分位的論文從 95.8% 降到 79.6%。原因是 first_label 不是 cs.CL 的交叉列出論文，所在群組還沒抓完。抓完後會回升。
- **標章提示：** 只有「被引 N 次」、沒有百分位的標章，提示會寫「同年、同類別的論文只抓到 X% 的引用資料，暫不計算被引排名」。

### 即時補抓（`openalex/live.py`、`POST /api/openalex/enrich`）

body `{"rows": [int], "seed_row": int | null}`（rows 1–60 筆）→ `{"importance", "evidence", "fetched", "offline"}`

- **查詢對象：** 只查沒有紀錄或 status = error 的 row，種子先查。沿用爬蟲的 `fetch_one`、`parse_work` 與花費檢查。
- **速率與逾時：** 每秒 4 次、4 條連線；網路階段整體逾時 12 秒，沒查完的 row 略過。
- **寫入：**
  - 只寫 ok／not_found，不會覆蓋爬蟲已寫入的 ok／not_found。
  - busy timeout 10 秒；寫入失敗只記 WARNING。
  - `fetched` = 這次實際寫入的筆數。
- **停用條件：** 遇到花費 > 0，或整個行程累計超過 3 次回應缺少費用標頭時，立刻停止，並在這個行程內停用即時查詢。
- **`offline: true` 的三種情況：** `DEMO_OFFLINE=1`；已停用；沒有網路後的 60 秒冷卻期。
- **錯誤回應：** rows 為空或超過 60 筆回 422；rows 或 seed_row 超出範圍回 404；`seed_row` 為 null 時 `evidence` 為 null。
- **實測：** 真實 OpenAlex 煙霧測試 26 次，費用 0。縱向頁「全 arXiv」範圍的 20 篇補抓後都是 source = openalex；再呼叫一次時 `fetched = 0`。

## 實作後更正（2026-12-10，以實際請求量測為準）

下面各節若與本節或上一節衝突，以較新的為準。

- 查單篇用 `/works/doi:10.48550/arXiv.<id>`，費用 0；`/works/arxiv:<id>` 與列表請求每次 $0.0001，搜尋 $0.001。
- 免費 key 每天 $1 額度、每秒 30 次；沒有 key 是每天 $0.10、每秒 10 次。
- `citation_normalized_percentile` 常是 null（`cs.CL` 抽樣約 4 成，word2vec 也是）。重要程度改用自算百分位：同 v1 年份 × 第一個類別內 `cited_by_count` 的排名；群組少於 30 篇不算。
- `cs.CL` 38,147 篇已全部抓到（費用 0），95% 有自算百分位（batch2 加上百分位保護後暫時降到 79.6%，見上節）。資料在 `app/data_cache/openalex.sqlite`（不進 git）。
- 引用證據：用 `referenced_works` 判斷「引用了種子」「被種子引用」。

## 用途

| 用途 | 使用的 OpenAlex 資料 |
|---|---|
| 同名作者確認 | `/authors?search=` 的候選作者與 OpenAlex author ID |
| 重要程度 | work 的 `citation_normalized_percentile` |

取得方式：**REST API，依需求查詢 + 本機快取**（不下載完整 snapshot）。OpenAlex 資料為 CC0 授權。

## API 存取（2026 年規則）

| 項目 | 內容 |
|---|---|
| API key | 自 2026-02-13 起**必須**帶 API key；免費，到 openalex.org 建帳號後於 `openalex.org/settings/api` 取得 |
| 帶法 | 參數 `api_key=YOUR_KEY` |
| 額度 | 免費 key 每日預算 1 美元；所有使用者每秒最多 100 個請求 |
| 成本 | 列表（list）請求比單筆貴；每個回應的 header `X-RateLimit-Cost-USD`、`X-RateLimit-Remaining-USD` 會顯示花費與剩餘額度 |
| 批次 | `filter=doi:A|B|C`，一次最多 100 個 DOI |
| 查額度 | `GET /rate-limit?api_key=...` |

安全：key 放在環境變數 `OPENALEX_API_KEY` 或 `.env`（加入 `.gitignore`），**不要寫進程式碼或交給 TA 的檔案**。這把 key 同時是 openalex.org 的登入憑證，更換 key 會登出其他裝置。

網路：專案分析用的 Linux VM 連不到 `api.openalex.org`。OpenAlex 相關程式要在本機（Windows／macOS）直接執行。

## 重要程度：`citation_normalized_percentile`

| 欄位 | 意義 |
|---|---|
| `value` | 0–1，依「作品類型 × 出版年 × 子領域」正規化後的被引百分位 |
| `is_in_top_1_percent` | 是否在前 1% |
| `is_in_top_10_percent` | 是否在前 10% |

選它的原因：已經依年份與領域正規化，舊論文與新論文可以公平比較（`cited_by_count` 會偏向舊論文）。介面上顯示為標章：「前 1%」、「前 10%」，或百分位數字。缺值時顯示「無資料」。

## arXiv → OpenAlex work 比對

OpenAlex 不能直接用 arXiv id 查詢。`doi:` 篩選會同時比對 work 本身與各個 location（版本）的 DOI，所以可以用 arXiv 的 DOI 查到 work。

| 順序 | 方法 | 查詢 | 備註 |
|---|---|---|---|
| 1 | arXiv DOI | `filter=doi:10.48550/arXiv.<id>|...`（每次 ≤ 100） | `<id>` 先依 [01](01-dataset.md) 的規則還原；舊式 id 的 DOI 格式**待實測** |
| 2 | payload 的 `doi` | 同上 | 已發表版本的 DOI；前 10 萬筆中約 61% 有值 |
| 3 | 標題搜尋 | `/works?search=<標題>&filter=publication_year:<Y-1>-<Y+1>` | 只用於代表作候選等少量論文；正規化後標題完全相同才採用 |

**第 0 步（必做）：先實測覆蓋率。** 隨機抽 1,000 篇，記錄每種方法的命中率、比對錯誤率與花費，結果寫進報告。覆蓋率太低時再調整順序。

每筆比對結果要記錄 `match_method`（`arxiv_doi`／`doi`／`title`／`none`），方便除錯與報告。

## 同名作者流程

```
使用者輸入姓名
   → GET /authors?search=<姓名>&select=id,display_name,display_name_alternatives,works_count,cited_by_count,last_known_institutions,counts_by_year
   → 介面列出候選：名字、別名、最近機構、論文數、被引數、近年活躍年份
   → 使用者選定一位（得到 author ID，例如 A50xxxxxxxx）
   → GET /works?filter=authorships.author.id:<ID>&per_page=200&cursor=*（分頁取完）
   → 由每個 work 的 DOI／arXiv location 對應回本資料集的 row
   → 這些 row 就是該作者時間軸的資料
```

- 以 OpenAlex 的對應結果為準。本資料集中「名字相符但對應不到」的論文不列入，只在提示中顯示數量。
- 本資料集只到 2022-10，該作者之後的論文不會出現。
- `counts_by_year` 只涵蓋最近十年，活躍年份以對應到的 row 為準。
- `select` 能選哪些欄位（是否只能選第一層）**待實測**。

## 快取設計（SQLite：`openalex_cache.sqlite`）

| 資料表 | 主要欄位 | 說明 |
|---|---|---|
| `works` | `arxiv_id`（PK）、`row`、`openalex_id`、`percentile`、`top1`、`top10`、`cited_by_count`、`match_method`、`fetched_at` | 對應不到也要存（`match_method = none`），避免重複查詢 |
| `author_search` | `query`（PK）、`response_json`、`fetched_at` | 候選作者清單 |
| `author_works` | `author_id`、`arxiv_id`、`row` | 作者 → 本資料集 rows |

流程：先查快取 → 沒有才打 API → 寫回快取。

## 錯誤處理

| 情況 | 處理 |
|---|---|
| HTTP 429 或 5xx | 等待 1、2、4、8、16 秒後重試，最多 5 次；失敗寫入 log |
| 超過每日額度 | 只用快取；介面顯示「重要程度暫時無法更新」 |
| 速度 | 自己限制在每秒 10 個請求以下，所有執行緒共用同一個限速器 |

## 簡報前的預抓（避免現場斷線）

> 2026-12-11：已改成全量背景抓取（見最上方 batch2 更新），下表只留作參考。簡報當下不要讓爬蟲還在寫入，否則百分位可能在中途改變、代表論文跟著換掉。

| 對象 | 大約數量 |
|---|---|
| `cs.CL` 每年代表作候選 | 29 年 × 20 篇 = 580 篇（每次 100 個 DOI，約 6 次請求） |
| Demo 作者（Yoshua Bengio）的作者搜尋與 works | 數次請求 |
| Demo 種子的縱向查詢結果 | 每個種子 2 欄 × 10 篇 |

預抓後把 `openalex_cache.sqlite` 一起帶到簡報現場。
