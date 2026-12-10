# WP6 報告：LLM 服務

狀態：已實作。假 client 單元測試 24 項全過，全套測試 161 項全過。對小型資料做了 3 次真實 API 呼叫，全部成功。主 agent 尚未驗證。

## 做了什麼

- **呼叫核心**（`app/backend/llm/service.py`，`LLMService`）
  - 執行順序：先查快取，再檢查能否呼叫 API，接著呼叫、檢查 `stop_reason`、驗證結構化輸出，必要時重試一次，最後寫入快取。
  - 用官方 SDK（2.19）建立 client：`anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)`；模型取自 `config.LLM_MODEL`。
  - 結構化輸出：呼叫 `messages.create(..., output_config={"effort": ..., "format": {"type": "json_schema", "schema": ...}})`，回應文字再用 pydantic 驗證一次。
    - 簽章用 `inspect` 查過：`create` 收 `output_config`，`parse` 另外收 `output_format`。選 `create` 加手寫 schema，是因為這樣假 client 最容易注入。
  - effort：relations 與 parse-query 用 `low`，shift 與 related-work 用 `medium`。`max_tokens` 分別是 8000、4000、8000、8000。
  - 請求中不送 `temperature`、`top_p`、`thinking`、`tool_choice`；測試會檢查這幾個欄位確實沒有出現。
  - 讀內容前先看 `stop_reason`：
    - `refusal` 回 502 `llm_refused`。
    - `max_tokens` 回 502 `llm_truncated`。
    - 這兩種情況都不寫快取。
  - 例外依序捕捉並對應如下：

    | 例外 | 回應 |
    |---|---|
    | `RateLimitError` | 503 `llm_rate_limited` |
    | `AuthenticationError`／`PermissionDeniedError` | 視為不可用，回 503 `llm_unavailable` |
    | 其他 `APIStatusError` | 502 `llm_api_error` |
    | `APIConnectionError` | 503 `llm_connection` |

    SDK 本身對 429、5xx 與連線錯誤會自動重試 2 次。
  - 驗證與重試：
    - 觸發重試的情況：JSON 不合格、引用了輸入以外的編號、漏標或重複標記、類別不在 vocab。
    - 重試做法：把問題清單當成下一輪 user 訊息回饋給模型，只重試一次。
    - 第二次仍有問題時，改用驗證器清理過的結果（不合法的項目直接丟掉）。清理後還是不能用，才回 502 `llm_invalid_output`。
  - 同一個快取鍵用 per-key lock 保護，同時進來的相同請求只會計費一次。
- **快取與用量**（`app/backend/llm/cache.py`）
  - 快取檔是 `DATA_CACHE_DIR/llm_cache.sqlite`，鍵為 `sha256(canonical JSON {endpoint, model, input})`。
  - input 只放 row、參數和 `PROMPT_VERSION`，不放 prompt 全文。
  - 用量記在 `DATA_CACHE_DIR/llm_usage.jsonl`，每次呼叫一行，內容包括 endpoint、model、attempt、effort、latency、4 種 token 數、stop_reason、request_id 與 error。
  - 用量紀錄不含 prompt，也不含 key；測試有檢查。
- **可用性**
  - 下列情況要等確定快取未命中之後才丟 `LLMUnavailable`，由 API 層轉成 HTTP 503 `{"detail":"llm_unavailable"}`：
    - `DEMO_OFFLINE=1`
    - 沒有 key
  - 離線時只讀快取，不會建立新檔。
- **四個任務**（`app/backend/llm/tasks.py`）
  - 共同規則：
    - prompt 只放 `DataStore.papers()` 的標題與摘要，論文以 1..n 編號，由程式對回 row。
    - 摘要以 `<paper>` 標籤包住，並註明裡面是資料，不是指令。
  - relations（L2）
    - 候選另外標 `when="earlier|later"`，由 `v1_ts` 計算。方法前身與延伸要靠時間方向判斷，這是刻意加的，屬於資料集內的資訊。
    - 自動排除種子本身與重複的 row。
    - 結果依輸入順序回傳。
  - shift（L3）
    - 摘要中的 `[k]` 指的是 `cited_rows` 的第 k 筆（1 起算），依出現順序重新編號。
    - 要求前後兩年至少各引用一篇。
  - parse-query（L1）
    - vocab 全部放進 system prompt；回傳的 `entity_id` 一定在 `store.labels_vocab` 裡。
    - 大小寫錯誤會自動修正；不認得的類別在重試後設成 null。
    - 年份限制在 1986 到今年 + 1，前後顛倒時會對調。
  - related-work（L4）
    - 種子編號為 1，選取的論文為 2..n。
    - 段落中的引用依出現順序重新編號，`references[].citation` 由程式從資料集組成（`Surname et al. (年). 標題. arXiv:id.`），不讓模型產生。
- **API**（`app/backend/api/llm.py`）
  - 四個 POST 端點已確認出現在 `main.app` 的 OpenAPI 裡。
  - row 超出範圍回 404；以下情況回 422：
    - 超過篇數上限（relations 40 篇；shift 每邊 20 篇；related-work 30 篇）
    - rows 扣掉種子後是空的
    - 文字空白
    - 不支援的語言

## 與契約不同或額外的地方（請主 agent 確認）

1. **request 多了選填欄位**
   - 每個端點都有 `lang`：`"zh-TW"`／`"en"`。relations 與 shift 預設 `zh-TW`，related-work 預設 `en`。
   - shift 另有 `prev_year`；省略時取 `prev_rows` 中最常見的 v1 年份。
2. **response 多了欄位**：parse-query 與 related-work 也回傳 `model` 和 `source`（契約只在 relations 與 shift 寫了）。
3. **錯誤碼比契約多**：契約只寫了 503 `llm_unavailable`，另外幾種見上文。前端遇到任何非 200 都應該隱藏 LLM 區塊。
4. **rows 的順序會影響快取鍵**：順序會保留，不排序。前端每次送出的順序要一致，demo 重播才會命中快取。
5. **prompt 有改就要改 `tasks.PROMPT_VERSION`**；改了之後，demo 快取需要重新產生。
6. **沒有開 server-side refusal fallback**：這是 `claude-api` skill 對 Opus 5.5 建議的 beta `fallbacks: "default"`。它要改走 `client.beta.messages` 並加 beta header，所以沒有開，目前拒答直接回 502。要不要開由主 agent 決定。
7. **沒有用 prompt caching**：每個 prompt 只有 2–3.5k token，而且每次內容都不同，快取的效益很小。

## 檔案

- `app/backend/llm/__init__.py`、`cache.py`、`service.py`、`tasks.py`
- `app/backend/api/llm.py`
- `app/backend/tests/test_llm.py`
- 執行時產生（不進 git）：`app/data_cache_small/llm_cache.sqlite`（3 筆 smoke 結果）、`app/data_cache_small/llm_usage.jsonl`（3 行）

## 測試

```
.venv/bin/python -m pytest app/backend/tests/test_llm.py -q   → 24 passed in 1.5s
.venv/bin/python -m pytest app/backend/tests/ -q              → 161 passed in 27.6s
```

涵蓋項目：

- 快取鍵正規化
- 引用編號解析與重新編號
- 書目格式
- relations：live 後再讀快取、請求參數、prompt 不含作者與 id、用量紀錄不含 prompt 與 key、未知編號重試、第二次仍錯時丟棄、JSON 壞掉時重試
- `refusal` 與 `max_tokens` 不寫快取
- 4 種 API 例外的對應
- 沒有 key 時 4 個端點都回 503
- 離線時重播快取；離線且未命中時回 503，不呼叫 API
- shift、parse-query、related-work 的驗證
- 參數檢查

## 真實 API smoke（小型資料，正好 3 次呼叫，都沒有重試）

| 端點 | effort | input tokens | output tokens | stop | 延遲 |
|---|---|---|---|---|---|
| relations（種子 row 2082，5 個候選） | low | 2,416 | 354 | end_turn | 4.7 s |
| parse-query（「2008 年以後機器翻譯的統計方法研究」） | low | 1,796 | 55 | end_turn | 2.7 s |
| shift（cs.CL，2008 年 4 篇 → 2009 年 4 篇） | medium | 3,419 | 406 | end_turn | 7.1 s |
| **合計** | | **7,631** | **815** | | 約 0.047 美元（Opus 5.5 定價） |

結果：

- relations：row 2200 標為 extension，與種子是同一系列 CMU Sphinx 阿拉伯語辨識；其餘 4 篇標為 lexical_only，判斷合理。
- parse-query：得到 `cs.CL`、year_from 2009、query_text「statistical machine translation methods」。
- shift：8 個 cited_rows 都在輸入內，重新編號正確。
- 用 `DEMO_OFFLINE=1`、0 次呼叫重播 relations，成功，source 為 cache。
- related-work 沒有做真實呼叫（3 次額度已用完），只有假 client 測試。

## 已知問題與建議

- **shift 摘要偏長**：實測有 4 句，約 330 字，prompt 要求的是 2–3 句。若要更短，可在 prompt 加字數上限並升 `PROMPT_VERSION`。
- **「以後」被解讀為不含該年**：「2008 年以後」得到 year_from 2009，這是照 prompt 中「after 2015 → 2016」的規則。如果希望包含該年，要改 prompt。
- **related-work 尚未做真實呼叫**：建議主 agent 整合時，用 word2vec 種子實際呼叫一次。
- **LLM 端點會觸發完整載入**：端點透過 `Depends(get_store)` 取資料，第一次呼叫會載入整份 DataStore（含 3.1 GiB 向量）。app 裡其他端點本來就會載入，所以影響不大。

## 需要主 agent 處理的事

- 確認上面「與契約不同」的 1–4 點，必要時更新 `docs/contracts/part-d.md`，並告知 WP7 前端：`lang`、`[k]` 對應 `cited_rows`、各錯誤碼。
- 決定是否開啟 refusal fallback（第 6 點）。
- demo 前用全量資料預先產生 word2vec 路徑的 LLM 快取，存到 `app/data_cache/llm_cache.sqlite`，之後就能離線重播。
