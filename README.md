# 研究時間軸探索器（arXiv Filtered ANN）

資料科學期末專案 Part II。在 2,138,591 篇 arXiv 論文標題向量上做 **filtered ANN**（帶篩選條件的近似最近鄰搜尋），並做成 Web 應用：

- **時間軸**：選一個類別（如 `cs.CL`），看每年篇數、研究方向轉向強度與每年代表作。
- **縱向查詢**：點一篇論文，找出它的「前人研究」（更早、語意相近）與「後續發展」（更晚、語意相近）。
- **引用證據與 AI 解讀**（選用）：OpenAlex 引用資料、Claude API 產生的摘要與排序。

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
| `ANTHROPIC_API_KEY` | 選填 | Claude API key，用於「AI 解讀」等 LLM 功能。到 <https://platform.claude.com/settings/keys> 建立。不填時 LLM 區塊會自動隱藏，其他功能照常。 |
| `OPENALEX_API_KEY` | 選填 | OpenAlex key；不填也能用（速度較慢）。到 <https://openalex.org/settings/api> 取得。 |
| `OPENALEX_MAILTO` | 選填 | 你的聯絡信箱，OpenAlex 建議附上。 |
| `ARXIV_DATA_DIR` | 預設即可 | 資料集位置，預設 `Dataset/arxiv`。 |
| `DATA_CACHE_DIR` | 預設即可 | 衍生資料位置，預設 `app/data_cache`（`.env.example` 沒列出，需要時自行加入）。 |
| `DEMO_OFFLINE` | 預設即可 | `1` = 不連網，OpenAlex 與 LLM 只讀本機快取（簡報、錄影時用）。預設 `0`。 |

`.env` 已被 `.gitignore` 排除，**不要把 key 提交到 git**。

> 若改了 `ARXIV_DATA_DIR` 或 `DATA_CACHE_DIR`，第 6 節 `prepare_data` 的兩個路徑參數也要改成相同位置（腳本不讀 `.env`）。

---

## 6. 產生衍生資料

後端需要從 `payloads.jsonl` 預先算出的索引（時間、類別 posting list、arXiv id 等）。只要做一次；腳本會完整讀過 3.5 GB 的 `payloads.jsonl`，請耐心等它結束：

```bash
python -m app.backend.scripts.prepare_data Dataset/arxiv app/data_cache
```

完成後 `app/data_cache/` 會有 `v1_ts.npy`、`line_offsets.npy`、`labels_*.npy`、`arxiv_ids.txt`、`meta.json` 等檔案。

### （選用）抓 OpenAlex 引用資料

論文卡片上的「被引次數／重要程度」徽章需要先把 OpenAlex 資料抓進本機 SQLite（`app/data_cache/openalex.sqlite`）。免費、可中斷後續抓：

```bash
python -m app.backend.openalex.crawler --label cs.CL               # 抓整個 cs.CL（38,147 篇）
python -m app.backend.openalex.crawler --label cs.CL --limit 500   # 先抓 500 篇試試
```

不抓也能跑，只是不會顯示引用徽章。

---

## 7. 啟動後端

在**終端機 A**，位於 repo 根目錄（**不是** `app/`），並且已啟用 venv：

```bash
python -m uvicorn app.backend.main:app --port 8000
```

看到 `Application startup complete.` 就代表啟動了。資料是在**第一次請求時**才載入記憶體（約 4 GB），所以第一個請求會等數十秒。另開一個終端機確認：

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

---

## 8. 啟動前端

開**終端機 B**（前端不需要 venv），從 repo 根目錄：

```bash
cd app/frontend
npm install        # 第一次才需要
npm run dev
```

用瀏覽器打開 <http://localhost:5173>。前端會把 `/api` 請求轉給 `http://localhost:8000` 的後端。

試試看：搜尋 `cs.CL` → 點時間軸上的 2013 年 → 點一篇代表作 → 看「前人研究」與「後續發展」。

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
python -m pytest app/backend/tests -q
```

預期結果：`173 passed, 1 skipped`（skip 的那個是小型資料裡剛好沒有符合情境的資料，正常）。測試不會連網路，也不會花 API 費用。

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
# 預期：3 passed
```

**真實後端版**（會自己在 port 5198 開 Vite，走完「cs.CL → 2013 → 縱向查詢 → AI 解讀」整個流程，單一測試上限 300 秒）。執行前需要：

- 已完成第 6 節的全量 `prepare_data`，並照第 7 節在終端機 A 啟動後端（port 8000）。
- `.env` 填了 `ANTHROPIC_API_KEY` 且 `DEMO_OFFLINE=0`：測試會點「AI 解讀」，**會呼叫 Claude API、產生少量費用**（同樣的輸入會走本機快取，不重複計費）。
- 建議先抓好 `cs.CL` 的 OpenAlex 資料（第 6 節選用步驟）。

```bash
npx playwright test -c playwright.real.config.js
```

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

結果與分析見 [wiki/02](wiki/02-benchmark-a-b.md)、[wiki/03](wiki/03-method-c.md)。

---

## 11. 常見問題

| 狀況 | 原因與解法 |
|---|---|
| PowerShell 執行 `Activate.ps1` 出現「已停用指令碼執行」 | 執行一次 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`，再重新啟用 venv。 |
| `ModuleNotFoundError: No module named 'app'` | 沒有在 repo 根目錄執行。`uvicorn`、`pytest`、`python -m app...` 都要在根目錄跑。 |
| `ModuleNotFoundError: No module named 'fastapi'`（或其他套件），或 `uvicorn` / `pytest` 找不到指令 | 沒有啟用 venv。執行第 4 節的啟用指令（命令列前面要有 `(.venv)`）。 |
| `pip install` 找不到 `numpy` 等套件的版本 | Python 版本太舊，請用 3.11 以上（建議 3.13）。 |
| uvicorn 出現 `address already in use` / `WinError 10048` | 8000 port 已被佔用（可能是另一個還開著的後端）。關掉它，或改用 `--port 8001` 並把 `app/frontend/vite.config.js` 的 proxy 目標一起改成 8001。 |
| Playwright 出現 `Port 5199 is already in use`（或 5198） | 之前的 Vite 還沒關（設定用 `--strictPort`，不會自動換 port）。關掉那個終端機或程序後再跑。 |
| 前端畫面出現「無法連線」或 API 錯誤 | 確認後端正在跑，且第 7 節的 health 檢查有回應。 |
| 後端第一次請求時被系統砍掉、或電腦變很慢 | 記憶體不足。後端實測約佔 4 GB，請確保至少 6 GB 可用 RAM；關掉其他大型程式。 |
| 「AI 解讀」按鈕沒有出現 | 沒填 `ANTHROPIC_API_KEY`，或 `DEMO_OFFLINE=1` 且快取裡沒有這筆。屬於正常的降級行為。 |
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
│   │   ├── services/       # 時間軸、縱向查詢
│   │   ├── engine/         # filtered search 引擎
│   │   ├── data/           # 資料載入（向量、payload、索引）
│   │   ├── openalex/       # OpenAlex 爬蟲與快取
│   │   ├── llm/            # Claude API 與快取
│   │   ├── scripts/        # prepare_data、make_subset
│   │   └── tests/          # pytest
│   ├── frontend/           # Vue 3 + Vite 前端（含 mock 與 Playwright 測試）
│   └── data_cache/         # 衍生資料（自動產生，不進 git）
├── Dataset/                # 資料集（自行放入，不進 git）
├── Term_Project_Part_II_filtered_bench.py   # Part II benchmark harness
├── Term_Project_Part_II_my_method.py        # Part II C 方法
├── partc/                  # C 方法的分析與測試腳本
├── analysis/               # 資料集分析腳本
├── docs/contracts/         # 開發契約（資料格式、介面）
├── wiki/                   # 專案文件
├── requirements.txt
└── .env.example
```
