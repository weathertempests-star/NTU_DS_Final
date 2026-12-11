# Batch 2：Part D 介面迭代（agent 框架、契約、工作包）

> 2026-12-11｜主 agent（統籌）：Claude Code｜計畫：[reports/2026-12-11-part-d-ux-iteration-plan.md](../../../reports/2026-12-11-part-d-ux-iteration-plan.md)（UI 細節以計畫 §2 為準）
>
> 已決定：D1 = 12/15 保留倍數、改用詞並說明限制，12/28 前評估「扣雜訊差距」；D2 = 已開抓；D3 = 免費額度內盡量多抓（背景執行中）；D4 = 轉變卡，**不做** Mermaid 複製。

## 1. 流程與角色

```
Build（5 個平行）              Integrate        Review + Docs（3 個平行）   Fix
 WP-T  後端：轉變詞／時期／比較  ─┐
 WP-L  後端：LLM 結構化輸出     ─┤
 WP-O  後端：OpenAlex 補抓／覆蓋率┼─→ WP-I 整合 ─→ REV-BE、REV-FE（唯讀）─→ WP-F 修正
 WP-FT 前端：時間軸頁           ─┤                WP-D 文件與指標評估
 WP-FV 前端：縱向頁與共用元件    ─┘
```

| 角色 | 做什麼 | 不做什麼 |
|---|---|---|
| 主 agent | 契約、分派、讀回報、最後驗收 | 不寫功能程式 |
| 實作 agent（WP-*） | 只改自己擁有的檔案；寫測試；寫回報 `docs/dispatch/batch2/<WP>.md` | 不改別人的檔案、不改契約 |
| 審查 agent（REV-*） | 讀 diff 與程式，回傳問題清單 | 不改任何檔案 |
| 修正 agent（WP-F） | 逐條確認審查問題是否成立，成立才改 | 不擴大範圍 |

## 2. 所有 agent 共同規則

1. **不 commit、不 push。** 所有改動留在工作樹。
2. **背景抓取不能動：** `app/data_cache/run_crawl.sh` 正在跑 `python -m app.backend.openalex.crawler`（約 30 小時）。不要停止它，也不要刪除或覆蓋 `openalex.sqlite`、`crawl_priority.npy`、`crawl.log`。需要停的程式只停自己啟動的（用自己的 PID）。
3. **全量資料（vectors.npy 3.3 GB）：** Build 階段只有 WP-T 可以載入；Integrate 階段只有 WP-I 可以載入。其他人用小資料或 mock。
4. **付費 API：** Build 階段不打 Claude API（測試一律用 fake）。OpenAlex 只有 WP-O 可以即時查詢，最多 50 次，速率 ≤ 4 次／秒（抓取程式已用掉 25 次／秒，上限 30）。WP-I 可以為 demo 路徑打 Claude API。
5. **連接埠：** 5199（mock e2e）、5198（real e2e）、8000（後端）保留給 WP-I。WP-FT 用 5301，WP-FV 用 5302。需要瀏覽器檢查時，自己建 `app/frontend/playwright.<wp>.config.js`（複製 `playwright.config.js` 改埠號），結束前刪掉。
6. **共用檔案**（`app/frontend/mock/server.js`、`app/frontend/e2e/main.spec.js`）：每次改之前重讀，只做針對性的 Edit，不整檔重寫。`app/frontend/src/api.js` 已由主 agent 加好新端點，不要改它的既有函式。
7. **風格：** 註解與文件用繁體中文，簡潔、沿用現有寫法。前端沿用 `style.css` 的 CSS 變數，深色模式也要正確。
8. **測試：** `python -m pytest app/backend/tests -q` 在你負責的範圍內要全綠；新測試的快取寫到 `tmp_path`，不碰 `app/data_cache/`。前端至少 `npm run build` 通過。
9. **回報格式**（沿用 batch1）：做了什麼／契約以外多出的東西／測試（指令與結果）／已知問題／需要主 agent 處理的事。

## 3. 契約

### C1 時間軸（WP-T 實作；WP-FT 使用）

`GET /api/timeline`：既有欄位不變，新增下列欄位。

```json
{"entity": {...},
 "years": [{"year": 2019, "count": 5392, "incomplete": false,
            "shift": {"obs":…, "null":…, "ratio": 4.425, "p": 0.000999, "prev_year": 2018, "null_sd":…,
                      "level": "major",
                      "terms": {"down": ["recurrent"], "up": ["transformer", "bert", "pre-trained"]}}}],
 "eras": [{"from": 1994, "to": 2014, "label": ["grammars", "statistical"], "vs_prev": null},
          {"from": 2015, "to": 2018, "label": ["neural networks", "recurrent"],
           "vs_prev": {"down": ["parsing", "grammars"], "up": ["neural networks"]}}]}
```

- `level`：`major` = ratio ≥ 3 且 p ≤ 0.01；`moderate` = ratio ≥ 1.5 且 p ≤ 0.05；其他為 `stable`。`shift` 為 null 時沒有 level。
- `terms`：與 `prev_year` 比較，`down` 為前一年較突出的詞，`up` 為當年較突出的詞，每邊 0–3 個。
- 詞的計算：標題去 LaTeX、轉小寫，取單字與雙字詞（兩個都非停用詞且相鄰）。濾掉停用詞（含 approach、method、study、analysis、paper、using、based、via、towards、new、novel 等研究常用詞）、含數字的詞、長度 ≤ 2 的詞。每篇標題同一個詞只算一次。用 log-odds 加 informative Dirichlet prior（prior = 該類別全部標題的詞頻，α₀ = 10）算 z 分數；兩邊合計次數 < 8 的詞不選。
- 選詞規則（要有測試）：(a) 不同時回傳某單字和包含它的雙字詞；(b) 兩個入選單字合起來是同一邊 z > 0 的雙字詞時，改回傳該雙字詞；(c) 結果固定不變；(d) 不含數字。
- `eras`：候選分界為 `level = major` 且不是 incomplete 的年份。依 ratio 由大到小取前 3 個，再依年份排序。會讓任一時期少於 2 年的分界丟掉（保留較早的那個）。時期從第一個有論文的年份到最後一年；沒有分界時只有一個時期。`label` 是該時期相對其他年份最突出的 2 個詞；`vs_prev` 是相對前一時期的 ↓／↑，每邊 ≤ 2 個詞。
- 快取：詞的結果另存（例如 `<cache>/timeline/terms_<type>_<id>_<hash>.json`），鍵含資料簽章、參數與 `TERMS_VERSION`。**不要**改 `services/timeline.py` 的 `CACHE_VERSION`，以免重跑排列檢定。cs.LG（約 12 萬篇）第一次計算的目標是 30 秒內完成。

`GET /api/timeline/compare?entity_type=category&entity_id=cs.CL&a_from=2013&a_to=2016&b_from=2017&b_to=2018`

```json
{"a": {"from": 2013, "to": 2016, "count": 3413}, "b": {"from": 2017, "to": 2018, "count": 6128},
 "terms": {"down": ["statistical machine", "distributional"], "up": ["adversarial", "end-to-end"]}}
```

- 每邊最多 5 個詞，選詞規則同上。`a_to` 必須小於 `b_from`，且每段至少 20 篇，否則回 400；未知類別回 404。

### C2 LLM（WP-L 實作；WP-FT、WP-FV 使用）

各任務改用自己的版本號：`SHIFT_PROMPT_VERSION = "v2"`、`RW_PROMPT_VERSION = "v2"`。relations 與 parse-query 維持 `v1`，讓它們的快取繼續有效。

`POST /api/llm/shift`：請求多一個可選欄位 `terms: {"down": [str], "up": [str]} | null`（每邊 ≤ 5 個、每個 ≤ 60 字元）。它只當提示放進 prompt，並標明是統計訊號、可能有雜訊。

```json
{"headline": "從詞彙資源轉向分散式詞向量",
 "before":     [{"point": "以 WordNet 等詞典資源計算語意距離", "cites": [1, 2]}],
 "after":      [{"point": "以神經網路學習分散式詞向量", "cites": [3]}],
 "continuing": [{"point": "機器翻譯仍是主要應用", "cites": [4]}],
 "cited_rows": [r1, r2, r3, r4], "summary": "純文字版（標題＋各點，含 [k]）",
 "prev_year": 2012, "year": 2013, "model": "…", "source": "live|cache"}
```

- `cites` 是 1 起算的編號，對應 `cited_rows`，依 before → after → continuing 中第一次出現的順序重新編號。
- 驗證（不合格時回饋重試一次，仍不合格就丟掉不合格的點）：headline ≤ 30 字；before、after 各 1–3 點（prompt 要求 2–3 點）；continuing 0–1 點；每點 ≤ 40 字且至少一個合法引用；before 只能引前一年的論文、after 只能引當年的論文。丟掉之後 before 或 after 變成空的，就視為失敗（502 `llm_invalid_output`）。
- 輸出語言跟 `lang`（預設 zh-TW）。技術名詞可保留英文。

`POST /api/llm/related-work`：回應多 `groups: [{"name": "≤ 20 字", "cites": [n, …]}]`。`n` 與 `references[].n` 同一套編號；2–4 組，每篇最多出現在一組。`paragraph`、`references` 不變。

### C3 OpenAlex（WP-O 實作；WP-FT、WP-FV 使用）

`GET /api/openalex/coverage?labels=cs.CL,cs.CV`

```json
{"labels": {"cs.CL": {"total": 38147, "fetched": 38147, "ok": 38147, "coverage": 1.0}}}
```

- `fetched` = status 為 ok 或 not_found 的筆數；`coverage` = fetched / total；類別用 any-label（與時間軸相同）。未知類別略過不回傳。結果快取，最多 30 秒更新一次。

`POST /api/openalex/enrich`，body `{"rows": [int], "seed_row": int | null}`（rows 1–60 筆）：

```json
{"importance": {"123": {"cited_by_count": 5, "percentile": null, "openalex_percentile": null, "source": "openalex"}},
 "evidence": {"123": {"cites_seed": true, "cited_by_seed": null}},
 "fetched": 7, "offline": false}
```

- 沒有紀錄或 status = error 的 row（含 seed）即時用免費的 DOI 端點查，沿用爬蟲的 `parse_work` 與花費檢查。速率 ≤ 5 次／秒，整體逾時 ≤ 15 秒，寫入 `works` 表；SQLite 的 busy timeout ≥ 10 秒，因為背景爬蟲也在寫。
- 遇到花費 > 0：立刻停止、在這個行程內停用即時查詢、記 log。`DEMO_OFFLINE=1` 或沒有網路時不查，回 `offline: true` 與現有資料。`seed_row` 為 null 時 `evidence` 為 null。
- rows 超出範圍回 404；rows 為空或超過 60 筆回 422。

**百分位保護**（`openalex/store.py`）：percentile 只在「v1 年 × first_label」群組的抓取覆蓋率 ≥ 0.9 時計算。覆蓋率 = 該群組中 status 為 ok 或 not_found 的筆數 ÷ 資料集中該群組的總筆數。覆蓋率不足時 percentile 為 null，`importance` 多一個 `group_coverage` 欄位（0–1 或 null）。原本的「母體 ≥ 30」規則保留。

## 4. 工作包

| WP | 擁有的檔案 | 內容 |
|---|---|---|
| **WP-T** | 新 `app/backend/services/terms.py`、`services/timeline.py`（只加 terms／level／eras 的合併，不改排列檢定）、`api/timeline.py`、新 `tests/test_terms.py`、`tests/test_timeline*.py` | C1 全部。完成後用全量資料檢查 cs.CL、cs.CV、cs.LG、stat.ML 的 terms 與 eras，把結果表與明顯的雜訊詞寫進回報；必要時擴充停用詞 |
| **WP-L** | `app/backend/llm/tasks.py`、`api/llm.py`、`tests/test_llm.py` | C2 全部；prompt 要寫明語氣精簡，每點像標題、不寫長句 |
| **WP-O** | `app/backend/openalex/store.py`、新 `openalex/live.py`、新 `api/openalex.py`、新 `tests/test_openalex_live.py`、`tests/test_openalex*.py` | C3 全部；用 `httpx.MockTransport` 測，不連網；最後最多做 50 次真實查詢做煙霧測試 |
| **WP-FT** | `src/views/Timeline.vue`、新 `src/components/ShiftCard.vue`、`ShiftExplainer.vue`、`EraStrip.vue`（或併入 Timeline） | 計畫 §2.1（轉變卡）、§2.2-A、§2.2-B（時期條、tooltip、代表論文標題列）、§2.3-A（三級＋說明卡）、P1 的兩段時間比較（下拉選單即可）。代表論文中 `importance.source = none` 的列呼叫 `api.enrich` 補標章（順序不變）。`QueryInspector` 搬到代表論文清單上方，並傳 `purpose="reps"`。呼叫 `api.shift` 時帶 `cur.shift.terms` |
| **WP-FV** | `src/components/QueryInspector.vue`、新 `src/lib/query.js`、`src/views/Vertical.vue`、新 `src/components/LineageMap.vue`、`src/views/Home.vue`、`src/lib/categories.js` | 計畫 §2.3-B：白話句、條件標籤、「技術細節」收合，props 為 `query`、`purpose`（reps／before／after）、`context`，保留 `data-testid="query-inspector"`。縱向頁：檢視器放到兩欄的標題下；關係判讀完成後顯示脈絡圖（方法前身 → 種子 → 延伸，同問題放下方，點了跳到該論文）；草稿抽屜的段落上方列 `groups`；結果載入後對缺資料的列呼叫 `api.enrich(rows, seed)` 合併標章與證據，失敗時靜默。首頁：用 `api.coverage` 決定「含引用證據」（≥ 0.9）或「引用資料 63%」，取代寫死的 `ready` |
| **WP-I** | 整合需要動到的任何檔案（小修）、`e2e-real/`、截圖 | 見 §5 |
| **WP-D** | `wiki/*.md`、`docs/contracts/part-d.md`（batch2 增補）、新 `reports/2026-12-11-shift-metric-evaluation.md` | 見 §6 |
| **WP-F** | 審查問題涉及的檔案 | 逐條確認後修正，重跑測試 |

mock（`mock/server.js`）：WP-FT 補 C1（terms、level、eras、compare）與 C2 的 shift 回應；WP-FV 補 C2 的 related-work `groups` 與 C3。`e2e/main.spec.js`：WP-FT 改時間軸段（AI 說明改檢查 `ai-headline` 可見、`.cite` ≥ 2）；WP-FV 改首頁與縱向段。

前端測試用的 `data-testid`（新加）：`era-strip`、`shift-explain`（開說明卡的按鈕）、`shift-explainer`（說明卡）、`ai-headline`、`ai-before`、`ai-after`、`compare`、`compare-result`、`lineage`、`draft-groups`、`coverage-chip`。

## 5. WP-I 整合步驟

1. `python -m pytest app/backend/tests -q`、`npm run build`、`npx playwright test`（mock，5199），全部通過。失敗時小修；大問題寫進回報。
2. 用 `DEMO_OFFLINE=0` 啟動真實後端（`uvicorn app.backend.main:app --port 8000`，在 repo 根目錄），記下 PID。依序 GET `/api/timeline` 的 cs.CL、cs.CV、cs.LG、stat.ML，暖好快取（WP-D 要用）。
3. 重建 demo 的 LLM 快取（真的呼叫 Claude）：cs.CL 2013、2015、2019、2020 的 shift（帶 terms）；word2vec（row 400371）在全 arXiv 與只看 cs.CL 兩種範圍的 relations；從 word2vec 縱向結果挑 4 篇做 related-work。把費用記進回報（`app/data_cache/llm_usage.jsonl`）。
4. 用 `DEMO_OFFLINE=1` 重啟後端，跑 `npx playwright test -c playwright.real.config.js`，必要時更新 `e2e-real/real.spec.js` 以符合新介面，並重拍截圖。
5. 停掉自己啟動的後端（用 PID），寫回報 `docs/dispatch/batch2/WP-I.md`，附截圖路徑與 demo 路徑上實際看到的轉變詞與 AI 轉變卡內容。

## 6. WP-D 文件與指標評估

- 更新 wiki：04（F3／F4／F8 的新呈現、轉變卡、時期、兩段比較）、05（抓取優先順序、覆蓋率、百分位保護、enrich）、06（新端點）、07（轉向程度三級、轉變詞演算法、時期規則、倍數受篇數影響）、08（新發現：倍數與篇數的關係，附 cs.LG 數字；轉變詞範例）、10（交付清單狀態）、11（D1–D4，日期 2026-12-11）、README（目前狀態）。`docs/contracts/part-d.md` 末尾加「batch2 增補」，摘錄 C1–C3。
- 評估報告 `reports/2026-12-11-shift-metric-evaluation.md`：讀 `app/data_cache/timeline/` 中 cs.CL、cs.CV、cs.LG、stat.ML 的快取，每類別列出逐年的 n、ratio、obs − null、p；分別依兩種指標列出前 3 名，並和轉變詞對照，看哪一種比較符合詞的變化。最後給出 12/28 報告要不要改用 B 的建議與理由。不改程式。
