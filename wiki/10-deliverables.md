# 10 交付清單（Part II）

[← 回首頁](README.md)

## 期限

| 日期 | 交付物 |
|---|---|
| **12/15** | 簡報 PDF（10 分鐘，重點：D 的動機、使用者需求、解決的問題） |
| **12/28** | 報告 PDF（≤ 10 頁）、Part II C 程式（`.py`）、影片 mp4（10 分鐘，講 D） |

## 目前狀態（2026-12-24）

| 12/28 要交的 | 狀態 |
|---|---|
| Part I A–C | ✅ 程式與結果完成（[part1/README.md](../part1/README.md)） |
| Part II A–C | ✅ 兩組各 1,000 題的證據在 [reports/evidence](../reports/evidence/README.md) |
| Part II C 的 `.py` | ✅ `Term_Project_Part_II_my_method.py`，邊界與對抗測試通過 |
| D 原型 | ✅ 介面改版、作者時間軸、收藏與推薦論文、帳號完成 |
| 報告 PDF（≤ 10 頁） | ⬜ 未寫 |
| 影片 mp4（10 分鐘） | ⬜ 未錄；點擊路徑見 [runbook](../docs/demo-runbook.md) |

## 12/11 的狀態（保留作紀錄）

| 項目 | 狀態 |
|---|---|
| Part D 原型 batch2（篇數標示、轉向程度三級＋說明卡、轉變詞與時期、AI 轉變卡、白話搜尋條件、兩段比較、脈絡圖、分組大綱、覆蓋率標籤、即時補抓） | ✅ 實作並整合。pytest 237 passed、1 skipped；mock e2e 3 passed；real e2e 在 live 與 `DEMO_OFFLINE=1` 下都通過。截圖在 `app/frontend/e2e-real/screenshots/`。review 與修正階段進行中 |
| D1 指標評估 | ✅ [reports/2026-12-11-shift-metric-evaluation.md](../reports/2026-12-11-shift-metric-evaluation.md)：建議 12/28 仍用倍數 A，B 當補充 |
| OpenAlex 全量抓取（D3） | 🟡 背景執行中。cs.CL 100%、cs.CV 59%、cs.LG 18%、stat.ML 12%（12/11 17:42）；預計 12/12 晚上全部抓完，見 [05](05-openalex.md) |
| demo 的 LLM 快取 | ✅ 抓取完成後 12/12 重建；12/13 擴充到試試看 chip、cs.CL 2014–2018／2022、cs.CV 2015／2021、建議卡片年份、Attention 種子，並在 `DEMO_OFFLINE=1` 下驗證全部命中。操作見 [demo runbook](../docs/demo-runbook.md) |
| 簡報 PDF | ⬜ |

### 12/15 前必做

- [x] **抓取跑完後（約 12/12 晚上）重建一次 demo 快取。**（12/12 完成，12/13 擴充）
  1. 在 repo 根目錄用 `DEMO_OFFLINE=0` 啟動後端，再到 `app/frontend` 跑 `npx playwright test -c playwright.real.config.js`。後端不在 8000 時，加 `API_TARGET=http://127.0.0.1:<埠>`。
  2. 改用 `DEMO_OFFLINE=1` 重啟，再跑一次。`app/data_cache/llm_usage.jsonl` 不應新增任何行。
  3. 費用約 0.15–0.2 美元。
- [ ] 重建之後不要再改停用詞或 `TERMS_VERSION`：shift 的快取鍵含 terms，terms 一變，離線 demo 就查不到快取。
- [ ] 簡報當下不要讓爬蟲還在寫入，否則百分位可能在中途改變，代表論文跟著換掉。
- [ ] 簡報前照 [docs/demo-runbook.md](../docs/demo-runbook.md) 以 `DEMO_OFFLINE=1` 啟動並執行暖機（`python -m app.backend.warmup`）。
- [x] 簡報不提作者時間軸（12/15 時未實作；12/23 完成）。
- [ ] 重啟 8000 埠上的舊後端：使用者自己開的 dev server（5173）透過它看到的是舊介面，沒有時期條，也沒有 `/timeline/compare`。

## 簡報（16 分）— 12/15

- [ ] 痛點與使用者需求
- [ ] 核心概念：實體 × 時間窗 → 代表作 → 點選種子 → 縱向查詢
- [ ] Demo（或錄好的畫面）：每個畫面都看得到 query、filter、ranked results
- [ ] 至少一個真實發現（例如 cs.CL 2015、2019–2020 年的轉向；時期條 ≤2014 grammars → 2015–18 recurrent neural → 2019–22 transformer）
- [ ] 轉向程度只講三級用詞，提一句「倍數受篇數影響，所以不比大小」（說明卡）
- [ ] 為甚麼需要快的 filtered ANN（一次互動 = 多次查詢）
- [ ] 限制與下一步
- [ ] 輸出成 PDF

建議流程見 [04 應用](04-application-d.md) 第 7 節「簡報 Demo 腳本」。

## 報告（10 分）— 12/28，≤ 10 頁

Part II 部分需包含：

- [ ] A／B／C 的執行證據（圖檔已備：`reports/evidence/part2_abc_*.png`）
- [ ] 查詢時間與 recall（同上，含依符合筆數分組的表）
- [ ] C 的方法說明、參數、recall–latency 圖（[03](03-method-c.md)、`reports/evidence/part2_recall_latency.png`）
- [ ] D 的設計、評估結果（E1–E3、E7、E8，見 [07](07-metrics-evaluation.md)）
- [ ] 轉向指標的 A／B 對照表與限制段落（[評估報告](../reports/2026-12-11-shift-metric-evaluation.md) §5 可直接用）
- [ ] 限制（見 [08](08-findings-limitations.md)，含 L11–L15）

（報告另需 Part I A–C，數字與圖在 [part1/README.md](../part1/README.md)。）

## Part II C 程式（code evaluation 10 分）— 12/28

- [x] 遵守介面：`build(ctx)`、`search(query, conditions, k)`，`METHODS = [...]`
- [x] 不修改 `Term_Project_Part_II_filtered_bench.py`
- [x] 只依賴 `numpy`、`faiss` 與標準函式庫（避免 TA 環境裝不起來）
- [ ] 在乾淨環境實測：`python Term_Project_Part_II_filtered_bench.py arxiv --queries 1000 --plugin <檔名>.py` 能跑完
- [x] `viol` = 0、`errors` = 0
- [x] 檔案內不含 API key 或本機絕對路徑

## 影片（8 分）— 12/28

- [ ] 10 分鐘 mp4，內容聚焦 D
- [ ] 實際操作畫面：選類別 → 時間軸 → 代表作 → 縱向查詢 → 查詢檢視器；時間夠再加作者時間軸、收藏與推薦論文（不需要登入）
- [ ] 說明 OpenAlex 的角色（引用證據、重要程度、作者 ID）
- [ ] 顯示實測查詢時間
