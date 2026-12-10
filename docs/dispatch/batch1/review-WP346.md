# 非作者審查：WP3 時間軸、WP4 縱向查詢、WP6 LLM

審查範圍：`app/backend/services/`、`app/backend/api/timeline.py`、`app/backend/api/vertical.py`、`app/backend/llm/`、`app/backend/api/llm.py`。
檢查項目：filter 邊界、searchsorted 是否差一、去重、缺值處理、JSON 形狀是否符合契約、key 是否外洩、單元測試是否連網、記憶體是否有上限。

## 已確認並修正的問題

1. **縱向查詢（WP4）：注入 store 時，引擎仍用全域單例。**（`services/vertical.py`）
   - 原本的寫法是 `vertical(seed, store=s)`，`engine` 用預設的 `"exact"`，結果走到 `get_engine("exact")`，而這個引擎綁的是 `get_store()`。
   - 後果：用小型資料或合成資料呼叫時（例如 WP8 的評估），會依 config 載入全量資料（3.1 GiB），而且結果的 row 對應到另一份資料。
   - 修法：改用 `timeline._get_engine(engine, store)`，與時間軸服務的處理方式相同。API 路徑不受影響，因為沒有注入 store。
2. **LLM（WP6）：`[2-4]` 這種範圍引用不會改號。**（`llm/tasks.py`）
   - `find_markers` 和 `renumber_markers` 只認得 `[k]`、`[k, m]`。模型如果寫 `[3-5]`，這段文字會原樣留下，但其他引用已經重新編號，`references` 裡也沒有 3–5。
   - 實測：輸入「Prior work [3-5] builds on [2].」，輸出是「Prior work [3-5] builds on [1].」，正文的編號和書目對不起來。
   - 修法：引用格式加上範圍（`-`、en dash、em dash），展開後再改號。範圍最多展開 50 個編號；超過時只取兩端，兩端一定含不合法的編號，會觸發重試，避免 `[1-100000000]` 這種輸入讓記憶體暴增。prompt 沒有改，所以 `PROMPT_VERSION` 不用升。
3. **LLM：`/llm/shift` 的 rows 全部和 prev_rows 重複時沒有擋下。**（`api/llm.py`）
   - 原本：服務層扣掉重複的列之後，「後一年」是空的，但仍然會呼叫 API。「至少引用一篇後一年論文」的驗證一定失敗，所以會呼叫兩次，最後把不合格的結果寫進快取。
   - 修法：這種情況直接回 422，不呼叫 API。
4. **時間軸（WP3）：呼叫端改了回傳值，會污染記憶體快取。**（`services/timeline.py`）
   - 原本回傳 `[dict(y) for y in years]`，只是淺拷貝，巢狀的 `shift` dict 和 `_mem_cache` 共用同一份。
   - 修法：改成 `copy.deepcopy`。目前 FastAPI 不會改回傳值，但 WP8 這類 Python 呼叫端可能會改。
5. **related-work 書目：作者欄的括號（機構）被當成姓氏。**（`llm/tasks.py` 的 `format_citation`）
   - arXiv 常見寫法 `J. Doe (1), R. Roe (2) ((1) Univ X, ...)` 原本會組出「(1) et al. (2013)…」。
   - 修法：先去掉括號（含巢狀）再切作者。修正後輸出為「Doe and Roe (2013)…」。

### 試過但已撤回的改動

我試過把排列檢定每批的大小依篇數自動縮小，目的是限制記憶體。結果：

- 結果不變，只差 float32 的捨入（約 1e-7）。
- 但 OpenBLAS 在批次小的時候效率很差：每次排列從 4.4 ms 變成 22 ms。
- 全量 cs.LG 從 16.8 s 變成 75.6 s。

所以已經撤回，程式維持原本的 `PERM_BATCH = 250`。

## 沒有修的問題（不阻擋）

- **大類別第一次載入時間軸很慢，而且吃記憶體。** 全量 cs.LG 第一次算要 16.8 s，載入後的峰值 RSS 多約 430 MB（量測時機器 load average 約 28）。cs.CL 約 2–9 s。之後讀磁碟快取。同時算好幾個大類別，記憶體會疊加。建議 demo 前先把會用到的類別快取算好（見下）。
- `_mem_cache`、兩個服務裡的 `_key_locks`，以及 `LLMService._key_locks`，都只增不減。以 demo 規模來說量很小。
- 時間軸快取的簽章含 rows 與參數，**但不含向量**。如果重新 embed，`CACHE_VERSION` 要手動加一。
- `api/vertical.py` 把所有 `IndexError` 都轉成 404，內部程式的 bug 也可能被包成 404。
- LLM：
  - prompt 中 `<paper>` 和 `<request>` 的內容沒有跳脫。資料裡如果出現 `</paper>`，可能打亂結構，目前靠 DATA_NOTE 提醒模型。
  - shift 的 `entity_id` 沒有對照 vocab 檢查，只會出現在 prompt 文字中。
  - `llm_cache.sqlite` 損壞時會回 500。
- `format_citation` 遇到「The ATLAS Collaboration」會輸出「Collaboration」；括號沒有配對（`A (MIT`）時仍然會出錯。
- 範圍引用 `[2-4]` 在 shift 的 `summary` 中也會展開，但前端如果要把 `[k]` 做成連結，要知道輸出一律是 `[1, 2, 3]` 的形式。
- 測試小型資料中沒有無 label 的列，所以 `test_vertical_seed_without_label_category_scope` 是 skip。

## 檢查後沒有問題的項目

- **年份邊界**：1/1 00:00:00 UTC 屬於新的一年，前一秒屬於舊的一年。逐年篇數、重心、representatives 的 filter（`gte` 年初、`lt` 隔年初）三者一致；`v1_ts = −1` 不屬於任何一年。新測試用合成時間戳逐一驗證過。
- **縱向查詢的時間方向**：before 用 `lt`、after 用 `gt`。缺值的列因為 filter 下界是 0 而被排除。補抓與 `exhausted` 的判斷正確。
- **契約形狀**：
  - `/timeline` 的 `years[]` 只有 `year`、`count`、`shift`、`incomplete` 四個鍵，可以 JSON 序列化，沒有 NaN 和 numpy 型別。
  - `/vertical` 和 `/llm/*` 的欄位都是契約欄位，另有一些多出的欄位。
- **key**：
  - 用量紀錄只記 token 數與錯誤碼。
  - 錯誤回應只回 `llm_*` 代碼。
  - 新測試確認假 key 不會出現在 API 請求參數、快取檔或用量紀錄中。
- **網路**：
  - 既有的 LLM 測試都會注入假 client。
  - 新測試把 `anthropic.Anthropic` 換成「一被建立就讓測試失敗」的版本，再驗證離線且快取未命中時回 503，不會建立 client，也不會產生快取檔。

## 新增測試

`app/backend/tests/test_review_wp346.py`，13 項，其中 1 項是 skip。測試只用小型資料。autouse fixture 會讓以下兩種情況直接失敗：呼叫全域 `get_store()`、建立真的 anthropic client。

涵蓋：

- 年份邊界與缺值
- 快取不會被呼叫端改壞
- 排列分批大小不影響結果
- 時間軸 JSON 形狀
- 縱向查詢注入 store 時用預設引擎名稱
- 未知引擎與無 label 的種子
- 範圍引用的解析與 related-work 的改號
- shift 前後兩年重疊時回 422
- key 不寫入檔案
- 離線時不連網
- 書目會去掉機構括號

## 測試指令與結果

```
.venv/bin/python -m pytest app/backend/tests/test_review_wp346.py app/backend/tests/test_llm.py \
  app/backend/tests/test_vertical.py app/backend/tests/test_timeline.py app/backend/tests/test_timeline_api.py -q
→ 75 passed, 1 skipped
.venv/bin/python -m pytest app/backend/tests/ -q   → 173 passed, 1 skipped
```

修正前，新測試中有 5 項失敗：快取污染、注入 store、範圍引用（兩項）、shift 重疊。其中兩項的寫法後來有調整：key 檢查的測試原本會去讀目錄而出錯，已修正；記憶體上限的測試已隨撤回的改動刪除。

## 全量資料驗證

在 `flock app/data_cache/.realdata.lock` 下跑了 2 次，快取寫到 scratchpad，沒有寫進 `app/data_cache/timeline/`。

- cs.CL：shift ratio 前三名是 2015（4.825）、2020（4.704）、2019（4.425），和 WP3 的回報相同。
- cs.CL 2013 representatives（依語意排序）：406909、469549、400371、475200、413587，eligible = 333，和 WP3 相同。
- cs.LG：16.8 s，ratio 前三名是 2017（7.94）、2021（6.14）、2020（5.61）。

## 需要主 agent 處理的事

1. demo 前，在 flock 下對會展示的類別（至少 cs.CL、cs.LG、cs.CV）各呼叫一次 `services.timeline.timeline(...)`，把快取寫到 `app/data_cache/timeline/`。否則 cs.LG 第一次載入要 15 s 以上。
2. 告訴 WP7 前端：
   - `/llm/shift` 在 rows 全部包含在 prev_rows 時會回 422。
   - LLM 輸出的引用一律是 `[1, 2, 3]` 的形式，不會出現範圍寫法。
3. related-work 至今還沒有做過真實呼叫（WP6 回報也這樣寫）。整合時請用 word2vec 種子實際呼叫一次，確認 references 與正文的編號一致。
4. 如果 WP8 評估要用合成資料或小型資料呼叫 `vertical()`，現在可以直接傳 `store=`，不需要另外傳引擎物件。
