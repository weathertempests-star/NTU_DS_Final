# 09 程式與快取

[← 回首頁](README.md)

所有程式在 `Final/analysis/`，以 `Final/analysis/` 為工作目錄執行。

## 程式

| 程式 | 用途 | 指令 | 時間 |
|---|---|---|---|
| `analyze_arxiv.py` | 資料集統計：欄位、labels、submitter、時間分布、test 的 selectivity | `python analyze_arxiv.py ../Dataset/arxiv .` | 約 30 秒 |
| `timeline_scan.py` | 掃描 payload 一次：byte offset、v1 年月、各類別逐年篇數、指定類別與作者的 rows | `python timeline_scan.py ../Dataset/arxiv timeline_cache` | 約 40 秒 |
| `timeline_vectors.py` | 用向量算重心、drift、代表作、同期相似研究、種子論文的擴散與前人研究 | `python timeline_vectors.py ../Dataset/arxiv timeline_cache` | 約 60 秒 |
| `timeline_shift.py` | 排列檢定的轉向強度，寫回 `views/` | `python timeline_shift.py ../Dataset/arxiv timeline_cache` | 約 15 秒 |

順序：`timeline_scan.py` → `timeline_vectors.py` → `timeline_shift.py`。

目前寫死的設定（在各程式開頭）：`CATEGORIES = ["cs.CL", "cs.CR"]`、作者 `("Bengio", "Yoshua")`、種子 `SEEDS = {"gan": 531544, "attention": 858497}`。正式後端要改成由 API 參數傳入。

## 輸出

| 檔案 | 內容 |
|---|---|
| `arxiv_stats.json` | 資料集統計 |
| `update_date_ts.npy` | 每筆的 `update_date_ts` |
| `timeline_cache/line_offsets.npy` | 每筆 payload 的 byte offset（int64）；用 `seek` 直接讀第 i 筆 |
| `timeline_cache/v1_ym.npy` | 每筆的 v1 投稿年月 YYYYMM（int32） |
| `timeline_cache/label_year.json` | `{label: {year: count}}`，`_all` 為全部 |
| `timeline_cache/cat_<label>.json` | 指定類別的 rows、年月、標題 |
| `timeline_cache/author.json` | 指定作者的 rows、年月、標題、labels、共同作者 |
| `timeline_cache/surname.json` | 同姓作者的名字分布 |
| `timeline_cache/seeds.json` | 依標題找到的種子 row |
| `timeline_cache/views/*.json` | 設計稿使用的結果：類別、作者、種子 |

## 實作注意

| 問題 | 原因 | 做法 |
|---|---|---|
| 在 Linux VM 讀掛載磁碟時出現 Bus error | 對網路／掛載磁碟用 mmap 隨機讀取 | `timeline_vectors.py` 的 `VectorFile` 改用一般檔案讀取並重試 |
| 偶爾讀到空的 payload 行 | 掛載磁碟暫時讀取失敗 | `read_line()` 重開檔案再讀，最多 3 次 |
| 背景程序被中止 | 該執行環境每次呼叫結束會清掉子程序 | 程式設計成 3 分鐘內跑完；在本機執行沒有這個限制 |

## 待補

- [ ] `v1_ts.npy`：秒級 v1 時間（縱向查詢的前／後判斷需要）
- [ ] `arxiv_ids.npy`：依 [01](01-dataset.md) 規則還原的 arXiv id（OpenAlex 比對需要）
- [ ] labels 的 posting list 預存成 `.npz`，加快後端啟動
