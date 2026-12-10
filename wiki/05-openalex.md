# 05 OpenAlex 整合

[← 回首頁](README.md)

## 實作後更正（2026-12-10，以實際請求量測為準）

下面各節若與本節衝突，以本節為準。

- 查單篇用 `/works/doi:10.48550/arXiv.<id>`，費用 0；`/works/arxiv:<id>` 與列表請求每次 $0.0001，搜尋 $0.001。
- 免費 key 每天 $1 額度、每秒 30 次；沒有 key 是每天 $0.10、每秒 10 次。
- `citation_normalized_percentile` 常是 null（`cs.CL` 抽樣約 4 成，word2vec 也是）。重要程度改用自算百分位：同 v1 年份 × 第一個類別內 `cited_by_count` 的排名；群組少於 30 篇不算。
- `cs.CL` 38,147 篇已全部抓到（費用 0），95% 有自算百分位。資料在 `app/data_cache/openalex.sqlite`（不進 git）。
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

| 對象 | 大約數量 |
|---|---|
| `cs.CL` 每年代表作候選 | 29 年 × 20 篇 = 580 篇（每次 100 個 DOI，約 6 次請求） |
| Demo 作者（Yoshua Bengio）的作者搜尋與 works | 數次請求 |
| Demo 種子的縱向查詢結果 | 每個種子 2 欄 × 10 篇 |

預抓後把 `openalex_cache.sqlite` 一起帶到簡報現場。
