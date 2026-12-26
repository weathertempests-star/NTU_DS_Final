# Data Science 期末專案 Wiki — Part II（arXiv · Filtered ANN）

> 最後更新：2026-12-24（收藏、推薦論文與帳號） · 範圍：Part II A–D；Part I 見 [part1/README.md](../part1/README.md)；不含分工

## 一句話

在 2,138,591 篇 arXiv 論文標題向量上做 **filtered ANN**（帶篩選條件的近似最近鄰搜尋），並做出應用：**研究時間軸探索器**。使用者先看一個類別或一位作者的時間軸與每年代表作，再點選一篇論文做**縱向查詢**，找出它的前人研究與後續發展。

## 配分與期限（Part II 相關）

| 項目 | 分數 | 期限 | 內容 |
|---|---|---|---|
| Part II A / B / C | 各 6 | 12/28（報告） | Exact ground truth、HNSW post-filter baseline、自己的方法（≥ 1,000 queries） |
| Part II D | 20 | 12/15 簡報、12/28 影片 | Application prototype：顯示 query、filter、ranked results |
| Part II code evaluation | 10 | 12/28 | TA 執行 C 的程式：能跑 5 分 + 排名 5 分（recall 50%、時間 50%） |
| 簡報 | 16 | **12/15** | PDF、10 分鐘，重點是 D 的動機、使用者需求、解決的問題 |
| 報告 | 10 | 12/28 | PDF ≤ 10 頁（也要含 Part I，本 wiki 不寫 Part I） |
| 影片 | 8 | 12/28 | mp4、10 分鐘，講 D |

## 頁面導覽

| 頁面 | 內容 |
|---|---|
| [01 資料集](01-dataset.md) | 檔案、欄位、filter 分布、selectivity、arXiv id 還原、日期欄位 |
| [02 Part II A／B](02-benchmark-a-b.md) | 跑 benchmark 的步驟、預期結果、報告要放的證據 |
| [03 Part II C 方法](03-method-c.md) | filter 層 + search 層設計、各類 filter 的策略、調參、評分 |
| [04 Part II D 應用](04-application-d.md) | 使用情境、功能規格、時間軸與縱向查詢的定義 |
| [05 OpenAlex 整合](05-openalex.md) | API key、arXiv → OpenAlex 比對、同名作者、重要程度指標、快取 |
| [06 系統架構](06-system-architecture.md) | FastAPI + Vue、API 端點、資料流、目錄結構 |
| [07 指標與評估](07-metrics-evaluation.md) | 轉向程度（三級）、轉變詞、時期、代表作、縱向查詢的計算；評估方法 |
| [08 發現與限制](08-findings-limitations.md) | 真實資料的發現與已知限制 |
| [09 程式與快取](09-scripts-and-cache.md) | `analysis/` 內各程式的用途、輸入輸出、執行時間 |
| [10 交付清單](10-deliverables.md) | 簡報、報告、影片、程式的檢查清單 |
| [11 決策紀錄](11-decisions.md) | 已確定的決定與原因 |
| [12 名詞表](12-glossary.md) | 專有名詞的中英對照與說明 |
| [13 文字搜尋與 filtered ANN](13-search-filtered-ann.md) | 模糊標題比對、錨點質心、PCA 壓縮掃描的路由與量測 |

## 目前狀態

| 項目 | 狀態 |
|---|---|
| 資料下載與分析 | ✅ 完成（`analysis/arxiv_stats.json`） |
| 時間軸資料準備（v1 日期、類別／作者、代表作、轉向強度） | ✅ 完成（`analysis/timeline_cache/`） |
| D 的介面 | ✅ 12/23 依四個文獻探索網站的做法改版，見 [design-references](../docs/design-references.md)；早期設計畫布只供參考 |
| D 的收藏、推薦論文與帳號 | ✅ 12/24 完成，不登入也能用；見 [04](04-application-d.md) §3.4、評估 E8 在 [07](07-metrics-evaluation.md) |
| Part I A／B／C | ✅ 480 題：精確 1.0000／1.46 ms；IVF 後過濾 0.8896／3.85 ms；類別分割 IVF（自己的方法）1.0000／0.20 ms，見 [part1](../part1/README.md) |
| Part II A／B benchmark | ✅ 完成（1,000 題：A recall 1.0000／43.3 ms；B recall 0.3250／1.97 ms；見 [02](02-benchmark-a-b.md)） |
| Part II C 方法 | ✅ 完成（`FilterRouter`：recall 1.0000／1.22 ms；見 [03](03-method-c.md)） |
| OpenAlex 整合 | ✅ 全量 2,138,591 篇抓完（12/12）；12/23 用同一份資料建作者索引，見 [05](05-openalex.md) |
| FastAPI + Vue 原型 | ✅ 類別／作者時間軸 → 代表論文 → 前後研究 → LLM 解讀與草稿；論文搜尋。見 [04](04-application-d.md)，操作見 [runbook](../docs/demo-runbook.md) |
| 轉向指標評估（D1） | ✅ 建議 12/28 仍用倍數，扣雜訊差距只當補充；見 [07](07-metrics-evaluation.md)、[評估報告](../reports/2026-12-11-shift-metric-evaluation.md) |
| 簡報（12/15） | ✅ PDF 與 PPTX 已完成，在 `presentation/` |
| 報告 PDF、影片（12/28） | ⬜ 未開始；證據、圖與數字已整理在 [reports/evidence](../reports/evidence/README.md)，清單見 [10](10-deliverables.md) |

## 快速開始

```bash
# 在 Final/ 資料夾
python Term_Project_Part_II_filtered_bench.py Dataset/arxiv --survey
python Term_Project_Part_II_filtered_bench.py Dataset/arxiv --queries 1000
python Term_Project_Part_II_filtered_bench.py Dataset/arxiv --queries 1000 --plugin my_method.py
```

時間軸資料準備見 [09 程式與快取](09-scripts-and-cache.md)。
