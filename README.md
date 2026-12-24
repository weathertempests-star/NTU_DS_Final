# 研究時間軸探索器（arXiv Filtered ANN）

資料科學期末專案。Part I（WANDS 商品搜尋）在 [part1/](part1/README.md)；以下是 Part II。在 2,138,591 篇 arXiv 論文標題向量上做 **filtered ANN**（帶篩選條件的近似最近鄰搜尋），並做成 Web 應用：

- **時間軸**：選一個類別（如 `cs.CL`）或一位作者，看每年論文數、轉向程度與每年代表論文。
- **縱向查詢**：點一篇論文，找出它的「前人研究」（更早、語意相近）與「後續研究」（更晚、語意相近）。
- **收藏與帳號**：收藏論文、作者、類別、搜尋條件，可加筆記、分清單、匯出 BibTeX，也可以貼上 arXiv 編號或 BibTeX 匯入，並依收藏推薦相近的論文。不登入也能用（存在瀏覽器）；註冊帳號後存在後端，換瀏覽器登入也看得到。
- **引用證據與 AI 功能**（選用）：OpenAlex 引用資料；Claude API 的「AI 解析」（首頁查詢）、「AI 解讀」（年份轉向）、「AI 判讀關係」與「AI 草擬 related work」。介面用詞見 [docs/ui-glossary.md](docs/ui-glossary.md)。

技術：後端 FastAPI（Python），前端 Vue 3 + Vite，資料全部在本機 RAM。設計細節見 [wiki/](wiki/README.md)。

本文件帶你從零開始，在自己的電腦上把整個系統跑起來。

---

## 目錄

1. [系統需求](#1-系統需求)
2. [取得程式碼](#2-取得程式碼)
3. [放入資料集](#3-放入資料集)
4. [建立 Python 環境](#4-建立-python-環境)
5. [設定 .env](#5-設定-env)
6. [產生衍生資料](#6-產生衍生資料)
7. [啟動後端](#7-啟動後端)
8. [啟動前端](#8-啟動前端)
9. [執行測試](#9-執行測試)
10. [Part II 的 benchmark](#10-part-ii-的-benchmark)
11. [常見問題](#11-常見問題)

---

## 1. 系統需求

| 項目 | 需求 |
|---|---|
| 作業系統 | Windows 10/11、macOS、Linux 皆可 |
| Python | **3.11 以上**（3.11 與 3.13 皆測試通過；建議 3.13） |
| Node.js | **22.12 以上**（或 20.19 以上；Vite 8 的要求），含 npm；開發用 24 |
| Git | 任一近期版本 |
| 記憶體 | **建議 16 GB**；後端把向量整份載入 RAM，實測約佔 4 GB，啟動時至少要有 6 GB 可用 |
| 磁碟 | 約 15 GB 可用空間（壓縮檔 + 解壓後約 6.7 GB + 衍生資料） |
| 網路 | 安裝套件時需要；執行時只有 OpenAlex 與 Claude API 功能需要 |

確認版本：

```bash
python --version   # Python 3.11 以上
node --version     # v22.12 以上（或 v20.19 以上）
npm --version
```

> 以下指令若沒有特別說明，都在 **repo 根目錄**（有 `README.md` 的那層）執行。
> 指令區塊分成 **Windows (PowerShell)** 與 **macOS / Linux (bash)** 兩種時，選你的系統那一種；沒有分的區塊兩邊都能用。
> Windows 請用 **PowerShell**（不是 cmd.exe）。
> 會開好幾個終端機：**終端機 A** 跑後端、**終端機 B** 跑前端、需要時再開一個下其他指令。每個新開的 Python 終端機都要先啟用 venv（第 4 節）。

---

## 2. 取得程式碼

```bash
git clone https://github.com/weathertempests-star/NTU_DS_Final.git
cd NTU_DS_Final
```

---

## 3. 放入資料集

資料集**不在 git 裡**（太大）。請從課程提供的位置取得 `arxiv.tar.gz`，放到 repo 的 `Dataset/` 資料夾後解壓到 `Dataset/arxiv/`。

Windows (PowerShell)（Windows 10 以上內建 `tar`）：

```powershell
New-Item -ItemType Directory -Force Dataset\arxiv
tar -xzf Dataset\arxiv.tar.gz -C Dataset\arxiv
```

macOS / Linux (bash)：

```bash
mkdir -p Dataset/arxiv
tar -xzf Dataset/arxiv.tar.gz -C Dataset/arxiv
```

解壓後應該有這 4 個檔案：

```
Dataset/arxiv/
├── vectors.npy      # 3.1 GB，(2138591, 384) float32 標題向量
├── payloads.jsonl   # 3.5 GB，每行一篇論文的 metadata
├── tests.jsonl      # 89 MB，benchmark 用的 query
└── filters.json     # 篩選條件的候選值
```

> 若解壓出 `._filters.json` 之類的 `._` 開頭檔案（macOS 壓縮的附帶檔），可以直接刪掉。

---

## 4. 建立 Python 環境

建議用虛擬環境（venv），不要裝進系統的 Python。

Windows (PowerShell)：

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

macOS / Linux (bash)：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

啟用成功後，命令列前面會出現 `(.venv)`。**之後每開一個新的終端機，都要先重新啟用一次**（執行上面第二行）。

> PowerShell 若出現「因為這個系統上已停用指令碼執行」，見 [常見問題](#11-常見問題)。

---

## 5. 設定 .env

Windows (PowerShell)：

```powershell
Copy-Item .env.example .env
```

macOS / Linux (bash)：

```bash
cp .env.example .env
```

用文字編輯器打開 `.env`，依需要填入：

| 變數 | 必填？ | 說明 |
|---|---|---|
| `ANTHROPIC_API_KEY` | 選填 | Claude API key，用於 AI 解析、AI 解讀、AI 判讀關係與 AI 草擬 related work。到 <https://platform.claude.com/settings/keys> 建立。不填時 LLM 區塊會自動隱藏，其他功能照常。 |
| `OPENALEX_API_KEY` | 選填 | OpenAlex key；不填也能用（速度較慢）。到 <https://openalex.org/settings/api> 取得。 |
| `OPENALEX_MAILTO` | 選填 | 你的聯絡信箱，OpenAlex 建議附上。 |
| `ARXIV_DATA_DIR` | 預設即可 | 資料集位置，預設 `Dataset/arxiv`。 |
| `DATA_CACHE_DIR` | 預設即可 | 衍生資料位置，預設 `app/data_cache`。 |
| `USER_DATA_DIR` | 預設即可 | 帳號與收藏的位置，預設 `app/user_data`。這是使用者資料，刪掉就無法復原；要備份就在後端停止時複製整個資料夾。 |
| `LLM_MODEL` | 預設即可 | Claude 模型，預設 `claude-opus-5-5`。換模型後 LLM 快取不會命中（快取鍵含模型名稱）。 |
| `DEMO_OFFLINE` | 預設即可 | `1` = 不連網，OpenAlex 與 LLM 只讀本機快取（簡報、錄影時用，見 [Demo 模式](#demo-模式demo_offline1)）。預設 `0`。 |

`.env` 已被 `.gitignore` 排除，**不要把 key 提交到 git**。

> 若改了 `ARXIV_DATA_DIR` 或 `DATA_CACHE_DIR`，第 6 節 `prepare_data` 的兩個路徑參數也要改成相同位置（腳本不讀 `.env`）。

---

## 6. 產生衍生資料

後端需要從 `payloads.jsonl` 預先算出的索引（時間、類別 posting list、arXiv id 等）。只要做一次；腳本會完整讀過 3.5 GB 的 `payloads.jsonl`，請耐心等它結束：

```bash
python -m app.backend.scripts.prepare_data Dataset/arxiv app/data_cache
```

完成後 `app/data_cache/` 會有 `v1_ts.npy`、`line_offsets.npy`、`labels_*.npy`、`arxiv_ids.txt`、`meta.json` 等檔案。

接著建立**文字搜尋**用的標題詞索引（約 1 分鐘，輸出 `app/data_cache/search/`，約 74 MB）：

```bash
python -m app.backend.scripts.build_title_index
```

沒建也能跑，只是首頁會提示「尚未建立標題索引」、`/search` 頁會提示要先建索引。filtered ANN（`router` 引擎）的索引在後端啟動時於背景建立（全量單獨跑約 3 秒，與其他請求同時進行時可到 20 秒；建好前自動改用精確搜尋），不必另外執行。`python -m app.backend.warmup` 會一併觸發。

（選用）時間軸的「用詞依據：標題＋摘要」要讀每篇摘要。2 萬篇以下的類別第一次切換時現算；更大的類別要先建詞表（demo 4 類＋論文最多的前 6 類，輸出 `app/data_cache/timeline/termtable_ta_*.npz`）：

```bash
python -m app.backend.scripts.build_abstract_terms                          # 或 --categories cs.CL hep-ph
```

沒建時切到「標題＋摘要」會提示「尚未建立摘要詞表」並維持標題。

### （選用）抓 OpenAlex 引用資料

論文卡片上的「被引次數／重要程度」徽章需要先把 OpenAlex 資料抓進本機 SQLite（`app/data_cache/openalex.sqlite`）。免費、可中斷後續抓：

```bash
python -m app.backend.openalex.crawler --label cs.CL               # 抓整個 cs.CL（38,147 篇）
python -m app.backend.openalex.crawler --label cs.CL --limit 500   # 先抓 500 篇試試
```

不抓也能跑，只是不會顯示引用徽章。

### （選用）建立作者索引

作者搜尋、作者時間軸與「只看作者」範圍需要作者索引。來源是上一步抓下來的 OpenAlex 資料，不連網（全量約 3 分鐘，輸出 `app/data_cache/authors/`，約 90 MB）：

```bash
python -m app.backend.scripts.build_author_index
```

沒建時，畫面不會出現作者相關功能，其他功能照常。

---

## 7. 啟動後端

在**終端機 A**，位於 repo 根目錄（**不是** `app/`），並且已啟用 venv：

```bash
python -m uvicorn app.backend.main:app --port 8000
```

看到 `Application startup complete.` 就代表啟動了。啟動後會在背景預熱（載入資料約 4 GB、標題索引、OpenAlex 快照，並建立 filtered ANN 索引），全量約 1 分鐘；看到 `prewarm done` 之後請求就不必再等。預熱完成前送出的第一個請求會等它完成。

> 更新程式碼（`git pull`）之後一定要**重新啟動 uvicorn**：沒有加 `--reload` 的後端會一直跑舊程式。例如首頁輸入論文標題時出現「後端沒有論文搜尋 API」，就是後端還是更新前啟動的。另開一個終端機確認：

Windows (PowerShell)：

```powershell
Invoke-RestMethod http://localhost:8000/api/health
```

macOS / Linux (bash)：

```bash
curl http://localhost:8000/api/health
```

回應中 `status` 為 `ok`、`n` 為 `2138591` 就成功了：

```
{"status":"ok","n":2138591,"engine":"exact","offline":false}
```

也可以用瀏覽器打開 <http://localhost:8000/docs> 看所有 API。

**讓這個終端機保持開著**，前端要連它。

### Demo 模式（`DEMO_OFFLINE=1`）

簡報或錄影時，用離線模式啟動：AI 功能只讀本機快取（`app/data_cache/llm_cache.sqlite`），不連網、不花錢，也不會因為限流卡住。快取沒有的請求會顯示「AI 解讀無法使用（離線且這一年無快取）」或「AI 判讀無法使用（離線且無快取）」等訊息，其他功能照常。

```powershell
$env:DEMO_OFFLINE = "1"
python -m uvicorn app.backend.main:app --host 127.0.0.1 --port 8000
# 另一個視窗：確認 offline=True，並暖機（載入資料、預先算好熱門類別的時間軸，只發 GET）
Invoke-RestMethod http://127.0.0.1:8000/api/health
python -m app.backend.warmup --base http://127.0.0.1:8000
```

完整步驟（啟動、暖機、10 分鐘點擊路徑、出狀況時怎麼辦、怎麼重建快取）見 [docs/demo-runbook.md](docs/demo-runbook.md)。

---

## 8. 啟動前端

開**終端機 B**（前端不需要 venv），從 repo 根目錄：

```bash
cd app/frontend
npm install        # 第一次才需要
npm run dev
```

用瀏覽器打開 <http://localhost:5173>。前端會把 `/api` 請求轉給 `http://localhost:8000` 的後端。

試用：搜尋 `cs.CL` → 點時間軸上的 2013 年 → 點一篇代表論文 → 看「前人研究」與「後續研究」。想留下的論文按標題右邊的收藏圖示，之後從右上角「收藏」整理，或看「推薦論文」。

帳號是選用的：右上角「登入」→「註冊帳號」，只需要帳號與密碼，不收 email。註冊時顯示的救援碼是忘記密碼時唯一的重設方式，請存起來。

### 沒有資料集也想先看介面？

前端內建 mock 資料，不需要後端與資料集：

```bash
cd app/frontend
npm install
npm run dev:mock
```

### 打包成靜態檔（選用）

```bash
cd app/frontend
npm run build      # 輸出到 app/frontend/dist/
```

---

## 9. 執行測試

### 後端單元測試（pytest）

在 repo 根目錄、已啟用 venv 的終端機執行（若你剛才在 `app/frontend`，先 `cd ../..` 回到根目錄）。

單元測試只用**小型資料**（`Dataset/arxiv` 的前 200,000 筆），要先建立一次。測試程式寫死讀 `Dataset/arxiv_small/` 與 `app/data_cache_small/`，**路徑請不要改**；需要先完成第 3 節的資料集解壓：

```bash
python -m app.backend.scripts.make_subset Dataset/arxiv Dataset/arxiv_small 200000
python -m app.backend.scripts.prepare_data Dataset/arxiv_small app/data_cache_small
```

然後執行：

```bash
python -m pytest app/backend -q
```

預期結果：`427 passed, 1 skipped`（12/24）（skip 的是小型資料裡剛好沒有符合情境的資料，正常）。測試不會連網路，也不會花 API 費用。

> 沒有建小型資料時，大部分測試會被自動 skip，不算失敗。

### 前端端到端測試（Playwright）

以下都在 `app/frontend` 目錄執行。第一次需要安裝瀏覽器：

```bash
cd app/frontend
npx playwright install chromium
```

**mock 版**（不需後端與資料集；會自己在 port 5199 開 Vite）：

```bash
npx playwright test
# 預期：38 passed
```

**真實後端版＝demo 快取重建工具**（會自己在 port 5198 開 Vite）。前兩個測試把 demo 會點的路徑全部點過一次（另外三個檢查論文搜尋、作者功能、收藏與帳號，不呼叫 LLM；帳號測試會建立一個 `e2e…` 帳號，最後刪除）：
- 主路徑：cs.CL 的轉向解讀 → word2vec 縱向查詢 → AI 判讀關係 → related-work 草稿。
- 「demo 快取」：首頁範例 chip、更多年份、建議起點卡片、*Attention Is All You Need* 種子。

用法：
- 以 `DEMO_OFFLINE=0` 跑：沒有快取的 AI 請求會**呼叫 Claude API、產生費用**，結果寫進本機快取。同樣的輸入之後都走快取，不重複計費。
- 以 `DEMO_OFFLINE=1` 再跑一次：確認全部命中快取，而且 `app/data_cache/llm_usage.jsonl` 沒有新增行。

執行前需要：
- 完成第 6 節的全量 `prepare_data`，並把 OpenAlex 資料抓完。
- 啟動後端。不在 8000 時，用 `API_TARGET` 指向它。

```bash
npx playwright test -c playwright.real.config.js
# 後端在別的埠：API_TARGET=http://127.0.0.1:8010 npx playwright test -c playwright.real.config.js
```

步驟細節見 [docs/demo-runbook.md](docs/demo-runbook.md) 附錄。

> 這兩種 E2E 測試都會覆寫 `e2e/screenshots/`、`e2e-real/screenshots/` 裡的截圖。不想提交這些變動的話，跑完用 `git checkout -- app/frontend/e2e/screenshots app/frontend/e2e-real/screenshots` 還原。

---

## 10. Part II 的 benchmark

課程要求的 A（exact）、B（HNSW post-filter）與 C（自己的方法 `FilterRouter`）可用以下指令重現（需要 `faiss-cpu`，已含在 `requirements.txt`）：

```bash
# A + B：1,000 題
python Term_Project_Part_II_filtered_bench.py Dataset/arxiv --queries 1000

# 加上 C
python Term_Project_Part_II_filtered_bench.py Dataset/arxiv --queries 1000 --threads 8 --plugin Term_Project_Part_II_my_method.py
```

執行輸出與逐題結果在 [reports/evidence/](reports/evidence/README.md)。結果與分析見 [wiki/02](wiki/02-benchmark-a-b.md)、[wiki/03](wiki/03-method-c.md)。

---

## 11. 常見問題

| 狀況 | 原因與解法 |
|---|---|
| PowerShell 執行 `Activate.ps1` 出現「已停用指令碼執行」 | 執行一次 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`，再重新啟用 venv。 |
| `ModuleNotFoundError: No module named 'app'` | 沒有在 repo 根目錄執行。`uvicorn`、`pytest`、`python -m app...` 都要在根目錄跑。 |
| `ModuleNotFoundError: No module named 'fastapi'`（或其他套件），或 `uvicorn` / `pytest` 找不到指令 | 沒有啟用 venv。執行第 4 節的啟用指令（命令列前面要有 `(.venv)`）。 |
| `pip install` 找不到 `numpy` 等套件的版本 | Python 版本太舊，請用 3.11 以上（建議 3.13）。 |
| 首頁打論文標題沒有列出論文，或 `/search` 頁顯示「後端沒有論文搜尋 API」 | 後端是更新前啟動的舊行程（`/api/search` 回 404）。關掉它重新啟動 uvicorn；若顯示「尚未建立標題索引」，執行 `python -m app.backend.scripts.build_title_index`。 |
| uvicorn 出現 `address already in use` / `WinError 10048` | 8000 port 已被佔用（可能是另一個還開著的後端）。關掉它，或改用 `--port 8001` 並把 `app/frontend/vite.config.js` 的 proxy 目標一起改成 8001。 |
| 登入或註冊時顯示「目前執行的後端沒有帳號功能」 | 後端是更新前啟動的舊行程。關掉它重新啟動 uvicorn。 |
| 忘記密碼 | 登入頁選「忘記密碼」，輸入註冊時的救援碼。救援碼也遺失就無法重設，只能重新註冊。 |
| 登入顯示「嘗試次數過多」 | 同一帳號 15 分鐘內試錯 5 次會暫停。等訊息寫的時間，或重新啟動後端（次數只記在記憶體）。 |
| Playwright 出現 `Port 5199 is already in use`（或 5198） | 之前的 Vite 還沒關（設定用 `--strictPort`，不會自動換 port）。關掉那個終端機或程序後再跑。 |
| 前端畫面出現「無法連線」或 API 錯誤 | 確認後端正在跑，且第 7 節的 health 檢查有回應，再按「重試」。原本就登入的話，後端起來後會自動恢復登入狀態。 |
| 後端第一次請求時被系統砍掉、或電腦變很慢 | 記憶體不足。後端實測約佔 4 GB，請確保至少 6 GB 可用 RAM；關掉其他大型程式。 |
| 顯示「AI 解析／解讀／判讀／草擬無法使用」 | 沒填 `ANTHROPIC_API_KEY`，或 `DEMO_OFFLINE=1` 且快取裡沒有這筆。屬於正常的降級行為。 |
| 顯示「暫時失敗」 | Claude API 限流、連線失敗或逾時（單次 45 秒、自動重試 1 次）。按「重試」即可，功能不會被隱藏。 |
| 沒有引用徽章 | 沒有抓該類別的 OpenAlex 資料，見第 6 節選用步驟。 |
| pytest 出現 `PermissionError: [WinError 5] ... pytest-of-<使用者>` | 系統暫存資料夾裡的舊 pytest 資料夾權限壞了。刪掉 `%TEMP%\pytest-of-<使用者>`，或改用 `python -m pytest app/backend/tests -q --basetemp=.pytest_tmp`。 |
| `npm run dev:mock` 在 Windows 失敗 | 請確認已拉到最新版（舊版用 `VITE_USE_MOCK=1` 語法，Windows 不支援；現在改用 `--mode mock`）。 |

---

## 專案結構

```
.
├── app/
│   ├── backend/            # FastAPI 後端
│   │   ├── main.py         # 進入點：uvicorn app.backend.main:app
│   │   ├── config.py       # 路徑與環境變數
│   │   ├── api/            # HTTP 路由
│   │   ├── accounts/       # 帳號、登入狀態、收藏（SQLite）
│   │   ├── services/       # 時間軸、縱向查詢、文字搜尋、推薦論文
│   │   ├── engine/         # filtered search 引擎（exact、router＝filtered ANN、lexical＝標題詞索引）
│   │   ├── data/           # 資料載入（向量、payload、索引）
│   │   ├── openalex/       # OpenAlex 爬蟲與快取
│   │   ├── llm/            # Claude API 與快取
│   │   ├── scripts/        # prepare_data、make_subset、build_title_index、build_author_index、bench_router、eval_app、eval_recommend
│   │   ├── warmup.py       # demo 前暖機（python -m app.backend.warmup）
│   │   └── tests/          # pytest
│   ├── frontend/           # Vue 3 + Vite 前端（含 mock 與 Playwright 測試）
│   ├── data_cache/         # 衍生資料（自動產生，不進 git）
│   └── user_data/          # 帳號與收藏（自動產生，不進 git；刪掉無法復原）
├── Dataset/                # 資料集（自行放入，不進 git）
├── Term_Project_Part_II_filtered_bench.py   # Part II benchmark harness
├── Term_Project_Part_II_my_method.py        # Part II C 方法
├── part1/                  # Part I（WANDS）notebook 與結果
├── partc/                  # C 方法的分析與測試腳本
├── analysis/               # 資料集分析腳本
├── docs/contracts/         # 開發契約（資料格式、介面）
├── wiki/                   # 專案文件
├── requirements.txt
└── .env.example
```
