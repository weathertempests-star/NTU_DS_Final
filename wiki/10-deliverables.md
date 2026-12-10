# 10 交付清單（Part II）

[← 回首頁](README.md)

## 期限

| 日期 | 交付物 |
|---|---|
| **12/15** | 簡報 PDF（10 分鐘，重點：D 的動機、使用者需求、解決的問題） |
| **12/28** | 報告 PDF（≤ 10 頁）、Part II C 程式（`.py`）、影片 mp4（10 分鐘，講 D） |

## 簡報（16 分）— 12/15

- [ ] 痛點與使用者需求
- [ ] 核心概念：實體 × 時間窗 → 代表作 → 點選種子 → 縱向查詢
- [ ] Demo（或錄好的畫面）：每個畫面都看得到 query、filter、ranked results
- [ ] 至少一個真實發現（例如 cs.CL 2015、2019–2020 年的轉向）
- [ ] 為甚麼需要快的 filtered ANN（一次互動 = 多次查詢）
- [ ] 限制與下一步
- [ ] 輸出成 PDF

建議流程見 [04 應用](04-application-d.md) 第 7 節「簡報 Demo 腳本」。

## 報告（10 分）— 12/28，≤ 10 頁

Part II 部分需包含：

- [ ] A／B／C 的執行證據（截圖）
- [ ] 查詢時間與 recall（Summary 表、依符合筆數分組的表）
- [ ] C 的方法說明、參數、recall–latency 曲線
- [ ] D 的設計、評估結果（E1–E5，見 [07](07-metrics-evaluation.md)）
- [ ] 限制（見 [08](08-findings-limitations.md)）

（報告另需 Part I A–C，本 wiki 不涵蓋。）

## Part II C 程式（code evaluation 10 分）— 12/28

- [ ] 遵守介面：`build(ctx)`、`search(query, conditions, k)`，`METHODS = [...]`
- [ ] 不修改 `Term_Project_Part_II_filtered_bench.py`
- [ ] 只依賴 `numpy`、`faiss` 與標準函式庫（避免 TA 環境裝不起來）
- [ ] 在乾淨環境實測：`python Term_Project_Part_II_filtered_bench.py arxiv --queries 1000 --plugin <檔名>.py` 能跑完
- [ ] `viol` = 0、`errors` = 0
- [ ] 檔案內不含 API key 或本機絕對路徑

## 影片（8 分）— 12/28

- [ ] 10 分鐘 mp4，內容聚焦 D
- [ ] 實際操作畫面：選實體 → 時間軸 → 代表作 → 縱向查詢 → 查詢檢視器
- [ ] 說明 OpenAlex 的角色（同名作者、重要程度）
- [ ] 顯示實測查詢時間
