# WP-FT 前端：時間軸頁

狀態：已完成，只用 mock 驗證（埠 5301）。WP-T 的 C1 還在進行中，所以還沒對真實後端驗證。沒有 commit。

## 做了什麼

檔案：`src/views/Timeline.vue`（改寫）、新 `src/components/ShiftCard.vue`、`ShiftExplainer.vue`、`EraStrip.vue`；共用檔 `mock/server.js`、`e2e/main.spec.js` 只做了針對性修改。

1. **篇數標示（計畫 §2.2-A）**
   - 圖表標題改成「每年新發表的論文數，以及研究重心的轉變」，上方圖的縱軸改成「當年新論文」。
   - tooltip 第二行改成「新發表 4,800 篇（比前一年 +23%）」。
   - 右上角改成「{選定年} 年新發表 N 篇」與「比前一年 ±X%」，不完整的年份改寫「資料不完整」。總數移到標題下的副標：「共 N 篇・起–迄 年」。
   - 代表論文標題列改成「{年} 年新發表 N 篇」，跟著分頁顯示的年份。
   - 「資料不完整」的註記改由資料產生，不再寫死 2022。
2. **轉向程度三級＋說明卡（§2.3-A）**
   - 用 `shift.level` 分級：明顯轉向用實色柱加 ▲，有變化的不透明度 0.6，平穩的 0.3。沒有 `level` 的舊快取，前端用同一套門檻自己算。
   - 下方圖的縱軸不顯示數字，柱子上也不再寫倍數。虛線 1× 在圖例中標為「巧合水準」。
   - 倍數與 p 值只出現在 tooltip、「以表格檢視」和標題列的 `title` 提示。表格新增「年增」「轉向程度」「轉變詞」三欄。
   - 圖例旁加「怎麼算的？」按鈕（`shift-explain`），點一下就打開 `ShiftExplainer`（`shift-explainer`）。說明卡內容：
     - 兩群點與重心的示意圖。
     - 四步驟；重複次數取 `entity.n_perm`，沒有時用 1,000。
     - 三級門檻表與 p 值的一句說明。
     - 限制框：「論文越多的年份，越容易得到大倍數，所以不同年份的倍數不能直接比大小。」
     - 轉變詞是統計訊號、可能有雜訊。
   - 標題旁的快捷按鈕改成「明顯轉向：2019・↑ transformer」，依倍數取前 3 個 major 年份；沒有 major 時改列 moderate。預設選取的年份照舊是倍數最高的完整年份，所以 e2e-real 期待的 `year=2015` 不受影響。
3. **時期條與轉變詞（§2.2-B）**
   - `EraStrip` 放在圖表上方，左右留白和圖表 grid 相同（52／16 px）。每段寬度 = 年數 ÷ 顯示年數，所以會和年份軸對齊。
   - 每段顯示年份與最多 2 個詞。資料第一年開始、而且超過 4 年的第一段寫成「≤2014」。
   - 圖表用同樣的隔段淡色帶（`--line-strong` 28%），選定年份的色帶疊在上面。
   - 時期條的提示文字有 `vs_prev`（↓／↑）。點一段會把「相鄰兩個時期」帶進比較區、執行比較並捲過去。
   - 首頁帶 `from`／`to` 進來時，時期會被裁到顯示的年份範圍。
   - 轉變詞出現在 tooltip（每個詞不斷行，避免 pre-trained 在連字號處被折開）與代表論文標題列（`shift-line`），例如「2020 明顯轉向 ▲：↓ recurrent neural · lstm → ↑ pre-trained · language models · bert」。
4. **AI 轉變卡（§2.1，D4：不做 Mermaid）**
   - `ShiftCard` 依序顯示：標題（`ai-headline`）、「{前一年} 舊重心 → {當年} 新重心」兩欄（`ai-before`／`ai-after`）、「延續」。
   - 每點的引用編號沿用 `.cite` 樣式：hover 會連動左側論文卡，點擊會切換分頁、捲過去並閃一下；按鈕提示顯示論文標題。
   - 回應沒有 `headline`（舊 v1 快取）時，退回原本的 `CiteText` 摘要。`data-testid="ai-summary"` 保留在外層，e2e-real 不用改。
   - `api.shift` 會帶 `cur.shift.terms`。
5. **兩段時間比較（P1）**
   - 頁面底部的「比較兩段時間」卡（`compare`）有：
     - A／B 起訖年的下拉選單。
     - 「依時期」快捷按鈕（相鄰時期兩兩一組）。
     - 「比較」按鈕（`compare-go`）。A 沒有整段早於 B 時按鈕停用，旁邊會說明原因。
   - 結果（`compare-result`）顯示兩段的年份與篇數，以及 ↓／↑ 詞標籤。
   - 錯誤處理：400 顯示「每段至少要有 20 篇論文，且 A 要早於 B。」，404 顯示找不到類別，其他錯誤可以重試。
   - 預設值：有 2 個以上時期時，用最後兩個時期；否則把顯示的年份對半分。換選定年份不會重設比較結果。
6. **代表論文補標章**
   - 本年與前一年的代表論文中，`importance` 缺少或 `source = none` 的 row 合併成一次 `api.enrich(rows)`（seed 為 null）。
   - 只替換 `importance`，順序不變。換了年份就丟掉結果；失敗時不顯示任何訊息。
7. **QueryInspector**：移到代表論文清單上方（`reps` 的第一個子元素），傳 `purpose="reps"` 與 `context = { shown, rankBy }`，鍵名對齊 WP-FV 的 `lib/query.js`。清單底部原本的「排序方式」說明已刪掉，因為白話句已經涵蓋，只留下「引用資料涵蓋 X% 的候選論文」。

mock（`mock/server.js`）：
- `/timeline` 加入 `level`、`terms`、`eras`、`entity.n_perm`。為了讓 2020 成為時期分界，把 2019 的倍數從 1.4 改成 1.6（變成 moderate），2020 從 2.3 改成 3.4（變成 major）。預設年份仍是 2020。
- 新增 `/timeline/compare`，有 400 與 404 判斷。
- `/llm/shift` 改成 C2 的結構化回應：before 只引 `prev_rows`、after 只引 `rows`，並附 `summary`。
- WP-FV 的 C3 與 related-work 區塊沒有動。

e2e（`e2e/main.spec.js` 時間軸段）新增檢查：
- 「2020 年新發表」。
- `shift-line` 含「2020 明顯轉向」與「↑ pre-trained」，而且不含「×」。
- 時期條含 transformer。
- 說明卡含「論文越多的年份」。
- QueryInspector 是 `reps` 的第一個子元素。
- `ai-headline` 可見；`ai-before` 含 2020，`ai-after` 含「上下文」；`.cite` ≥ 2。
- 點引用後出現 `.paper.flash`。
- 點第二段時期後，比較結果含 2018–2019 與 transformer。

## 契約以外多出的東西

- 新增 `data-testid`：`year-count`（右上角選定年份）、`shift-line`（代表論文標題列的轉向行）、`compare-go`（比較按鈕）。
- 點時期條會帶入比較區；比較區有「依時期」快捷按鈕。
- 轉變卡的引用按鈕提示顯示論文標題（`titles` prop）。
- 前端在缺少 `level` 時自己推算，所以 WP-T 還沒完成時，真實後端也能顯示三級。

## 測試

| 指令（在 `app/frontend/`） | 結果 |
|---|---|
| `npm run build` | 通過（chunk > 500 kB 的警告原本就有） |
| `npx playwright test -c playwright.wp-ft.config.js`（mock、埠 5301，暫時的設定檔，已刪除） | 3 passed（含 WP-FV 的首頁與縱向段） |
| 暫時的額外 spec（埠 5301，已刪除） | 4 passed：① 深色模式 tooltip 內容與截圖 ② 代表論文中 `source = none` 的列補成「被引 12 次」，順序不變，請求是 `{"rows":[400102],"seed_row":null}` ③ compare 回 400 時顯示說明，A／B 重疊時停用按鈕；舊格式 summary 退回 CiteText，有 2 個 `.cite` ④ `?from=2019&to=2021` 時時期裁成 2 段（2019、2020–21），換年份不重設比較結果；760 px 窄版截圖 |
| `pytest` | 沒跑，沒有改後端 |

截圖都看過：淺色全頁、深色＋tooltip、深色 AI 卡、760 px 窄版。時期條與圖表色帶對齊；深色模式顏色正確。

## 已知問題

- 還沒對真實後端驗證。cs.CL 約有 29 個年份，2 年的時期每段約 75 px，詞會被截成「…」，完整內容在提示文字裡。WP-I 驗證時請看一下時期條是否好讀。
- 不完整年份的 `level` 如果是 major，柱上仍會有 ▲；這個年份不會成為時期分界（後端規則）。如果覺得誤導，可以在前端對 `incomplete` 年份隱藏 ▲（一行改動）。
- 快捷按鈕與預設年份仍依倍數排序（D1 = A）。12/28 如果改用 B（obs − null），要改 `ranked` 的排序鍵與說明卡第 4 步。
- `e2e/screenshots/01–04.png`（已追蹤的檔案）被 mock e2e 重新產生，WP-I 會重拍。

## 需要主 agent 處理的事

- WP-I：用真實後端看 cs.CL 2019 的 tooltip，以及時期條上 transformer／language models 的顯示；跑 e2e-real。`ai-summary` 保留在外層，`ai-go` 也照舊，所以 e2e-real 應該不用改，但轉變卡的截圖要重拍。
- WP-D：wiki 04 可以這樣寫：轉向程度三級、說明卡位置（圖例「怎麼算的？」）、時期條可以點、兩段比較在頁面底部。
