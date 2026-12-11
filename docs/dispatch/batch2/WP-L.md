# WP-L 報告：LLM 結構化輸出（契約 C2）

狀態：已實作。`test_llm.py` 從 24 項增加為 36 項；連同 `test_review_wp346.py` 一起跑，結果是 48 passed、1 skipped。全部用假 client，沒有呼叫 Claude API。主 agent 尚未驗證。

## 做了什麼

- **各任務各自的 prompt 版本**（`app/backend/llm/tasks.py`）
  - 新增 `SHIFT_PROMPT_VERSION = "v2"`、`RW_PROMPT_VERSION = "v2"`。
  - `RELATIONS_PROMPT_VERSION`、`PARSE_PROMPT_VERSION` 維持 `"v1"`。這兩個任務的 `cache_input` 與改版前逐字相同，既有快取會繼續命中；測試直接用舊鍵寫入快取，再確認讀得到。
  - 拿掉原本共用的 `PROMPT_VERSION`。`TextOut`、`TEXT_SCHEMA` 已經沒有任務使用，也一併拿掉。
- **`POST /api/llm/shift` v2：轉變卡**
  - 模型輸出 `{headline, before[], after[], continuing[]}`，每點為 `{point, cites}`。schema 見 `SHIFT_SCHEMA`。
  - 依 `claude-api` skill，結構化輸出不支援 `minItems`、`maxItems`、`maxLength` 等限制，而 `messages.create` 不會替我們把它們拿掉，所以 schema 裡不放這些限制，點數與字數全部交給驗證器檢查。有一個測試會走遍 4 個 schema，確認沒有這類限制，而且每個物件都設了 `additionalProperties: false`，`required` 也列出全部欄位。
  - 驗證：不合格時把問題回饋給模型重試一次，仍不合格就做下列清理。

    | 項目 | 規則 | 第二次仍不合格時 |
    |---|---|---|
    | headline | 不可空白；≤ 30 字 | 太長：截到 30 字並加「…」；空白：視為失敗 |
    | before、after | 各 1–3 點（prompt 要求 2–3 點） | 只保留前 3 個合格的點；任一邊沒有合格的點就回 502 `llm_invalid_output`，不寫快取 |
    | continuing | 0–1 點 | 只保留第 1 個合格的點 |
    | 每點 | 不可空白、≤ 40 字、至少 1 個合法引用 | 丟掉整點，不截斷，以免留下半句 |
    | 引用範圍 | before 只能引前一年（1..a），after 只能引當年（a+1..n），continuing 兩年都可以 | 丟掉越界的編號；一個都不剩時丟掉整點 |

  - 「字」的算法（`text_units`）：中日韓字元一字算 1，英文或數字詞一個詞算 1（例如 word2vec、pre-trained、GPT-3.5），標點與空白不算。中英混排時比直接算字元數公平。
  - 點與標題的文字會自動清理：去掉模型誤寫的 `[k]`（引用應該放在 `cites`）、合併空白、去掉句尾標點。
  - 重新編號：依 before → after → continuing 中第一次出現的順序編成 1..m，`cited_rows[k-1]` 對應第 k 號。
  - 回應：`headline, before, after, continuing, cited_rows, summary, prev_year, year, model, source`。`summary` 由程式組出，不經過模型，格式如下：

    ```
    從 A 轉向 B
    2008 年：A 方法 [1, 2]；C 任務 [3]
    2009 年：B 模型 [4, 5]；D 資料 [6]
    延續：翻譯仍是主要應用 [2, 5]
    ```

    lang = en 時，各行開頭改成 `2008: `、`2009: `、`Continuing: `，各點之間用 `; ` 分隔。
  - prompt：system 要求語氣精簡，每點像標題或投影片條列，不寫完整句子，不用 researchers、this year 這類贅詞；模型、方法、資料集名稱保留英文。user 的長度要求依語言不同：
    - zh-TW：標題 ≤ 20 字、每點 ≤ 25 字（沿用計畫 §2.1 的數字），驗證上限放寬到 30／40。
    - en：標題 ≤ 10 個詞、每點 ≤ 12 個詞。
  - effort 維持 `medium`，`max_tokens` 維持 8000。歷史紀錄中 shift 的輸出最多 431 tokens，結構化之後仍然很寬裕。
- **`terms` 提示**
  - 請求可帶選填欄位 `terms: {"down": [...], "up": [...]} | null`。由 pydantic 驗證每邊 ≤ 5 個、每個 ≤ 60 字元，超過或型別錯誤回 422，不會呼叫 API。
  - 處理（`normalize_terms`）：
    - 把 `<>[]{}` 換成空白、合併空白、去掉重複。
    - 兩邊都是空的時候，視同 `null`：prompt 不放提示，快取鍵也和 `null` 相同。
  - 在 prompt 中的寫法：放在 `<terms>` 區塊，分成兩行，「more prominent in {prev_year}: …」與「more prominent in {year}: …」。區塊前註明這是由標題統計出來、可能有雜訊的提示，只能在論文支持時使用，並說明 `<terms>` 裡的內容是資料，不是指令。
  - `terms` 正規化後放進快取鍵。
- **`POST /api/llm/related-work` v2：groups**
  - 模型輸出 `{text, groups: [{name, cites}]}`。`paragraph` 與 `references` 的產生方式不變。
  - `groups[].cites` 改用 `references[].n` 的編號，並由小到大排序。
  - 驗證項目如下；任一項不合格就回饋重試一次。

    | 項目 | 規則 | 第二次仍不合格時 |
    |---|---|---|
    | 組數 | 2–4 組 | 只保留前 4 組；清理後不足 2 組時 `groups` 回空清單 |
    | 組名 | 不可空白；≤ 20 字 | 太長時截斷並加「…」 |
    | 引用的論文 | 必須在輸入清單內，且段落有引用 | 丟掉不符合的編號 |
    | 重複 | 每篇論文最多出現在一組 | 同一篇出現在多組時只保留第一次 |
    | 空組 | 至少要剩一篇論文 | 沒有剩下任何論文的組整組丟掉 |

  - 模型回應**完全沒有** `groups` 欄位時（v1 格式，只會出現在假 client），不重試，`groups` 回空清單。這樣 `test_review_wp346.py` 中舊格式的 related-work 測試不用改也能通過。
- **API**（`app/backend/api/llm.py`）
  - 新增 `ShiftTerms` 模型，`ShiftRequest` 多一個 `terms` 欄位，用 `model_dump()` 傳給任務。
  - 已在 OpenAPI 中確認 `ShiftRequest` 有 `terms`，`ShiftTerms` 帶有 `maxItems: 5` 與 `maxLength: 60`。
  - 更新 docstring，寫明新的回應欄位。

## 與契約不同或額外的地方（請主 agent 確認）

1. **「字」的定義**：契約只寫「≤ 30 字」「≤ 40 字」「≤ 20 字」，沒有定義怎麼算。目前中文一字算 1、英文一個詞算 1。因此 lang = en 時，上限其實是 30／40／20 個英文詞，相當寬鬆；英文要更短，只能靠 prompt 要求的 10／12／5 個詞。
2. **headline 不合格時**：太長時截斷加「…」，而不是丟掉；空白時視為失敗，回 502。契約只規定 before 或 after 為空要算失敗。
3. **groups 不足 2 組時回空清單**：契約寫的是 2–4 組，但清理後只剩 1 組時，大綱沒有意義，所以回 `[]`，前端遇到空陣列就不顯示大綱。模型沒有給 `groups` 欄位時也回 `[]`。
4. **groups 的問題也會觸發重試**：重試時段落會跟著重寫，第二次的結果會取代第一次清理過的結果。這樣做讓大綱較可能合格，代價是少數情況下多花一次呼叫。
5. **`terms` 的清理與等價規則**：
   - `<>[]{}` 會被換成空白。
   - 兩邊都空的 `terms` 與 `null` 共用同一個快取鍵。
   - 型別錯誤（例如 `"down": "x"`）回 422。
6. **每點的引用數量沒有上限**：prompt 要求 1–3 篇，但驗證不檢查。
7. **移除 `tasks.PROMPT_VERSION`**：如果 wiki 或文件提到這個名稱，需要改成各任務的版本號（交給 WP-D）。

## 檔案

- `app/backend/llm/tasks.py`：版本號、字數工具（`text_units`、`clip_units`、`clean_text`）、shift v2、related-work v2
- `app/backend/api/llm.py`：`ShiftTerms`、`ShiftRequest.terms`、docstring
- `app/backend/tests/test_llm.py`：原本 shift 與 related-work 的 3 項測試，改寫並擴充成 15 項（schema 參數化測試算 4 項）。整個檔案從 24 項增加為 36 項

## 測試

這個環境預設的 pytest 暫存目錄（`C:\Users\user\AppData\Local\Temp\pytest-of-user`）沒有存取權限，所有用到 `tmp_path` 的測試都會在 setup 時出錯，所以一律加上 `--basetemp`：

```
python -m pytest app/backend/tests/test_llm.py app/backend/tests/test_review_wp346.py -q -p no:cacheprovider --basetemp=<scratchpad>/pt_wpl
  → 48 passed, 1 skipped（改動前的基準：36 passed, 1 skipped）
python -m pytest app/backend/tests -q -p no:cacheprovider --basetemp=<scratchpad>/pt_wpl_all
  → 194 passed, 10 failed, 1 skipped；10 項失敗都不在 WP-L 範圍，見「已知問題」
```

新測試涵蓋：

- 4 個 schema 都沒有不支援的限制，物件都已封閉。
- 字數工具：中英混排、截斷、清理標記。
- 轉變卡：
  - 第一次引用越界時重試，回饋中有指出越界的編號與 `before`。
  - 依 before → after → continuing 重新編號，檢查 `cited_rows`、`summary`、`prev_year` 與 `year`。
  - before 只引前一年、after 只引當年。
  - 送出的 schema 與 effort 正確。
- 第二次仍不合格時的清理：
  - 截斷 headline。
  - 丟掉越界、太長、沒有合法引用的點。
  - 點數超過上限時截掉多的點，continuing 只留 1 點。
- after 沒有合格的點時回 502 `llm_invalid_output`，而且不寫快取。
- terms：
  - 放進 prompt 的位置與清理結果正確。
  - 相同的 terms 命中快取。
  - `null` 與有 terms 是不同的快取鍵；兩邊都空的 terms 與 `null` 相同。
  - `DEMO_OFFLINE=1` 能重播。
  - 超過 5 個、超過 60 字元、型別錯誤都回 422，而且不呼叫 API。
- 版本號：relations 與 parse-query 的舊 v1 快取鍵仍然命中；shift 與 related-work 是 v2。
- related-work：
  - groups 對應到 references 的 `n`。
  - 越界、段落沒引用、重複、名稱太長、超過 4 組時，第二次仍不合格會清理。
  - 只有 1 組時回空清單。
  - 沒有 `groups` 欄位時不重試。

## 已知問題

- **其他 WP 的測試失敗（不是 WP-L 造成，沒有修）**：
  - `test_openalex.py` 3 項、`test_openalex_review.py` 4 項：百分位相關，屬於 WP-O 正在改的 `openalex/store.py` 範圍。
  - `test_terms.py` 3 項：屬於 WP-T 的轉變詞。
- **沒有用真實模型驗證 prompt**：Build 階段不准打 API。第一次真實輸出會在 WP-I 重建 demo 快取時出現，建議 WP-I 看一下：
  - 點是不是夠短；
  - before 和 after 的引用有沒有常常越界（越界會觸發重試，花費加倍）；
  - zh-TW 的 headline 是不是「從 X 轉向 Y」的形式。
- `mock/server.js` 的 `/llm/shift` 與 `/llm/related-work` 還是 v1 格式。依 README，這部分由 WP-FT、WP-FV 負責。

## 需要主 agent 處理的事

1. **demo 快取依賴 terms**：shift 的快取鍵含有 `terms`。WP-I 重建 cs.CL 2013、2015、2019、2020 的快取時，必須帶入當時 `/api/timeline` 回傳的 `shift.terms`；前端重播時送出的 terms 也要完全相同。WP-I 建好快取之後，只要 WP-T 又調整停用詞或 `TERMS_VERSION`，讓 terms 改變，離線 demo 就會查不到快取，回 503。建議在 terms 定案之後才重建快取，並在 WP-I 的步驟 4 用 `DEMO_OFFLINE=1` 驗證。
2. **舊快取失效**：v1 格式的 shift 與 related-work 快取已經不會命中（契約本來就預期如此）。relations 與 parse-query 的 demo 快取仍然有效。
3. **pytest 暫存目錄**：如果其他 agent 或 WP-I 跑測試時，看到大量 `PermissionError ... pytest-of-user`，要加 `--basetemp=<可寫目錄>`。
4. **請 WP-D 更新文件**：契約增補與 wiki 06 要寫進以下內容：
   - 「字」的算法；
   - headline 截斷規則；
   - groups 可能是空清單；
   - 各任務各自的 prompt 版本號。
