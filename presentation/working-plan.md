# 12/15 簡報工作文件（Part II-D：Research Timeline Explorer）

> 2026-12-13｜make-academic-presentation（Claude Code 路徑，python-pptx）｜使用者要求一次完成：略過確認關卡，確認摘要附在下方與交付回覆。
> 本資料夾只放簡報相關檔案；不改程式、wiki、README。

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
- A2 Demo 以 `DEMO_OFFLINE=1` 的快取重播為主（12/12 已重建快取，見 commit db2158b）；網路或後端失敗時用第 7–8 頁截圖講。
- A3 「使用者需求」來自團隊的設計 persona（wiki/04 §1），**沒有做過使用者訪談**；投影片標為 target users / design assumption，不宣稱訪談結果。

### Content gaps
- G1 講者姓名、組別未在來源中 → 封面只寫課程與日期；**請自行補上講者姓名**。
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
| S11 | 2013：333 篇（+48%），代表作查詢 1.8 ms（12/13）／2.8 ms（12/12）；word2vec 被引前 1%、45,484 次 | 截圖 02-timeline-2013：HEAD db2158b 版（12/12）與工作目錄版（12/13 05:45，另一個 agent 重跑 e2e-real 產生） |
| S12 | AI 卡 2013 headline「從詞彙資源轉向大規模詞向量」；2019「從句子表徵轉向 Transformer 預訓練模型」 | 截圖 02-timeline-2013、02b-timeline-2019 |
| S13 | word2vec 縱向查詢（全 arXiv）：前 814,595 篇 161 ms（12/13）／348 ms（12/12）、後 1,323,995 篇 86.2／170 ms；投影片寫兩次範圍；脈絡圖 前身 3／延伸 7／同問題 6／字面相似 4 | 截圖 03a-vertical-all-llm 兩個版本；wiki/04 §7 |
| S14 | related-work 草稿分組大綱 3 組 | 截圖 05-draft-drawer；wiki/04 §7 |
| S15 | Benchmark 1,000 題 k=10：A 1.0000／43.3 ms；B 0.3250／1.97 ms；C FilterRouter 1.0000／1.22 ms（p95 4.24） | wiki/02 §實測結果（2026-12-10） |
| S16 | OpenAlex：免費單筆 DOI 端點；全量抓取 2,100,442 ok、2 not found、0 error、cost 0（另 38,147 篇 cs.CL 先前已抓）→ 全部 2,138,591 篇查過 | `app/data_cache/crawl.log` 最後 summary；commit db2158b 訊息；wiki/05 |
| S17 | 百分位只在「v1 年 × first_label」群組覆蓋率 ≥ 0.9 時顯示 | wiki/05 §百分位保護；wiki/11 |
| S18 | LLM claude-opus-5-5、schema 驗證＋重試一次、before 只引前一年／after 只引當年、SQLite 快取、DEMO_OFFLINE=1 離線重播 | wiki/06 §LLM 任務；wiki/11 |
| S19 | 限制：stat.ML 2021 23.98× 交叉列出（2018–20 89–95% 同掛 cs.LG；2021 −59%） | wiki/08 L12；shift-metric-evaluation §2.4 |
| S20 | 限制：標題字面相似（Attention Is All You Need → A Random Attention Model, econ.EM, 0.648）；轉變詞雜訊（截斷三字詞、含數字詞被濾掉） | wiki/08 L2、L13 |
| S21 | 作者時間軸未實作；E4 人工評估只在計畫 | wiki/README 狀態表；wiki/04 §7；wiki/07 E4 |
| S22 | 截圖 | `app/frontend/e2e-real/screenshots/` 02-timeline-2013、03a-vertical-all-llm 的 12/13 05:45 版（Adapted：裁切；原圖另存 `presentation/assets/source_*.png`，避免之後 e2e 重跑覆寫） |

## 3. 逐頁 plan

| # | 頁型 | 標題（title_mode = finding-led／adaptive） | takeaway | 主要證據（source） | visual | C | 刪減順位 | 時間 |
|---|---|---|---|---|---|---|---|---|
| 1 | Title | Research Timeline Explorer | 一句話定位 | S1 | type-led cover | C1 | — | 0:20 |
| 2 | Hook / Problem | A keyword search returns a list, not a history | 新進研究者的三個問題，清單答不了 | S2 | split contrast | C1 | — | 0:50 |
| 3 | Problem → needs | Four user needs drive four design decisions | N1–N4 ↔ 功能 ↔ demo 位置 | S2、S3、S6、S18 | table | C1 | — | 1:00 |
| 4 | Method overview | One flow: field → timeline → year → seed → lineage | 每個畫面＝查詢向量＋filter→排序結果 | S3 | pipeline diagram | C1 | — | 0:45 |
| 5 | Method detail | A "turn" = the topic centroid moved more than chance | 排列檢定＋三級＋限制 | S4、S5、S6 | 4-step diagram + level table | C1 | — | 0:55 |
| 6 | Demo | Live demo: cs.CL → 2013 → word2vec | 5 個觀察點＋fallback | S11–S14 | scenario sequence | C1 | — | 3:00（含 7–8） |
| 7 | Demo fallback | Checkpoint 1 — the timeline shows when cs.CL turned | 截圖＋英文標註 | S8、S11、S12 | annotated screenshot | C2 | 2 | （含於 6） |
| 8 | Demo fallback | Checkpoint 2 — word2vec's lineage from 2.1M papers | 截圖＋英文標註 | S13 | annotated screenshot | C2 | 1 | （含於 6） |
| 9 | Result | cs.CL turned twice: neural (2015), then transformer (2019 on) | 真實發現＋跨類別檢查 | S7–S10 | era strip + compare terms | C1 | — | 0:45 |
| 10 | Feasibility / evidence | Each click is a filtered search over 2.1M titles | app 實測延遲、benchmark、證據來源與成本 | S13、S15–S18 | table + bullets | C1 | — | 0:45 |
| 11 | Limitation | What the prototype cannot claim yet | 5 條限制與下一步 | S5、S19–S21 | two-column table | C1 | — | 0:50 |
| 12 | Takeaway + Q&A | From a list to a history | 三點總結 | — | 3 cards | C1 | — | 0:20 |
| 13 | References | References | D3 集中引用 | source map | list | C1 | — | 0:05 |

合計約 9:35（6–8 共 3:00）。超時時先略講第 8、7 頁（現場 demo 已展示同內容）。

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

## 6. QA 紀錄（2026-12-13）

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

### 注意（交付時）
- 簡報期間另一個 agent 重跑了 e2e-real，`app/frontend/e2e-real/screenshots/` 已變動（尚未 commit）。投影片用的是 12/13 05:45 版的裁切，原圖副本在 `presentation/assets/source_*.png`。
- 講者姓名未填（G1）。
