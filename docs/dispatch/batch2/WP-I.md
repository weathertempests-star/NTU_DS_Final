# WP-I 整合

狀態：§5 的 5 個步驟都做完了。後端測試、前端 build、mock e2e、real e2e（live 與 DEMO_OFFLINE=1）全部通過。Claude API 實際花費 **0.1748 美元**（6 次呼叫）。沒有 commit。

**最重要的一件事：** demo 用的 LLM 快取，等背景抓取跑完後要再重建一次，否則 12/15 離線簡報時 2020 和 2013 的 AI 轉變卡很可能讀不到快取。原因與做法見「需要主 agent 處理的事」第 1 點。

## 做了什麼

1. **測試全綠（§5-1）**
   - pytest：237 passed、1 skipped。
   - `npm run build`：通過。
   - mock e2e（5199）：3 passed。
2. **真實後端與時間軸快取（§5-2）**
   - 8000 埠已被 PID 26936 佔用。這是今天 02:07 啟動的舊版 uvicorn，不是我開的，依規則沒有停它。
   - 所以我用 `DEMO_OFFLINE=0` 在 **8010** 啟動後端：啟動器 PID 35604，uvicorn PID 23984。
   - 依序 GET `/api/timeline` 的 cs.CL、cs.CV、cs.LG、stat.ML，四個都回 200。WP-T 已經寫好的排列檢定與 terms 快取都命中，cs.CL 第一次請求 3 秒，其他各 0 秒。
   - 順便檢查了 `/timeline/compare`（正常 200；A、B 對調時回 400）、`/openalex/coverage`、`/openalex/enrich`。
3. **重建 demo 的 LLM 快取（§5-3）**
   - 把 `e2e-real/real.spec.js` 改寫成走完整的 demo 路徑，以 live 模式跑一次，由前端發出和簡報時完全相同的請求，所以快取鍵（rows、terms）一定一致。路徑如下：
     - cs.CL 2015、2019、2020、2013 的轉變卡（帶 `cur.shift.terms`）
     - word2vec（row 400371）在「全 arXiv」與「只看 cs.CL」兩種範圍的關係判讀
     - 從 cs.CL 範圍挑 4 篇做 related-work
   - 新增 6 次呼叫：shift 4 次、relations 1 次（全 arXiv）、related-work 1 次。cs.CL 範圍的 relations 是 v1 舊快取，直接命中。
   - 6 次都是第一次嘗試就通過，沒有觸發驗證重試。
4. **離線驗證（§5-4）**
   - 停掉自己的 live 後端，以 `DEMO_OFFLINE=1` 在 8010 重啟：啟動器 PID 4596，uvicorn PID 35444。
   - 再跑一次 real e2e：1 passed，用時 10.7 秒。`llm_usage.jsonl` 維持 17 行，沒有新增，表示全部命中快取。
   - 截圖已重拍。
5. **收尾（§5-5）**
   - 停掉自己啟動的 4 個行程：35604、23984、4596、35444。
   - 背景爬蟲（PID 27012）沒有動。8000 埠上的舊後端也沒有動。

## 整合時的小修（契約以外）

| 檔案 | 改動 | 原因 |
|---|---|---|
| `app/frontend/vite.config.js` | 代理目標改成 `process.env.API_TARGET \|\| 'http://localhost:8000'` | 8000 被別人的後端佔用。預設行為不變 |
| `playwright.config.js`、`playwright.real.config.js` | webServer 指令加 `--bypass-lock` | 使用者開著 `npm run dev`（PID 10120，5173 埠）時，Vite 8 的 command-lock 會讓 real e2e 的 dev server 起不來。mock 模式目前沒擋，但一起加上 |
| `e2e-real/real.spec.js` | 改寫成新介面與完整 demo 路徑（見下）；整頁截圖前先捲回頂端 | 舊的寫法檢查 `ai-summary` 文字，而且只涵蓋 2013 與 cs.CL 範圍。另外，固定的頂列原本會疊在整頁截圖的中段 |
| `src/components/EraStrip.vue` | 時期標籤 `.era-l` 從單行省略改成最多兩行 | cs.CL 共 29 年，2015–18、2019–22 兩段太窄，原本只看得到「recurrent neural · …」「language models · …」，現在兩個詞都看得到 |
| `src/components/ImportanceBadge.vue` | 「被引 N 次」（沒有百分位）的標章加 `title`：`group_coverage < 0.9` 時說明「同年、同類別的論文只抓到 X% 的引用資料，暫不計算被引排名」 | WP-O 建議的提示，解釋為什麼有些論文排在後面 |

real e2e 新的檢查項目包括：
- 首頁 cs.CL 的 `coverage-chip` 是「含引用證據」。
- `era-strip` 含 transformer。
- `year-count` 寫「新發表」，2013 年是 333 篇。
- `shift-line` 寫「明顯轉向」、不含「×」；2019 年含 transformer。
- `shift-explainer` 可以打開。
- 4 個年份都有 `ai-headline`，`ai-before`、`ai-after` 都有點，`.cite` ≥ 2。
- `compare-result` 有出現。
- 兩種範圍都有 `rel-legend` 和 `lineage`。
- `draft-groups` 有出現。

後端與前端之間的契約差異都已逐條確認，前端都能正確處理，不需要改：
- `eras[].count`：前端自己算 n。
- 只有一個時期時 `label` 是 `[]`。
- `compare` 在 from > to 時回 400：前端本來就先擋，錯誤訊息也對得上。
- `headline` 過長會截斷。
- `groups` 可能是 `[]`：前端用 `v-if` 隱藏。
- Vertical 呼叫 enrich 時把種子放進 rows：後端接受，回 200。
- `group_coverage` 只出現在 source = openalex 的 importance。
- `offline` 欄位：前端不用它。

## 測試

| 指令 | 結果 |
|---|---|
| `python -m pytest app/backend/tests -q -p no:cacheprovider --basetemp=<scratchpad>/pt_wpi/run1` | 237 passed, 1 skipped（44.9 s） |
| `npm run build`（改完 EraStrip、ImportanceBadge 後重跑） | 通過；只有原本就有的 >500 kB chunk 警告 |
| `npx playwright test`（mock，5199，改完後重跑） | 3 passed |
| `API_TARGET=http://127.0.0.1:8010 npx playwright test -c playwright.real.config.js`，`DEMO_OFFLINE=0` | 1 passed（41.0 s），新增 6 次 LLM 呼叫 |
| 同上，`DEMO_OFFLINE=1`（改完 spec 後跑兩次） | 1 passed（12.7 s、10.7 s），0 次 LLM 呼叫 |
| 臨時 spec：cs.CV、cs.LG、stat.ML 時間軸（真實後端，跑完已刪除） | 3 passed，沒有 pageerror |

截圖（`app/frontend/e2e-real/screenshots/`）：
- 首頁：`01-home.png`、`01b-home-search.png`
- 時間軸：`02a-timeline-2015.png`（含說明卡）、`02b-timeline-2019.png`、`02c-compare.png`、`02-timeline-2013.png`
- 縱向頁：`03a-vertical-all-llm.png`（全 arXiv 的脈絡圖）、`03-vertical-vector.png`、`04-vertical-llm.png`
- 草稿抽屜與深色模式：`05-draft-drawer.png`、`06-vertical-dark.png`、`07-timeline-dark.png`

mock e2e 也重新產生了 `app/frontend/e2e/screenshots/01–04.png`。

## demo 路徑上實際看到的內容

**時期（eras）：**

| 類別 | 時期 |
|---|---|
| cs.CL | ≤2014 grammars · statistical │ 2015–18 recurrent neural · deep │ 2019–22 language models · transformer |
| cs.CV | ≤2014 wavelet · sparse │ 2015–16 convolutional · dictionary │ 2017–20 deep · convolutional │ 2021–22 transformer · contrastive |
| cs.LG | ≤2016 clustering · matrix │ 2017–19 deep · adversarial │ 2020–22 federated · graph neural |
| stat.ML | ≤2016 sparse · matrix │ 2017–20 deep · neural │ 2021–22 causal · offline |

**cs.CL 各年的轉變詞（shift.terms），也就是送給 LLM 的提示：**

| 年份 | 等級 | 倍數 | ↓ | ↑ |
|---|---|---|---|---|
| 2013 | 有變化 | 1.59× | （無） | speech recognition · neural |
| 2015 | 明顯轉向 | 4.83× | word representations · grammar · logic | neural · deep · embedding |
| 2019 | 明顯轉向 | 4.42× | recurrent neural · code-mixed · rnns | transformer · bert · pre-trained |
| 2020 | 明顯轉向 | 4.70× | neural · embeddings · question | transformers · self-supervised · multilingual |

**兩段比較：**
- cs.CL 2013–16 → 2017–18：↓ statistical · distributional semantics · recurrent neural · compositional · topic；↑ adversarial · transfer · end-to-end · neural machine · generation。
- 前端預設的 2015–18 → 2019–22：↓ recurrent neural · convolutional · deep · statistical · memory；↑ language models · transformer · pre-trained · pre-training · generation。

**AI 轉變卡（claude-opus-5-5，SHIFT v2）：**

- **2012 → 2013「從語言模型加速轉向大規模詞向量」**
  - 舊重心：NPLM 訓練加速：noise-contrastive estimation [1]／n-gram 模型與詞彙替代搜尋演算法 [2]／WordNet 與 Roget 詞庫的語意距離、詞彙鏈 [3][4]
  - 新重心：Skip-gram 與 negative sampling 高效詞向量 [5][6]／詞向量空間線性映射用於機器翻譯 [7]／Hellinger PCA 簡化詞嵌入計算 [8]
  - 延續：共現矩陣譜方法與詞庫式語意度量 [9][10][8]
- **2014 → 2015「從向量空間語義轉向端到端神經網路」**
  - 舊重心：Paragraph Vector 與詞彙形態組合表示／Bayesian 模型、對偶分解等結構化推論／基於詞-上下文矩陣的 VSM 詞彙蘊含
  - 新重心：LSTM、CNN 等深度神經架構全面普及／注意力與記憶網路用於 QA 與 NLI／字元級語言模型與詞典定義嵌入
  - 延續：從詞到句子的分散式語義表示學習
- **2018 → 2019「從句子表徵轉向Transformer預訓練模型」**
  - 舊重心：通用句子表徵學習與SentEval評測／NLI與跨語言XNLI評測資料集／僅用單語語料的無監督機器翻譯
  - 新重心：超越BERT的預訓練目標：XLNet、UniLM／BERT領域適應與多任務微調／深層Transformer語言模型取代LSTM
  - 延續：NLI等語言理解基準評測
- **2019 → 2020「從預訓練目標設計轉向分析、跨語言與成本」**
  - 舊重心：新預訓練目標：XLNet 排列式自迴歸、UniLM／領域與多任務適應：SciBERT、知識蒸餾／深層 Transformer 語言模型用於語音辨識
  - 新重心：BERT 表徵分析：句向量各向異性、mBERT 翻譯資訊／跨語言基準與多語模型：XGLUE、XLM-R／可解釋性與訓練成本：WT5 解釋生成、成本概覽
  - 延續：以 BERT 類預訓練模型為核心基礎

各點都很短，像標題。4 個 headline 都是「從 X 轉向 Y」。沒有引錯年份的情況（沒有觸發重試）。

**關係判讀：**
- 全 arXiv 範圍共 20 篇：方法前身 3、延伸 7、同問題 6、只是字面相似 4。脈絡圖正常顯示。

**related-work 草稿：**
- 選了 4 篇：Turney & Pantel、Two Step CCA、Collobert et al.、NCE。
- 分組大綱 3 組：Count-based vector space models [1][2]／Neural word representations [3]／Efficient neural model training [4]。

**首頁覆蓋率標章**（當時的數字）：cs.CL「含引用證據」（100%）、cs.CV 49%、cs.LG 15%、stat.ML 10%。

**縱向頁的 enrich：**
- 全 arXiv 範圍的 20 篇，enrich 之後都是 source = openalex。
- 再呼叫一次時 `fetched = 0`，表示沒有重複查詢。
- 有 9 篇有引用證據。

## 費用（`app/data_cache/llm_usage.jsonl` 第 12–17 行）

| 時間（UTC） | 任務 | 輸入 tokens | 輸出 tokens | 費用 |
|---|---|---|---|---|
| 09:33:39 | shift 2015 | 5,030 | 285 | $0.0258 |
| 09:33:44 | shift 2019 | 4,935 | 261 | $0.0250 |
| 09:33:49 | shift 2020 | 4,853 | 319 | $0.0258 |
| 09:33:53 | shift 2013 | 4,905 | 291 | $0.0254 |
| 09:34:05 | relations（全 arXiv） | 7,639 | 1,115 | $0.0529 |
| 09:34:13 | related-work | 2,368 | 524 | $0.0200 |
| **合計** | 6 次 | 29,730 | 2,795 | **$0.1748** |

單價依 Opus 5.5：輸入每百萬 token 4 美元、輸出 20 美元。之後每重建一次 demo 快取，約花 0.15–0.2 美元，耗時 45 秒。

## 已知問題

1. **代表論文會隨抓取進度改變，demo 快取會失效。**
   - 代表論文的做法是：先取 20 篇候選，再依被引百分位重排，取前 5 篇。
   - WP-O 的百分位保護規定：「v1 年 × first_label」群組的覆蓋率要 ≥ 0.9 才計算百分位。目前跨類別論文（first_label 不是 cs.CL）多半沒有百分位，所以排在最後。
   - 等這些群組抓到 0.9，它們就會有百分位，可能擠進前 5 名。前 5 名一變，shift 請求的 rows 就變了，快取跟著失效。實測如下：

   | 年份 | 會變動的候選 | 結果 |
   |---|---|---|
   | 2020 | row 1395683（cs.CR，"Extracting Training Data from Large Language Models"，被引 4,525） | 幾乎確定會擠進前 5，**2020 卡失效** |
   | 2012 | row 390978（physics.soc-ph，被引 198；第 5 名只有 28） | 很可能擠進前 5，2013 卡的 prev_rows 跟著變，**2013 卡失效** |
   | 2015、2019 | cs.LG 的候選（被引 76、43；第 5 名是 248、230） | 大概不會進前 5 |
   | 2018 | 沒有待定的候選 | 穩定 |

   - 爬蟲的 ETA 約 1,628 分鐘，預計 12/12 晚上跑完。跑完後要照「需要主 agent 處理的事」第 1 點重建一次。
2. **轉變詞仍有雜訊。** 例如 2019 的 ↓ 有 code-mixed、rnns，2020 的 ↓ 有 question，cs.CL 的時期標籤有截斷的「recurrent neural」。這些 WP-T 都已記錄；AI 轉變卡沒有被這些詞帶偏。
3. **stat.ML 2021 的倍數 23.98** 主要反映類別組成改變（cs.LG 交叉列出的論文大量減少），不是主題轉向。但它仍是 stat.ML 的時期分界（2021–22 causal · offline），交給 WP-D 寫進限制。
4. **e2e 截圖都會被重新產生。** mock e2e 會改寫 git 追蹤的 `e2e/screenshots/01–04.png`；real e2e 會改寫 `e2e-real/screenshots/`，這次另外新增了 4 張：02a、02b、02c、03a。
5. **8000 埠一直被舊版後端（PID 26936）佔用。** 使用者在 5173 開的 dev server 透過它看到的是舊程式：沒有 eras，也沒有 `/timeline/compare`。這不影響我的驗證，但使用者自己瀏覽時會看到舊介面，直到重啟為止。

## 需要主 agent 處理的事

1. **抓取跑完後（約 12/12 晚上）、12/15 之前，重建一次 demo 快取。** 在 repo 根目錄執行：

   ```bash
   DEMO_OFFLINE=0 python -m uvicorn app.backend.main:app --port 8010   # 8000 空著時可用 8000，並省略 API_TARGET
   cd app/frontend && API_TARGET=http://127.0.0.1:8010 npx playwright test -c playwright.real.config.js
   # 停掉後端，改用 DEMO_OFFLINE=1 重啟，再跑一次同樣的 playwright 指令；llm_usage.jsonl 不應新增任何行
   ```

   - 簡報當下不要讓爬蟲還在寫入。否則百分位可能在簡報中途改變，代表論文跟著換掉。
2. **請使用者重啟 8000 的舊後端**（PID 26936，不是 agent 啟動的）。重啟後 5173 的 dev server 才會看到 batch2 的新欄位。
3. **WP-D 要寫進文件的內容：**
   - `API_TARGET` 環境變數與 `--bypass-lock`。
   - real e2e 現在就是 demo 快取的重建工具。
   - 第 1 點的快取失效風險。
   - 本回報的 demo 內容可直接引用為範例。
4. **REV-FE 請看：** 我對 `EraStrip.vue`（兩行標籤）與 `ImportanceBadge.vue`（無百分位時的提示）做的小修。
