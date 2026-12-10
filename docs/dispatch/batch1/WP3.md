# WP3 時間軸服務：回報

## 做了什麼

- `app/backend/services/timeline.py`
  - `categories(q, limit)`：由 CSR posting list 長度得到每個類別的篇數，依篇數降冪排序（篇數相同時依名稱）；`q` 是不分大小寫的子字串篩選。
  - `timeline(entity_type, entity_id)`：依 v1 年（`v1_ts`，UTC）計算逐年篇數，缺值不計。篇數 ≥ 20 的年份才算重心。shift 的 `obs` = 1 − cos(重心_prev, 重心_y)；`null` 是 1,000 次排列的平均，`ratio` = obs/null，`p` = (1+#null≥obs)/(B+1)，另附 `null_sd`。`prev_year` 是實際比較的前一個合格年份，會跳過篇數不足的年份。2022 年標記為 `incomplete`。
    - 排列檢定已向量化：把每批排列做成 (B, n) 的 0/1 指示矩陣，用 S1 = M @ P、S2 = T − S1 算出 1 − cos(S1, S2)。
    - 亂數種子固定為（PERM_SEED, 實體, 年份），結果可重現。
    - 磁碟快取放在 `<DATA_CACHE_DIR>/timeline/<type>_<id>_<hash>.json`，寫入是原子的。快取鍵含 rows 與參數的簽章，資料或參數變了會自動重算。行程內另有一層記憶體快取。
  - `representatives(entity_type, entity_id, year, k=5, n_candidates=20, engine="exact", rank_by="importance", abstract=False)`
    - 查詢向量 = 該年論文向量平均後 L2 normalize。
    - filter = `labels match` AND `v1_ts` 的 [該年 1/1, 隔年 1/1)。
    - 用引擎取前 n_candidates 筆（n_candidates 至少為 k）。
    - 依 OpenAlex percentile 降冪重排：沒有 percentile 的排最後，同分依相似度。回傳前 k 筆。
    - 每筆附 `similarity`、`semantic_rank`，並回傳 `importance_coverage`（候選中有 percentile 的比例）。
    - QueryInfo 的欄位都有填（`vector` = `"centroid cs.CL 2013"`）。
- `app/backend/api/timeline.py`：`GET /categories`、`/timeline`、`/timeline/representatives`。未知 entity_type 或引擎名稱回 400；未知類別或該年沒有論文回 404；參數超出範圍時由 FastAPI 回 422。
- 測試：`app/backend/tests/test_timeline.py`（服務）與 `app/backend/tests/test_timeline_api.py`（只掛 timeline router 的 TestClient）。兩者都用小型資料，快取寫到 `tmp_path`。

## 契約以外多出的欄位（不影響既有欄位）

- `/timeline` 的 `entity`：`type`、`id`、`label`、`count`、`dated`、`n_perm`、`min_papers`、`source`（live／cache）、`latency_ms`。
- `shift` 多一個 `null_sd`。
- `/timeline/representatives` 多 `entity`、`year`、`year_count`、`rank_by`，並接受查詢參數 `rank_by=importance|similarity`、`engine`、`abstract`。
- 重心向量不放進 JSON（384 維，前端用不到），每次查詢代表作時現算，cs.CL 2013 約 50 ms。

## 測試

```
.venv/bin/python -m pytest app/backend/tests/test_timeline.py app/backend/tests/test_timeline_api.py -q
19 passed in 0.71s
```

測試涵蓋以下項目：

- 逐年篇數：與逐筆 Python datetime 換算的結果比對。
- shift：obs 與暴力計算一致；prev_year 會跳過篇數不足的年份。
- 排列檢定：向量化 split_gaps 與逐組計算一致；null 平均與 analysis/ 逐次 np.split 排列的平均在 5 SE 內；p 值公式正確；明顯轉向時 p = 1/(B+1)。
- 快取：從磁碟與記憶體重讀、結果可重現、參數改變後失效、快取檔壞掉時重算。
- incomplete 標記，以及各種錯誤情況。
- 代表作：語意排序與暴力計算相同；用假的 importance 驗證重排順序與 coverage。

## 全量驗證（`flock app/data_cache/.realdata.lock`，只跑 1 次）

- 載入 1.1 s。cs.CL 時間軸現算 1.68 s（1,000 次排列，38,147 篇）；之後讀磁碟快取約 0 s。
- **逐年篇數與 `analysis/timeline_cache/views/category_cs.CL.json` 的 `counts` 完全相同**（1994–2022）。
- **2013 的語意前 5 筆與 `reps["2013"]` 的 row 與分數完全相同**：406909、469549、400371、475200、413587。eligible = 333 = 該年篇數，查詢 28 ms。
- shift ratio 最大的三年是 2015（4.83）、2020（4.70）、2019（4.43），符合預期。其餘年份與舊快取（30 次排列）相差都在 ±0.1 以內。2015 年起每一年的 p 都是 1/1001，也就是 1,000 次排列中沒有一次的 null ≥ obs。
- 全量快取已寫到 `app/data_cache/timeline/category_cs.CL_*.json`。

## 已知問題

- 全量資料上 cs.CL 2013 的 `importance_coverage` 是 0：`openalex.sqlite` 還沒有這些論文的資料，或同年同類別的母體少於 30 篇。所以目前代表作等同語意排序。WP5 補齊資料後重排會自動生效，不需要改程式。
- 2022 年的 ratio 是 2.9，排在 2021 年之後。如果前端要列「轉向最大的年份」，建議排除 `incomplete` 的年份。
- `entity_type` 目前只支援 `category`。作者時間軸要在 `entity_rows()` 加分支，回傳 `{"rows": {"match": {"any": [...]}}}` 條件即可，其他程式碼不用改。

## 需要主 agent 處理的事

- 無必要變更。`main.py` 會自動掛上 `api/timeline.py`。
- 如果其他工作包會在同一個行程裡讀到 `DATA_CACHE_DIR/timeline/`，這個目錄由 WP3 擁有。
