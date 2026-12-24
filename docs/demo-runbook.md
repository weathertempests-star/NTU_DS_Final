# Demo Runbook（12/15 簡報現場與 12/28 影片，10 分鐘）

> 12/24 起，搜尋框輸入中文描述時「AI 解析」在建議清單最前面，按 Enter 就執行；勾選論文後的工具列多了「收藏」。路徑與快取不變。
>
> 12/23 介面改版：點擊路徑與快取都不變，但畫面位置不同，差異見第 4 節開頭。12/23 以 `DEMO_OFFLINE=1` 重跑全部路徑，AI 功能全部命中快取。

目標：用 `DEMO_OFFLINE=1` 啟動，所有 AI 功能只讀本機快取（不連網、不花錢、不會因限流卡住）。快取的產生方式見文末。

## 0. 前一天確認

- `app/data_cache/llm_cache.sqlite`、`openalex.sqlite`、`timeline/` 都在（這些不進 git）。
- OpenAlex 爬蟲已停止（不要在簡報時寫入 `openalex.sqlite`，否則代表論文可能換掉，快取就對不上）。
- 不要改停用詞、`TERMS_VERSION` 或 prompt 版本：快取鍵包含它們，改了離線就查不到。
- 若要展示「用詞依據：標題＋摘要」，先跑 `python -m app.backend.scripts.build_abstract_terms`（demo 4 類＋前 6 大類）。預設仍是「標題」；切換不影響 AI 解讀的快取。
- 筆電插電、關掉其他吃記憶體的程式（後端約 4 GB）。

## 1. 啟動後端（PowerShell 視窗 A，repo 根目錄）

```powershell
cd "D:\MasterDegree\Second Year\DS\Final"
# 8000 已被舊後端佔用時，先找出並關掉它
Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object OwningProcess
# Stop-Process -Id <上一行的 PID>

$env:DEMO_OFFLINE = "1"
python -m uvicorn app.backend.main:app --host 127.0.0.1 --port 8000
```

看到 `Application startup complete.` 後，在另一個視窗確認離線模式：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
# 應該是 status=ok、n=2138591、offline=True
```

`offline` 不是 `True` 就是環境變數沒帶到：關掉後端，在**同一個**視窗重設 `$env:DEMO_OFFLINE = "1"` 再啟動。

## 2. 暖機（PowerShell 視窗 C，repo 根目錄）

```powershell
cd "D:\MasterDegree\Second Year\DS\Final"
python -m app.backend.warmup --base http://127.0.0.1:8000
```

- 載入資料，並請求 cs.CL、cs.CV、cs.LG、stat.ML 和首頁「論文最多的類別」前 6 個類別的時間軸，再跑一次建議起點年份的代表論文查詢。
- 只發 GET，不呼叫 LLM。
- 每行都要是 `ok`，最後印 `done`。
- 參考時間（12/13 實測）：
  - health 約 3 秒，第一次代表論文查詢約 4 秒。
  - 已有快取的時間軸 < 0.2 秒。
  - 沒有快取的大類別第一次要算排列檢定：hep-ph 27.6 秒、hep-th 19.1 秒、quant-ph 16.8 秒、gr-qc 10.1 秒。算完會寫進 `app/data_cache/timeline/`，之後重啟也直接讀檔。

## 3. 啟動前端（PowerShell 視窗 B）

```powershell
cd "D:\MasterDegree\Second Year\DS\Final\app\frontend"
npm run dev
```

瀏覽器開 <http://localhost:5173>（前端把 `/api` 轉到 8000）。如果後端改用別的埠，啟動前端前先設 `$env:API_TARGET = "http://127.0.0.1:<埠>"`。

## 4. 點擊路徑（10 分鐘）

12/23 改版後的位置：首頁「建議起點」卡片改成四列小型時間軸（點整列進入）；時間軸的年份按鈕就在圖的橫軸上；前後研究頁上方是時間圖，點清單標題或圖上的圓點會在右側顯示摘要，要換種子按「設為種子 →」；每一頁的頂列都有搜尋框。

下面每個 AI 功能（AI 解析、AI 解讀、AI 判讀關係、AI 草擬 related work）都已經有快取。只要按照這裡的順序與選項點，就會立刻出結果。畫面不再標示模型與快取來源；要確認是否命中快取，看 `app/data_cache/llm_usage.jsonl` 的行數有沒有增加。

介面用詞在 12/13 統一過（見 [ui-glossary.md](ui-glossary.md)）。簡報講稿（`presentation/notes_zh.py`）與投影片截圖仍是舊用詞，現場對照：

| 講稿／截圖上的舊用詞 | 現在畫面上的用詞 |
|---|---|
| 「怎麼算的？」 | 「計算方式」 |
| AI 解讀卡、AI 轉變卡 | 轉向解讀（按鈕「AI 解讀」） |
| AI 解讀關係 | AI 判讀關係 |
| 後續發展 | 後續研究 |
| 追前後脈絡 → | 查前後研究 → |
| 以此為種子 → | 設為種子 → |
| 頁尾資料來源、「AI 生成，請核對原文」、模型名稱與「來自快取」 | 已移除 |

| 時間 | 畫面 | 操作 | 要講的重點 |
|---|---|---|---|
| 0:00–1:00 | 首頁 | 不操作，指標題與「建議起點」 | 痛點：論文清單看不出研究怎麼演變 |
| 1:00–3:30 | cs.CL 時間軸 | 搜尋框輸入 `cs.CL` 按 Enter，會落在 2015 年。在右側「轉向解讀」按「AI 解讀」，再依序點 2019、2020 年，每年都按一次 | 時期條：grammars → recurrent neural → transformer。轉向程度只講三級用詞，倍數受篇數影響（「計算方式」說明卡） |
| 3:30–6:00 | 縱向查詢 | 點 2013 年，按「AI 解讀」，再點代表論文 *Efficient Estimation of Word Representations…*（word2vec）。按「AI 判讀關係」看脈絡圖；切到「只看 cs.CL」再按一次。勾前人研究前 4 篇，按「AI 草擬 related work」 | 前人研究／後續研究兩欄；清單上方的搜尋條件與「技術細節」裡的 filter JSON、實測查詢時間；引用證據標籤（✓ 被種子引用、✓ 引用種子、無引用證據） |
| 6:00–7:30 | 第二個類別 | 回首頁點建議起點 cs.CV（落在 2015），按「AI 解讀」；再點 2021 年 | 2015 年深度學習進入；2021 年 transformer、contrastive |
| 7:30–9:00 | 為什麼要快 | 在任一結果清單上方打開「技術細節」 | 一次互動 = 數十次 filtered 查詢，所以需要快的 filtered ANN（C 方法：recall 1.0、約 1.2 ms） |
| 9:00–10:00 | 限制 | 不操作 | 標題向量的字面相似、倍數不能跨年比；個別作者每年篇數少，逐年轉向大多不顯著 |

### 也已經有快取、時間夠或被問到時可以點的

- 首頁「範例」chip（chip 文字就是快取鍵，沒有改）：
  - 一次只點一個：點了之後建議清單會蓋住其他 chip。要換別的 chip，先清空搜尋框。
  - `電腦視覺` → 「AI 解析「電腦視覺」」→ cs.CV。
  - `2018 到 2022 年自然語言處理的轉變` → 「AI 解析」→ cs.CL，只顯示 2018–2022，落在 2020。
- cs.CL：2013–2020 每一年，以及 2022。
- cs.CV：2015、2021。
- 首頁四個類別的時間軸：
  - cs.LG 落在 2017（↑ generative adversarial）。
  - stat.ML 落在 2017（↑ deep · neural · adversarial）。
  - stat.ML 不要點 2021：那年 23.98× 是跨類別投稿造成的假象（wiki 08 L12），也沒有快取。
- *Attention Is All You Need* 當種子：
  - 網址列輸入 <http://localhost:5173/vertical/858497>。
  - 「全 arXiv」按「AI 判讀關係」，勾前人研究前 4 篇，按「AI 草擬 related work」。
  - 切到「只看 cs.CL」，再按一次「AI 判讀關係」。

- 作者時間軸（12/23 新增，不需要快取）：
  - 搜尋框輸入 `yoshua bengio`，選作者建議的第一筆，會落在 2014 年；頁面底部自動比較前後期用詞。
  - *Attention Is All You Need* 頁面的「只看作者…」選 Noam Shazeer，前後兩欄只剩這位作者列名的論文。
  - 作者頁的「AI 解讀」**沒有快取**，離線時不要按。
- 收藏與推薦論文（12/24 新增，不需要登入，也不需要快取）：
  - 在代表論文或前後研究頁按標題右邊的收藏圖示，收藏 3–5 篇，可以刻意橫跨兩個主題。
  - 右上角「收藏」→「推薦論文」。要講的是清單上方那一句：每篇收藏各做一次 filtered ANN，已收藏的寫在 filter 裡排除；打開「技術細節」可以看到 `not` 條件。
  - 類別選單改成別的類別，結果會立刻換成那個類別裡相近的論文。
  - 帳號只要帶到「登入後換瀏覽器也看得到」。錄影時不要拍到真的救援碼；示範用的帳號事後在帳號頁刪除。

## 5. 出狀況時

| 症狀 | 處理 |
|---|---|
| 顯示「AI 解讀無法使用（離線且這一年無快取）」，或 AI 解析／判讀／草擬「無法使用（離線且無快取）」 | 點到沒有快取的年份或組合。改點上面列出的年份。勾選的論文必須是同樣的 4 篇，草稿才會命中快取。不要現場切回線上模式 |
| 顯示「暫時失敗」 | 只有線上模式會出現（限流或連線問題）。按「重試」；連續失敗就跳過，代表論文與縱向查詢不受影響 |
| 頁面一直轉圈或「…載入失敗」 | 看視窗 A 有沒有錯誤；`Invoke-RestMethod http://127.0.0.1:8000/api/health` 確認後端活著。死掉就照第 1 步重啟，再跑第 2 步暖機（約 1 分鐘） |
| 前端打不開 | 視窗 B 重跑 `npm run dev`；5173 被佔用時 Vite 會改用 5174，看它印出的網址 |
| 時間軸第一次開很慢 | 該類別沒有暖機到；等它算完（大類別約 10–30 秒），或改點 cs.CL／cs.CV |
| 什麼都不行 | 改放錄好的截圖：`app/frontend/e2e-real/screenshots/`（01-home、02a-timeline-2015、02-timeline-2013、03a-vertical-all-llm、04-vertical-llm、05-draft-drawer） |

## 附錄：重建或擴充 demo 快取（需要 API key，會花錢）

`app/frontend/e2e-real/real.spec.js` 有兩個測試：
- 主路徑：cs.CL → word2vec。
- 「demo 快取」：上面列出的其他點擊。

```powershell
# 視窗 A：用自己的埠，不要動使用中的 8000
cd "D:\MasterDegree\Second Year\DS\Final"
$env:DEMO_OFFLINE = "0"
python -m uvicorn app.backend.main:app --host 127.0.0.1 --port 8010

# 視窗 B
cd "D:\MasterDegree\Second Year\DS\Final\app\frontend"
$env:API_TARGET = "http://127.0.0.1:8010"
npx playwright test -c playwright.real.config.js
```

1. 關掉後端：
   - 用 `Get-NetTCPConnection -LocalPort 8010 -State Listen` 找出 PID，再 `Stop-Process`。
   - 確認 8010 已經沒人在聽。
2. 改用 `$env:DEMO_OFFLINE = "1"` 重啟後端，確認 `/api/health` 回 `offline=True`，再跑一次測試。
3. 兩個測試都要通過，而且 `app/data_cache/llm_usage.jsonl` 的行數不能增加。

用量與費用記錄在 `llm_usage.jsonl`。12/13 擴充時：
- 新增 15 行（3 次 parse-query、9 次 shift、2 次 relations、1 次 related-work），約 0.38 美元。
- 離線重跑兩個測試共 25 個 LLM 請求，全部命中快取，`llm_usage.jsonl` 維持 38 行。
