# 12/15 簡報工作文件（Part II-D：Research Timeline Explorer／研究時間軸探索器）

## 如何重建（rebuild）

需要 python-pptx（會一併裝 Pillow）與本機 PowerPoint（render 用；本機沒有 LibreOffice）。系統 python 沒有 python-pptx，用 venv：

```powershell
# 1. 建 venv（一次即可；路徑可換成任何地方）
python -m venv C:\Users\user\AppData\Local\Temp\claude\s\636442169959\scratchpad\pptxvenv
C:\Users\user\AppData\Local\Temp\claude\s\636442169959\scratchpad\pptxvenv\Scripts\python.exe -m pip install python-pptx

# 2. 重建 .pptx（會先從 assets/source_*.png 重新裁切 3 張截圖，再寫出 DS-Final-PartD-Presentation.pptx）
cd "D:\MasterDegree\Second Year\DS\Final\presentation"
C:\Users\user\AppData\Local\Temp\claude\s\636442169959\scratchpad\pptxvenv\Scripts\python.exe build_deck.py

# 3. 匯出 PDF 與逐頁 PNG（render/）。先關掉 PowerPoint：腳本結束時會呼叫 Quit()
powershell -NoProfile -ExecutionPolicy Bypass -File .\render.ps1
```

- 改講稿：`notes_zh.py`（（…）內是舞台指示，不念）；改投影片：`build_deck.py`；換截圖：把新的 e2e 截圖覆蓋 `assets/source_02-timeline-2013.png`、`assets/source_03a-vertical-all-llm.png`，版面沒變時裁切框（`build_deck.py` 的 `CROPS`）不用動。
- 講稿字數與時間估計：每頁「念的字」= 去掉第一行【…】與（…）後的文字；估計單位 = 漢字 + 每個英文字 2 + 每個數字位 1，以每分鐘 240 單位換算（§3）。

> 2026-12-13｜make-academic-presentation（Claude Code 路徑，python-pptx）｜使用者要求一次完成：略過確認關卡，確認摘要附在下方與交付回覆。
> 2026-12-13 下午第二輪（修改既有 deck）：介面用詞改版（commit f16b037）後，換新截圖、講稿改用新用詞與 runbook 的點擊路徑、重算時間、封面加講者 placeholder。
> 本資料夾只放簡報相關檔案；不改程式、wiki、README。

**講者姓名（待填）**：來源中沒有講者姓名。封面有獨立文字框「Presenter: [Name]」（shape 名稱 `Presenter placeholder`），簡報前直接在 PowerPoint 改成組員姓名；若要從原始碼改，改 `build_deck.py` 的 `s01_title`。

## 1. Brief

| 項目 | 內容 |
|---|---|
| 目的 | 課程期末簡報（16 分），評分重點：Part D 的**動機、使用者需求、解決的問題**；含現場 demo |
| 受眾 | 授課老師、助教、同學（資料科學背景，熟悉向量搜尋，不一定熟 NLP 史） |
| 時長 | 10 分鐘（目標 9:30，留 30 秒緩衝） |
| 語言 | 投影片英文；speaker notes 繁體中文（台灣用語）口語講稿 |
| 交付 | 可編輯 `.pptx` ＋ 匯出 PDF（課程要求 PDF） |
| `deck_type` | 競賽／系統展示 → 以 `conference-talk` 為底，加 Demo 頁（deck-archetypes「選型提示」） |
| `delivery_mode` | `live-room`（現場投影＋現場操作 demo） |
| 放映機器 | Windows PowerPoint（assumption；本機有 PowerPoint 與 Times New Roman、PMingLiU） |

### 評分項 → 頁面對照（wiki/10 §簡報）

| 評分／檢查項 | 頁 |
|---|---|
| 痛點與使用者需求（動機） | 2、3 |
| 核心概念：實體 × 時間窗 → 代表作 → 種子 → 縱向查詢 | 4 |
| Demo：每個畫面看得到 query、filter、ranked results | 6（現場）、7–8（截圖備援） |
| 至少一個真實發現（cs.CL 2015、2019–20；時期條） | 7、9 |
| 轉向程度只講三級＋「倍數受篇數影響，不比大小」 | 5、11 |
| 為什麼需要快的 filtered search | 10 |
| 限制與下一步 | 11 |
| 輸出 PDF | `presentation/DS-Final-PartD-Presentation.pdf` |

### Assumptions
- A1 放映用 Windows PowerPoint；若改用 PDF 放映，demo 時切到瀏覽器。
- A2 Demo 以 `DEMO_OFFLINE=1` 的快取重播為主（12/12 已重建快取，見 commit db2158b；12/13 擴充，見 docs/demo-runbook.md）；網路或後端失敗時用第 7–8 頁截圖講。
- A3 「使用者需求」來自團隊的設計 persona（wiki/04 §1），**沒有做過使用者訪談**；投影片標為 target users / design assumption，不宣稱訪談結果。
- A4 Demo 點擊路徑是 docs/demo-runbook.md §4（10 分鐘版）中 1:00–6:00 兩段的子集，順序與選項相同（所以全部命中快取）：搜尋框 `cs.CL` + Enter（停在 2015）→「計算方式」→ 點 2013 →「AI 解讀」→ word2vec「查前後研究 →」→「技術細節」→「AI 判讀關係」（全 arXiv）→「只看 cs.CL」再「AI 判讀關係」→ 勾前人研究前 4 篇 →「AI 草擬 related work」。runbook 的 2015／2019／2020「AI 解讀」標為「時間夠才做」；cs.CV（6:00–7:30）與獨立的「技術細節」段（7:30–9:00）略過，後者併入第 4 步。勾選必須在切到「只看 cs.CL」並判讀後，草稿才命中快取（`app/frontend/e2e-real/real.spec.js` 主測試）。
- A5 講稿與投影片用詞以 docs/ui-glossary.md（12/13 改版）為準；投影片英文是說明文字，不逐字翻譯 UI 標籤。

### Content gaps
- G1 講者姓名、組別未在來源中 → 封面放獨立 placeholder「Presenter: [Name]」（見文件開頭），**請自行補上講者姓名**，不得用推測的名字。
- G2 沒有使用者研究或人工相關性評估（E4 只在計畫中）→ 放在限制頁，作為 next step，不補造。
- G3 原型後端用 exact engine（`/api/health` 回 `engine: exact`），Part C 的 FilterRouter 還沒接進 app → 速度頁分開列「app 實測」與「benchmark 實測」，不混為一談。

## 2. Source map

| # | Claim／figure | Source locator |
|---|---|---|
| S1 | 2,138,591 篇 arXiv 標題向量，384 維，all-MiniLM-L6-v2，只編碼標題 | wiki/01-dataset.md 表 1；README §3 |
| S2 | 目標使用者、痛點、解法、為何需要 filtered ANN | wiki/04-application-d.md §1 |
| S3 | 主流程 ①–⑤、查詢定義（centroid N=20、k=10、v1 前／後） | wiki/04 §2、§4 |
| S4 | 轉向程度：obs = 1−cos、1,000 次排列、ratio、p = (1+#)/1,001、三級門檻 | wiki/07 §時間軸指標、§轉向程度 |
| S5 | 倍數隨篇數變大；cs.LG 2021 6.14× vs 2012 3.27×，扣雜訊差距 1.04e-3 vs 11.7e-3（11 倍） | wiki/07；wiki/08 發現 7；reports/2026-12-11-shift-metric-evaluation.md §0 |
| S6 | 轉變詞：log-odds + informative Dirichlet prior（Monroe et al., 2008）；時期以 major 年份切，最多 4 段 | wiki/07 §轉變詞、§時期；wiki/11 |
| S7 | cs.CL 2015 4.83×、2019 4.42×、2020 4.70×、2021 3.06×（major）；1995–2014 1.0–1.9× | wiki/08 發現 1 |
| S8 | cs.CL 時期 ≤2014 grammars·statistical｜2015–18 recurrent neural·deep｜2019–22 language models·transformer | wiki/08 發現 9；截圖 02-timeline-2013 |
| S9 | 兩段比較 2015–18（8,651 篇）→ 2019–22（26,505 篇）↓/↑ 詞 | wiki/08 發現 10；截圖 02-timeline-2013 比較卡 |
| S10 | E7：4 類別前 3 名 12 個名次，倍數 A 有 11 個說得出方法轉變，B 只有 3 個 | wiki/07 E7；shift-metric-evaluation §0.1 |
| S11 | 2013：333 篇（年增 +48%）；代表論文查詢三次實測 2.8 ms（12/12）、1.8 ms（12/13 05:45）、5.0 ms（12/13 17:27）→ 投影片寫 1.8–5.0 ms；word2vec 被引前 1%・45,484 次 | 截圖 02-timeline-2013 三個版本：db2158b（git）、`assets/run-2026-12-13-0545_02-timeline-2013.png`（未 commit 的 05:45 版，僅此一份）、f16b037（= `assets/source_02-timeline-2013.png`） |
| S12 | 轉向解讀 2012→2013 標題「從詞彙資源轉向大規模詞向量」（三個版本相同）；2019「從句子表徵轉向 Transformer 預訓練模型」 | 截圖 02-timeline-2013、02b-timeline-2019 |
| S13 | word2vec 前後研究（全 arXiv）：前人研究 814,595 篇 348 ms（12/12）／161 ms（12/13 05:45）／433 ms（12/13 17:27）；後續研究 1,323,995 篇 170／86.2／289 ms。第 8 頁只寫截圖那一次（433／289 ms，標 one run），第 10 頁寫三次範圍 161–433、86–289 ms。脈絡圖 方法前身 3／延伸／應用 7／同問題・不同方法 6／字面相似 4（未列入） | 截圖 03a-vertical-all-llm 三個版本（同 S11 的三個來源）；耗時是引擎時間（`services/vertical.py` 各回合加總），非快取；12/12 之後 engine 與 search service 沒有改動（git log），三次都是 exact engine |
| S14 | related-work 草稿分組大綱 3 組 | 截圖 05-draft-drawer；wiki/04 §7 |
| S15 | Benchmark 1,000 題 k=10：A 1.0000／43.3 ms；B 0.3250／1.97 ms；C FilterRouter 1.0000／1.22 ms（p95 4.24） | wiki/02 §實測結果（2026-12-10） |
| S16 | OpenAlex：免費單筆 DOI 端點；全量抓取 2,100,442 ok、2 not found、0 error、cost 0（另 38,147 篇 cs.CL 先前已抓）→ 全部 2,138,591 篇查過 | `app/data_cache/crawl.log` 最後 summary；commit db2158b 訊息；wiki/05 |
| S17 | 百分位只在「v1 年 × first_label」群組覆蓋率 ≥ 0.9 時顯示 | wiki/05 §百分位保護；wiki/11 |
| S18 | LLM claude-opus-5-5、schema 驗證＋重試一次、before 只引前一年／after 只引當年、SQLite 快取、DEMO_OFFLINE=1 離線重播。**12/13 起畫面不再標示模型、OpenAlex、快取**（ui-glossary §5）→ 第 10 頁分成「畫面上能核對」與「背後（畫面未標示）」；被引排名 ≥ 90% 規則仍在（`openalex/store.py` `COVERAGE_MIN = 0.9`），只是覆蓋率不再顯示 | wiki/06 §LLM 任務；wiki/11；docs/ui-glossary.md §5 |
| S19 | 限制：stat.ML 2021 23.98× 交叉列出（2018–20 89–95% 同掛 cs.LG；2021 −59%） | wiki/08 L12；shift-metric-evaluation §2.4 |
| S20 | 限制：標題字面相似（Attention Is All You Need → A Random Attention Model, econ.EM, 0.648）；轉變詞雜訊（截斷三字詞、含數字詞被濾掉） | wiki/08 L2、L13 |
| S21 | 作者時間軸未實作；E4 人工評估只在計畫 | wiki/README 狀態表；wiki/04 §7；wiki/07 E4 |
| S22 | 截圖（第 7、8 頁） | `app/frontend/e2e-real/screenshots/` 02-timeline-2013、03a-vertical-all-llm 的 **f16b037 版**（12/13 17:27，新用詞，無頁尾與模型／快取行）。Adapted：裁切；原圖副本 `assets/source_*.png`（與 f16b037 的 blob hash 相同）。裁切框（px）：時間軸圖卡 (44,180,1236,746)、轉向解讀卡 (716,764,1236,1090)（原本 1143；移除卡片底部兩行後變矮）、脈絡圖卡 (40,740,1240,1530)；與舊版相同框位，由舊裁切在舊原圖中逐像素比對得出 |
| S23 | 介面用詞（講稿與投影片說明） | docs/ui-glossary.md §2、§6；docs/demo-runbook.md §4 舊→新對照 |
| S24 | Demo 點擊路徑與快取範圍 | docs/demo-runbook.md §4；`app/frontend/e2e-real/real.spec.js`（主測試的點擊順序，勾選 4 篇的時機） |

## 3. 逐頁 plan

| # | 頁型 | 標題（title_mode = finding-led／adaptive） | takeaway | 主要證據（source） | visual | C | 刪減順位 | 時間 |
|---|---|---|---|---|---|---|---|---|
| 1 | Title | Research Timeline Explorer | 一句話定位；講者 placeholder | S1 | type-led cover | C1 | — | 0:25 |
| 2 | Hook / Problem | A keyword search returns a list, not a history | 新進研究者的三個問題，清單答不了 | S2 | split contrast | C1 | — | 0:45 |
| 3 | Problem → needs | Four user needs drive four design decisions | N1–N4 ↔ 功能 ↔ demo 位置 | S2、S3、S6、S18 | table | C1 | — | 1:00 |
| 4 | Method overview | One flow: field → timeline → year → seed → lineage | 每個畫面＝查詢向量＋filter→排序結果 | S3 | pipeline diagram | C1 | — | 0:40 |
| 5 | Method detail | A "turn" = the topic centroid moved more than chance | 排列檢定＋三級＋限制 | S4、S5、S6 | 4-step diagram + level table | C1 | — | 1:00 |
| 6 | Demo | Live demo: cs.CL → 2013 → word2vec → before / after | 5 步（runbook 子集，A4）＋fallback | S11–S14、S23、S24 | scenario sequence | C1 | — | 2:05（講 1:30＋操作 0:35） |
| 7 | Demo fallback | The timeline shows when cs.CL turned | 截圖＋英文標註 | S8、S11、S12、S22 | annotated screenshot | C2 | 2 | 0:03（demo 順利翻過）／0:30（demo 失敗） |
| 8 | Demo fallback | word2vec's lineage, found among 2.1M papers | 截圖＋英文標註（耗時只寫截圖那一次） | S13、S22 | annotated screenshot | C2 | 1 | 0:03／0:30 |
| 9 | Result | cs.CL turned twice: neural (2015), then transformer (2019 on) | 真實發現＋跨類別檢查 | S7–S10 | era strip + compare terms | C1 | — | 0:50 |
| 10 | Feasibility / evidence | Each click runs filtered searches over 2.1M titles | app 三次實測範圍、benchmark、畫面上可核對 vs 背後來源 | S13、S15–S18 | table + text | C1 | — | 1:00 |
| 11 | Limitation | What the prototype cannot claim yet | 5 條限制與下一步 | S5、S19–S21 | three-column table | C1 | — | 1:00 |
| 12 | Takeaway + Q&A | From a list to a history | 三點總結 | — | 3 cards | C1 | — | 0:25 |
| 13 | References | References | D3 集中引用 | source map | list | C1 | — | 0:03（不念） |

### 時間估計（2026-12-13 第二輪，依 notes_zh.py 計算；未排練）

方法：念的字 = 每頁講稿去掉第一行【…】與（…）舞台指示；漢字逐字計，英文字 ×2、數字每位 ×1（數字念成中文時音節較多，大數字仍略低估），合計為「單位」，以 240 單位／分鐘換算。Demo 另加 35 秒操作（切視窗、輸入、點擊、捲動、勾選約 15 個動作，扣掉邊講邊點的重疊）。

| 頁 | 漢字 | 英文字 | 數字位 | 單位 | 估計 |
|---|---|---|---|---|---|
| 1 | 85 | 6 | 0 | 97 | 0:24 |
| 2 | 167 | 2 | 0 | 171 | 0:43 |
| 3 | 215 | 8 | 6 | 237 | 0:59 |
| 4 | 158 | 2 | 4 | 166 | 0:42 |
| 5 | 206 | 7 | 10 | 230 | 0:58 |
| 6 Demo | 269 | 21 | 43 | 354 | 1:28 講＋0:35 操作 = 2:04 |
| 7（備援） | 60 | 10 | 40 | 120 | 順利 0:03／失敗 0:30 |
| 8（備援） | 95 | 3 | 20 | 121 | 順利 0:03／失敗 0:30 |
| 9 | 139 | 12 | 32 | 195 | 0:49 |
| 10 | 171 | 19 | 36 | 245 | 1:01 |
| 11 | 176 | 15 | 33 | 239 | 1:00 |
| 12 | 85 | 6 | 0 | 97 | 0:24 |
| 13 | 0 | 0 | 0 | 0 | 0:03（翻頁） |

- **主路徑（現場 demo 順利，7–8 翻過）：約 9:12（551.7 秒）**，距 10:00 留 48 秒。
- Demo 一開始就失敗（第 6 頁約 20 秒交代，改講 7–8 全文）：約 8:22。
- runbook 的選做步驟（2015／2019／2020 各按一次「AI 解讀」）約加 20–25 秒 → 約 9:35，超過 9:30 目標，只在前面超前時做。
- 超時時的刪減順序：先略過選做步驟，再把第 10 頁右欄縮成一句，最後把第 11 頁第四條併進第五條。
- 前一版宣稱 9:35 是用固定每頁分鐘數估的；依實際講稿字數重算其實約 11 分（2,630 單位），這一輪已刪減到 2,272 單位。

## 4. 本次採用選項（確認摘要）

**Deck header**：10 分鐘課程期末簡報（Part II-D 系統展示），`deck_type = conference-talk`＋Demo（競賽／系統展示規則），`live-room`；輸出可編輯 .pptx＋PDF，Claude Code 以 python-pptx 1.0.2 製作（scratchpad venv），PowerPoint（本機）匯出 PDF 與逐頁 PNG 做 QA。

**頁序表**：見 §3（13 頁）。

| 選項 | 值 | 理由 |
|---|---|---|
| `deck_type` | `conference-talk` + Demo | 選型提示：競賽或系統展示；評分表逐項對到頁面（§1） |
| `delivery_mode` | `live-room` | 現場投影＋操作 |
| `visual_preset` | `technical-systems` | 系統展示、pipeline 與架構頁多；藍灰與 app 本身的藍色一致 |
| `title_mode` | `adaptive`（論證頁用 finding-led，導覽頁 short-scope） | 評分重視「解決什麼問題」，標題直接講結論；不發明結論 |
| D1 | 不適用（非論文簡報）；單層標題＋小型 section kicker | D1 只適用 paper-review 類 |
| `density` | `lean`（第 10、11 頁為 `standard`） | 現場講述；限制頁需保留數值 |
| 字型 | latin **Times New Roman**；ea **PMingLiU（新細明體）** | D2 預設；放映機為 Windows PowerPoint。投影片本文為英文，中文只在 notes 與截圖 |
| `min_visible_font_pt` | 18 | D6 預設 |
| `min_diagram_font_pt` | 14 | D6 預設（只用於 diagram 內次要說明） |
| `cover_mode` | `light` | 無模板 |
| D3 來源 | References 集中在第 13 頁；不加逐頁 footer | D3 |
| **D4 notes（覆寫）** | 每頁寫繁中（台灣用語）口語講稿 | 使用者明確要求 |
| D5 頁碼 | 原生 sldNum（slidenum field），封面不顯示 | D5 |

## 5. Style contract

```yaml
style_contract:
  resolved:
    visual_preset: technical-systems
    delivery_mode: live-room
    density: lean            # slides 10–11 standard
    title_mode: adaptive
    min_visible_font_pt: 18
    min_diagram_font_pt: 14
    cover_mode: light
  fonts:
    latin: Times New Roman
    ea: PMingLiU             # Windows PowerPoint；本機已安裝 mingliu.ttc
    presenter_machine: Windows PowerPoint (assumption)
    local_render: PowerPoint 16 (COM export) — 與放映環境相同，無替換
    exceptions:
      - app 截圖內文字（中文 UI、Noto Sans 系字型，不可編輯）
  sizes_pt: {cover_title: 44, kicker: 18, slide_title: 30, body: 20-22, table: 18, diagram_node: 18-20, diagram_note: 14-16, caption: 18, slide_number: 18}
  colors:  # technical-systems tokens
    background: "#F4F6F8"
    primary_text: "#18222B"
    primary_accent: "#254F68"
    secondary_text: "#58636C"
    component_fill: "#BCCBD4"   # 一律加 border
    component_border: "#647A88"
    tint: "#E8F0F4"
    inverse_text: "#FFFFFF"
    extra: {warning_accent: "#D55E00"}  # Okabe–Ito；只用於 ≥18pt 粗體標籤與框線（3.5:1 對背景），並一律搭配文字標示
  chart_series: none（無原生圖表；時間軸以 app 截圖呈現）
  overrides:
    - D4 notes：使用者要求繁中講稿
  unverified: []
```

## 6. QA 紀錄：第一輪（2026-12-13 上午）

### 技術 QA（build）

| 項目 | 結果 | 依據 |
|---|---|---|
| Render 環境 | pass | 本機無 LibreOffice／pdftoppm；改用本機 PowerPoint 16（COM：`render.ps1`）匯出 PDF 與逐頁 PNG（`presentation/render/`）。與放映環境（Windows PowerPoint）相同 |
| python-pptx | 注意 | 系統 python 沒有 python-pptx；在 scratchpad 建立 venv 安裝 python-pptx 1.0.2（使用者指定 python-pptx 路徑）。重建 deck 需自備 python-pptx |
| Overflow／裁切 | pass（第 3 輪） | 第 1 輪：第 4 頁標籤疊框、第 5 頁說明框溢出；第 2 輪：第 4 頁第 5 框貼底、第 8 頁註腳換行出頁 → 皆已修正並重 render |
| 字型（OOXML） | pass | slides 上 254 個 run 全為 latin Times New Roman＋ea PMingLiU；theme major／minor 改為 Times New Roman／PMingLiU；layout／master 殘留 `buFont Arial`（未使用的預設 placeholder，無可見文字） |
| 字型（render） | pass，附例外 | PDF 內嵌 TimesNewRomanPSMT／BoldMT、PMingLiU、**CambriaMath**：PowerPoint 對數學符號（∋、∧、≤、≥ 等）自動用 Cambria Math 補字形，屬符號 fallback 例外 |
| 字級下限 | pass | 可見文字 ≥ 18 pt；唯一例外第 4 頁 diagram 內查詢說明 16 pt（≥ 14 pt 的 diagram 下限）。截圖內文字為不可編輯原圖（例外），重點已用 18 pt 英文標註重述 |
| 頁碼（D5） | pass | 第 2–13 頁各有 1 個 sldNum placeholder＋slidenum field，封面無；PowerPoint 動態驗證：副本刪第 2 頁並把第 6 頁移到第 2 位後，該頁顯示「2」。field 已驗證（PowerPoint） |
| Notes（D4 覆寫） | pass | 13／13 頁有繁中講稿（使用者要求） |
| 對比 | pass（計算值引自 style-presets） | 本文 #18222B／#F4F6F8、Secondary #58636C 5.48:1 以上、白字／#254F68 8.76:1；#D55E00 只用於 ≥ 18 pt 粗體與框線（≥ 3.51:1）並附文字標示 |
| PDF | pass | 13 頁，`DS-Final-PartD-Presentation.pdf` |

### 流程內 review：Truth 與 Argument gates（情境 a）

判定：**conditional pass**（無 P0；P1 已修；Delivery 的 timing 為 `limited`，沒有排練紀錄）。

| # | 嚴重度 | 位置 | 發現 | 處理 |
|---|---|---|---|---|
| R1 | P1（已修） | 第 8、10 頁 | 延遲只取 12/12 一次執行（348／170 ms），但 12/13 重跑為 161／86.2 ms，單一數字會誇大或低估 | 改列兩次執行的範圍，標「2 runs」；講稿同步 |
| R2 | P1（已修） | 第 9 頁標題 | 「transformer (2019–20)」與同頁「2019、2020、2021 major」不一致 | 改為「transformer (2019 on)」 |
| R3 | P2（已修） | 第 3 頁 N2、講稿 | 「citation percentile (OpenAlex)」易誤解為 OpenAlex 欄位；實際是用 OpenAlex 被引數自算的同年同類別百分位 | 改寫 |
| R4 | P2（已修） | 第 10 頁 | benchmark 的 filter 與 app 不同（課程 query、update date），不可直接比 | 標「course queries」，並分開兩張表；「Next: plug FilterRouter into the app」 |
| R5 | P2（已修） | 第 7 頁 | AI 卡 headline 為中文原文的英譯 | 加註 (translated) |
| R6 | P2（保留） | 第 2–3 頁 | 使用者需求來自設計 persona，沒有訪談 | 第 3 頁註明「not from a user study」，第 11 頁列為限制與 next step |
| R7 | P2（保留） | 第 7–8 頁 | 截圖內為中文 UI 小字 | 英文 18 pt 標註重述關鍵數值；現場 demo 為主 |
| Delivery | limited | 全稿 | 估計 9:35，demo 3:00 含 5 步驟，偏緊；未排練 | 講稿標明 demo 順利時第 7–8 頁快速帶過；建議排練一次並照 docs/demo-runbook.md（另一個 agent 撰寫中）暖機 |

Truth gate：pass（所有數值對到 source map；作者時間軸未實作已寫在第 11 頁；「match the neural and transformer waves」標為 our reading）。Argument gate：pass（評分三重點：動機第 2 頁、需求第 3 頁、解決的問題第 4、12 頁；限制第 11 頁）。

### 注意（第一輪交付時；第二輪已處理）
- ~~簡報期間另一個 agent 重跑了 e2e-real，截圖已變動~~ → 第二輪改用 f16b037 的截圖；05:45 版原圖改名為 `assets/run-2026-12-13-0545_*.png`，只作為第 10 頁三次實測範圍的證據。
- 講者姓名未填（G1）→ 封面已有 placeholder，仍待填。

## 7. QA 紀錄：第二輪（2026-12-13 下午，介面用詞改版後）

### 變更摘要（逐頁）

| 頁 | 變更 |
|---|---|
| 1 | 加獨立文字框「Presenter: [Name]」（`Presenter placeholder`）；講稿改用產品名「研究時間軸探索器」與「類別」 |
| 3 | N2「citation percentile」→「citation rank」（UI：被引排名）；N3 demo 欄「Earlier / later work」（前人／後續研究）；N4 改為「query line + technical details (filter JSON); every AI point cites a paper [n]」，demo 欄「shift interpretation」（轉向解讀） |
| 6 | 移除已不存在的「citation evidence」徽章；步驟改成 runbook 路徑（搜尋框 cs.CL + Enter 停在 2015、Calculation method、AI shift reading、earlier / later work、cs.CL only 後再判讀並勾前 4 篇）；kicker ~3 min → ~2 min |
| 7 | 兩張裁切換成 f16b037 版（計算方式、隨機基準、論文數、轉向解讀；無「AI 生成…」與模型／快取行）；標註改「AI shift reading」，加「click a number to jump to it」 |
| 8 | 脈絡圖換新裁切（無「依 AI 解讀的關係排列」）；表格改為截圖那一次的 433／289 ms（*This one run；範圍見第 10 頁）；欄名 Earlier／Later；關係標籤「extensions / applications」「literal look-alikes」 |
| 10 | 表格改三次實測範圍 1.8–5.0、161–433、86–289 ms（3 runs）；右欄由「Evidence the user can check」改為「On screen, the user can check」＋「Behind it (not labeled on screen)」，避免暗示畫面會顯示 OpenAlex、覆蓋率或模型名稱 |
| 11 | 「Same-category scope; AI tags literal look-alikes」；「UI notes the terms may be noisy」（UI 已不寫「統計訊號」） |
| 13 | AI 條目改列三項 AI 功能；截圖與耗時來源改為 Dec 13 截圖、Dec 12–13 三次執行 |
| 講稿 | 全部改用新用詞（類別、轉向程度、論文數、計算方式、隨機基準、代表論文、轉向解讀／AI 解讀、查前後研究 →、前人研究／後續研究、技術細節、篩選條件、AI 判讀關係、脈絡圖、延伸／應用、字面相似、AI 草擬 related work、用詞變化）；demo 照 runbook（A4）；刪減約 14% 字數（§3 時間估計） |

### 技術 QA（build）

| 項目 | 結果 | 依據 |
|---|---|---|
| Render 環境 | pass | 本機 PowerPoint 16（COM，`render.ps1`）；render 前確認 PowerPoint 沒有開著（腳本會 Quit） |
| python-pptx | pass | 新建 venv `scratchpad\pptxvenv`，python-pptx 1.0.2、Pillow 13.0.0 |
| 截圖用詞 | pass | 三張裁切逐張目視：無舊標籤（怎麼算的？、當年新論文、巧合水準、✦ AI 解讀、依 AI 解讀的關係排列）、無頁尾、無「claude-opus-5-5・來自快取」、無覆蓋率註腳 |
| 數值對截圖 | pass | 第 7 頁 ▲ 2015／2019／2020／2021、時期條、轉向解讀標題；第 8 頁 814,595／1,323,995、433／289 ms、3／7／6／4；第 10 頁三次範圍：皆以原圖全解析度裁切核對（S11、S13） |
| Overflow／裁切 | pass（第 4 輪 render） | 第 1 輪：第 3 頁註腳貼表格、第 6 頁「1994–2022」斷行、第 8 頁「· 7」孤立行尾、第 10 頁手打項目符號無懸掛縮排、第 13 頁日期在連字號斷行 → 改 row_h、縮短文字、不換行空白、改粗體引導詞、日期改寫，重 render 後全頁乾淨 |
| 字型（OOXML） | pass | slides 259 個 run 全為 latin Times New Roman＋ea PMingLiU；theme1（slide master）major／minor = Times New Roman／PMingLiU；theme2 是 notes master 的 theme（Calibri），notes 的 run 都明確設了 Times New Roman／PMingLiU，不影響投影片；layout／master 殘留 `buFont Arial`（未使用的預設 placeholder） |
| 字型（render） | pass，附例外 | PDF 內嵌 TimesNewRomanPSMT、TimesNewRomanPS-BoldMT、PMingLiU、CambriaMath（∋、≤、≥、× 等符號 fallback，同第一輪例外） |
| 字級下限 | pass | 可見文字 ≥ 18 pt；16 pt 只出現在第 4 頁 diagram 內查詢說明（14 個 run，≥ 14 pt 的 diagram 下限）；截圖內文字為原圖例外 |
| 頁碼（D5） | pass | 第 2–13 頁各 1 個 sldNum placeholder＋slidenum field，封面無；PowerPoint 動態驗證：副本刪第 2 頁、把原第 10 頁移到第 2 位後顯示「2」，References 顯示「12」 |
| Notes（D4 覆寫） | pass | 13／13 頁有繁中講稿 |
| 對比 | pass（沿用 style-presets 計算值） | 無新顏色；新增的封面 placeholder 用本文色 #18222B |
| PDF | pass | 13 頁，`DS-Final-PartD-Presentation.pdf` |

### 流程內 review：Truth 與 Argument gates（第二輪，只看變更頁與講稿）

判定：**pass（Truth、Argument）**；Delivery 的 timing 仍為 `limited`（只有字數估計，沒有排練紀錄）。

| # | 嚴重度 | 位置 | 發現 | 處理 |
|---|---|---|---|---|
| R8 | P1（已修） | 第 10 頁右欄 | 標題「Evidence the user can check」下列出 OpenAlex、覆蓋率規則、模型名稱與快取，但 12/13 起畫面已不標示這些，等於承諾 UI 沒有的東西 | 分成「On screen」與「Behind it (not labeled on screen)」；講稿同步 |
| R9 | P1（已修） | 第 6 頁表格、講稿 | 「citation evidence」徽章已從首頁移除；舊點擊路徑在「全 arXiv」就勾 4 篇，與快取不符（草稿快取是在「只看 cs.CL」判讀後勾） | 改成 runbook 路徑（A4） |
| R10 | P1（已修） | 第 8、10 頁 | 新截圖的耗時（433／289 ms、5.0 ms）超出原本的兩次範圍 | 第 8 頁只寫截圖那一次並標 one run；第 10 頁改三次範圍；三個來源都在 S11、S13 |
| R11 | P2（已修） | 第 10 頁講稿 | 「代表論文不到 5 毫秒」與 5.0 ms 的那一次矛盾 | 改「大約 2 到 5 毫秒」 |
| R12 | P3（已修） | 第 10 頁 | 「citation evidence on each result」：代表論文清單只有被引標章，沒有引用證據 | 改「citation badges, seed-citation evidence」 |
| R13 | P3（已修） | 第 7、8 頁講稿 | demo 失敗時念的備援稿寫「剛才」、「下一頁再講」（範圍其實在第 10 頁） | 改寫 |
| Delivery | limited | 全稿 | 主路徑估計 9:12，留 48 秒；未排練 | §3 時間估計、刪減順序；建議依 runbook 暖機後計時排練一次 |

Truth gate：pass（所有變更的數值都逐一對回全解析度原圖或 git 版本；第 8 頁單次值與第 10 頁範圍分開標示；「被引排名 ≥ 90%」規則對回 `COVERAGE_MIN = 0.9`）。Argument gate：pass（評分項對照表 §1 不變；第 10 頁的可信度論點改成畫面上真的看得到的東西）。
