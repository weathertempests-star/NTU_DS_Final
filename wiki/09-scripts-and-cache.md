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

## 後端快取（`app/data_cache/`，2026-12-11）

正式後端的衍生資料與快取，不進 git。

| 檔案 | 內容 | 誰寫入 |
|---|---|---|
| `timeline/category_<id>_<hash>.json` | 排列檢定結果（n_perm = 1,000）；鍵含資料簽章與 `CACHE_VERSION` | `services/timeline.py` |
| `timeline/terms_category_<id>_<hash>.json` | 轉變詞、時期；鍵含參數、停用詞雜湊與 `TERMS_VERSION` | `services/terms.py` |
| `timeline/termtable_ta_category_<id>_<hash>.npz` | 標題＋摘要的逐年詞頻（標題、只在摘要出現兩組計數）；鍵含資料簽章、權重、摘要停用詞雜湊與 `ABSTRACT_TERMS_VERSION` | `scripts/build_abstract_terms.py`；≤ 2 萬篇的類別由 `services/terms.py` 現算 |
| `timeline/terms_ta_category_<id>_<hash>.json` | 「用詞依據：標題＋摘要」的轉變詞、時期 | `services/terms.py` |
| `openalex.sqlite`（含 `-wal`、`-shm`） | OpenAlex 離線表 `works` | 爬蟲、即時補抓 |
| `crawl_priority.npy` | 全量抓取的 row 順序 | 一次性產生，**不要覆蓋** |
| `run_crawl.sh`、`crawl.log` | 背景抓取腳本與進度 log | 背景爬蟲，**不要停、不要刪** |
| `llm_cache.sqlite` | LLM 回應快取，供離線重播 | `llm/cache.py` |
| `search/title_*.npy`、`title_vocab.json`、`title_meta.json` | 標題詞索引（詞 → rows 的 CSR、字元 trigram → 詞、每篇詞數）；全量約 74 MB、建置約 1 分鐘 | `scripts/build_title_index.py` |
| `authors/authors.npz`、`names.txt`、`tokens.txt`、`meta.json` | 作者索引：作者 → rows、姓名詞 → 作者；683,618 位、約 90 MB、建置約 3 分鐘 | `scripts/build_author_index.py` |
| `timeline/author_<id>_<hash>.json` | 作者的排列檢定結果 | `services/timeline.py` |
| `llm_usage.jsonl` | 每次真的呼叫 Claude 的 tokens、延遲（費用由此推算） | `llm/service.py` |

目前已有時間軸快取的類別：cs.CL、cs.CV、cs.LG、stat.ML（含轉變詞），以及 cs.CR、astro-ph（只有排列檢定）。

### 使用者資料（`app/user_data/`，2026-12-24）

| 檔案 | 內容 | 誰寫入 |
|---|---|---|
| `accounts.sqlite`（執行中另有 `-wal`、`-shm`） | 帳號、登入狀態、收藏、清單、筆記 | `accounts/` |

**這不是快取，刪掉就無法復原。** 不進 git；位置可用 `USER_DATA_DIR` 改。備份時先停止後端，再複製整個資料夾。

## 待補

- [x] `v1_ts.npy`：秒級 v1 時間（縱向查詢的前／後判斷需要）。已由 `app/backend/scripts/prepare_data.py` 產生於 `app/data_cache/`
- [x] arXiv id 還原：改存成 `app/data_cache/arxiv_ids.txt`（每行一個），同上
- [x] labels 的 posting list 預存：`labels_vocab.json`、`labels_indptr.npy`、`labels_rows.npy`（CSR），同上

## 評估與證據（2026-12-23）

| 檔案 | 內容 | 產生方式 |
|---|---|---|
| `part1/` | Part I notebook（含輸出）、逐題 CSV、recall–時間圖 | 見 [part1/README.md](../part1/README.md) |
| `reports/evidence/` | Part II A–C 的執行輸出、逐題 CSV、D 的評估、報告用截圖 | 見 [reports/evidence/README.md](../reports/evidence/README.md) |
| `app/backend/scripts/eval_app.py` | D 的 E1–E3 | `python -m app.backend.scripts.eval_app` |
| `app/backend/scripts/eval_recommend.py` | D 的 E8（推薦論文），以及整批與逐一查詢的時間 | `python -m app.backend.scripts.eval_recommend` |
