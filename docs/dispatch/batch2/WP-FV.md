# WP-FV 前端：縱向頁與共用元件

做了什麼：
- `src/lib/query.js`（新）：`describeFilter(filter)` 把 Qdrant 風格 filter 轉成條件標籤（`and` 攤平；`labels match value/any` → 類別；`v1_ts range` → 「2013 年」「2013–2016 年」「首次上傳早於／晚於 YYYY-MM-DD」，時間用 UTC，與後端 `ts_years` 相同；`or`、`not`、`rows`、未知欄位也有對應文字）。`describeQuery(query, purpose, context)` 產生白話句片段與純文字 `text`；`inferPurpose(query)` 在沒給 purpose 時由 `vector`（centroid／seed）與時間方向推斷；另有 `fmtDate`、`fmtMs`。
- `QueryInspector.vue`：改成一句白話加條件標籤，例如「在 [只看 cs.CL][首次上傳早於 2013-01-16] 的 2,116 篇中，取標題與種子最相似的 10 篇・2.8 ms」；代表論文為「在 [cs.CL][2013 年] 的 333 篇中，取最接近當年主題重心的 20 篇，再依被引排名排序」。原本的查詢向量、filter JSON（改為排版過的 `<pre>`）、eligible、k、回合數、引擎、耗時收進「技術細節」。props：`query`、`purpose`（reps／before／after，可省略）、`context`（可省略，鍵為 `shown` 實際列出篇數、`rankBy` 'importance'|'similarity'）。保留 `data-testid="query-inspector"`（現在是外層 div，永遠可見）；另加 `query-line`、`query-tech`、`query-filter`。只傳 `query` 的舊用法照常運作（Timeline 目前的呼叫會推斷成 reps）。
- `Vertical.vue`：
  - 檢視器移到兩欄標題下方，傳 `purpose=before|after` 與 `context.shown`。欄標題右側只留「N 篇有引用證據」（「從 N 篇中找出」已併進白話句）。
  - 關係判讀完成（`relOn && relState === 'done'`）後，在圖例下方顯示 `LineageMap`。
  - 草稿抽屜在段落上方列出 `groups`（分組大綱，`data-testid="draft-groups"`），編號 hover 會同步標亮參考文獻；對不上 `references[].n` 的編號會略過，沒有 groups 時不顯示。複製內容不變。
  - 補抓：每次結果載入後呼叫 `api.enrich(rows, seed_row)`。送出的 rows 是 `importance.source === 'none'` 的列；種子本身沒資料時，送出種子和全部結果列，因為所有證據都要重算。合併規則：importance 有資料才覆蓋；evidence 逐欄用新值，新值為 null 時保留舊值。用 token 丟掉換範圍或重新載入前的舊回應，失敗時靜默。工具列顯示「補抓引用資料中…」，補到資料時顯示「已即時補上 N 篇的引用資料」（`enrich-note`）。
- `LineageMap.vue`（新）：依關係判讀排成「方法前身 → 種子 → 延伸／應用」，「同問題・不同方法」放下方，「只是字面相似」不列入，只顯示篇數。組內依時間排序；每篇顯示年份、與種子的時間差，有引用證據時加「✓ 引用」。hover 與時間軸縮圖、清單連動。點一篇會捲到清單中的那篇並閃一下；如果那篇被「只看有引用證據的」藏起來，會先取消篩選。窄螢幕改成直排，箭頭轉向。不另外呼叫 LLM。testid：`lineage`、`lineage-method_precursor`、`lineage-extension`、`lineage-same_problem`、`lineage-node`。
- `Home.vue` + `categories.js`：拿掉寫死的 `ready: true`。首頁載入時呼叫 `api.coverage(FEATURED 的類別)`，由 `coverageChip()` 決定標籤：≥ 0.9 為「含引用證據」，0 到 0.9 之間為「引用資料 63%」（無條件捨去，<1% 顯示「<1%」），等於 0 為「尚無引用資料」。查不到或請求失敗時不顯示標籤。tooltip 寫出抓到的篇數與總數（`coverage-chip`）。
- `mock/server.js`：related-work 回應加上 `groups`（把選取的論文對半分成兩組，只選 1 篇時只有一組），並補 `model`、`source`。新增 `/openalex/coverage`（cs.CL 100%、cs.CV 63%、cs.LG 0%；未知類別略過）和 `/openalex/enrich`（rows 空或超過 60 筆回 422，未知 row 回 404；400102 補上「被引 12 次、group_coverage 0.42、沒有百分位」，其他列的 evidence 回 null，不會蓋掉既有證據）。
- `e2e/main.spec.js`：只改首頁段與縱向段。首頁檢查 coverage-chip 的兩種文字；縱向頁檢查白話句（全 arXiv、首次上傳早於）、技術細節中的 filter JSON、enrich 補上的「被引 12 次」、脈絡圖（方法前身 2 篇，點了之後清單有 `.paper.flash`）、切到 cs.CL 後的「只看 cs.CL」，以及 `draft-groups`。

契約以外多出的東西：
- mock 的 `/vertical` 現在依 `scope=category` 在 filter 加上 `labels` 條件（與後端 `build_filter` 相同，時間條件在前）。改動前 mock 的 filter 不管範圍都沒有類別條件，「只看 cs.CL」無法測。這不在 README 分給 WP-FV 的 mock 範圍（C2 groups＋C3）內，但只改了兩行。
- 種子沒有資料時，enrich 的 `rows` 會包含 seed row 本身，用來更新種子的標章。C3 沒有禁止這樣做，但請 WP-O／WP-I 確認後端能接受。
- 新增的 testid：`query-line`、`query-tech`、`query-filter`、`enrich-note`、`lineage-node`、`lineage-<relation>`。

測試：
- `npm run build`（app/frontend）：通過，exit 0。bundle 超過 500 kB 的警告原本就有。
- `npx playwright test`，用暫時的 `playwright.wpfv.config.js`（埠 5302，mock，outputDir 另外指定）：3 passed。當時的 Timeline 已含 WP-FT 進行中的改動，也一起通過。跑完已刪除暫用設定、`e2e-wpfv/` 和 `test-results-wpfv/`。
- 視覺檢查：暫用 spec 拍了首頁、縱向兩欄（技術細節展開）、脈絡圖、草稿抽屜，各有淺色與深色，另拍 420px 窄版的脈絡圖。標籤、脈絡圖、分組大綱在深色模式下都正確。截圖只放在 scratchpad，沒有進 repo。
- `lib/query.js`：前端沒有單元測試框架，所以用 scratchpad 的 node 腳本驗證 9 項斷言，全部通過。驗證內容包括 reps、before、after 的句子與標籤順序，`gte` 推斷為 after、`lte` 推斷為 before，`or`、`not`、整年區間、`rows`，k 不超過 eligible，以及 eligible 為 null 時顯示「—」。
- 沒有改後端，所以沒有跑 pytest。

已知問題：
- 跑 e2e 會覆寫已進 git 的 `e2e/screenshots/01~04.png`（目前在工作樹中顯示為已修改）。WP-I 會重拍，所以沒有還原。
- enrich 只補「沒有 OpenAlex 紀錄」的列。有紀錄、但 `referenced_works` 為空而造成的 evidence null，即時查也補不回來，這是資料本身的限制。
- Timeline 代表論文下方的「排序方式：先取最接近該年語意重心的 20 篇…」和新的白話句重複。那段屬於 WP-FT，請它搬動檢視器時一併拿掉。
- 還沒對真實後端的 `/openalex/coverage`、`/openalex/enrich`（WP-O）和 related-work `groups`（WP-L）驗證過，只用 mock 測過。

需要主 agent 處理的事：
- **Vite 專案鎖：** 同一個專案已經有一個 Vite dev server 時（例如 WP-FT 的 5301），第二個 `vite --strictPort` 會因為 `vite:command-lock` 啟動失敗。我的暫用設定加了 `--bypass-lock` 才跑起來。WP-I 在 5199 或 5198 跑 e2e 時，如果別人的 dev server 還開著，也會遇到同樣的問題。
- 請轉告 WP-FT：QueryInspector 的 `context` 鍵是 `{ shown, rankBy }`。代表論文傳 `purpose="reps"`、`:context="{ shown: shown.results.length }"`，句尾會多「，列出前 5 篇」；不傳也能用。
- WP-I 整合時，請用真實後端看一次：首頁 cs.CV、cs.LG、stat.ML 的標籤會隨抓取進度變化；縱向頁「全 arXiv」範圍中非 cs.CL 的結果會被補上標章。
