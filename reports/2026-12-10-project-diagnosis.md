# 專案獨立診斷與分析（Part II A–D）

> 2026-12-10（台北）｜分析：Codex CLI 0.169.0、`gpt-6.2-astra`、reasoning effort `xhigh`、唯讀沙箱｜核對：Claude Code（Opus 5.5）
>
> 這份文件獨立於 `wiki/`，不修改 wiki 內容。範圍與前提由使用者在分析前確認：只看 wiki 描述的 Part II A–D（不含 Part I）；wiki 狀態表為現況（A/B 未跑、C 未實作、OpenAlex 未接、原型未做）。本機沒有 `Dataset/arxiv/`，所以沒有執行 benchmark，結論都來自程式碼、快取檔與官方文件。

## 核對紀錄（Claude Code 對 Codex 報告的抽查）

下列項目由 Claude Code 另外重算或查證，結果與 Codex 報告一致。未列出的項目未經二次核對，以報告內「已驗證／推論」標記為準。

| 項目 | 核對方式 | 結果 |
|---|---|---|
| `update_date_ts` 只有 4,628 個不同值，全部是 UTC 午夜；最大單日 2007-05-23 有 130,288 筆（6.09%） | `np.unique(analysis/update_date_ts.npy)` | 一致 |
| v1 年月範圍 198604–202210，沒有 0 | `analysis/timeline_cache/v1_ym.npy` | 一致 |
| GAN 種子月（2014-06）有 7,832 筆，Attention 種子月（2017-06）有 10,236 筆，舊 seed 快取把整個種子月排除 | `v1_ym.npy` 計數，對照 `timeline_vectors.py` 的 `seed_view()` | 一致 |
| Attention 備案：2017-06 以前 1,269,136 筆，2017-07～12 有 64,282 筆 | `v1_ym.npy` 計數 | 一致 |
| 投稿者每人篇數中位數是 **2**，wiki 01 寫 1 | `arxiv_stats.json` 的 `submitter_count_quantiles` | 一致：wiki 01 需修正 |
| `cs.CL` 2013 有 333 篇，word2vec（row 400371）是語意第 3 名（0.670）；Bengio 2014 第 1 名是 NMT（row 552898） | `views/category_cs.CL.json`、`views/author.json` | 一致 |
| wiki 03 寫「1.1 萬 × 384 維約 0.4 億次運算」，實際是 11,393 × 384 ≈ 437 萬次乘加 | 算術 | 一致：wiki 03 的數字差 10 倍 |
| OpenAlex：可直接用 `/works/arxiv:<id>` 查單篇（含舊式 id）；不帶 key 也能做基本查詢；免費 key 每秒 30 個請求（100 是 2026-06-27 前的舊值）；`per_page` 上限 100（200 已棄用）；`next_cursor` 翻頁要 key | 讀官方文件：[get-single-entities](https://help.openalex.org/api/get-single-entities/)（2026-11-16 更新）、[authentication](https://help.openalex.org/api/authentication/)（2026-11-29）、[paging](https://help.openalex.org/api/paging/)（2026-12-07） | 一致：wiki 05 的「不能直接用 arXiv id 查」「必須帶 key」「每秒 100」「`per_page=200`」都過時了 |
| 本機磁碟只剩約 7–8 GB、沒有 faiss、沒有資料集 | `df`、`import faiss`、`ls` | 一致：正式實驗要另找機器 |

---

## Codex 報告原文

**診斷基準為 2026-12-10，台北時間，repo 版本 `d9efbf9`。** 本次只讀取專案檔案、用 NumPy 與 JSON 重算快取、以小型人工輸入檢查函式邊界，並核對上游文件。未執行 benchmark、未修改檔案，結束時 `git --no-optional-locks status --porcelain=v1 --untracked-files=all` 無輸出。以下「已驗證」表示可由所列檔案、指令或官方文件重查；嚴重度、資源預算、方案與排程均屬「推論」。Part I 僅在總報告頁數限制處提及。

### 1. 總結

**已驗證**：專案已有可展示的研究結果。三個全量 NPY 都有 2,138,591 列，`cs.CL` 有 29 年的語意代表作，2013 年 word2vec 確實排第 3；類別篇數、代表作的 row／年份／標題也能和底層快取對回。證據為 `analysis/timeline_cache/views/category_cs.CL.json:1`、`analysis/timeline_vectors.py:136–150` 及第 4 節的陣列核對。  
**已驗證**：從代表作點入前後兩欄的主流程尚有一段缺口。現有縱向快取只有 GAN 與 Attention，兩者都不在任何已快取的年度代表作清單，且快取採月級時間、前 5 篇與後續逐年 3 篇。證據為 `analysis/timeline_vectors.py:181–204` 與五份 `views/*.json` 的 row 交集。  
**推論**：12/15 最值得保住的是一個研究生能實際操作、能解釋排序依據的案例；12/28 最值得提前排除的是原始資料、payload 索引、HNSW 與 C 插件在同一台機器能否完整跑通。兩條工作可以今天並行。

| 最大風險 | 嚴重度 | 現在最有效的處置（推論） |
|---|---|---|
| **12/15 展示斷在點選種子**。現有 word2vec 代表作沒有對應縱向結果，舊 seed 快取也無法直接提供規格中的兩欄 top-10。已驗證，`wiki/04-application-d.md:114–123`、`analysis/timeline_vectors.py:181–204`。 | P0 | 優先在有原始資料的 VM 匯出 word2vec 一個種子的雙向結果。若 12/12 前拿不到，改用第 6 節可完全離線驗證的 Attention 路徑。 |
| **A/B/C 尚無全量執行證據**。本機缺 `Dataset/` 與 FAISS，磁碟實查約剩 7.3 GB；harness 在 C 載入前就可能遇到 payload 建索引、寫快取或 B 建圖問題。已驗證，`df -B1 .`、`ls Dataset`、`Term_Project_Part_II_filtered_bench.py:184–206,676–710`。 | P0 | 今天確認一台有資料、可寫快取的機器，排入冷啟動、正式 1,000 筆及一次重跑。C 共用 B 的圖。 |
| **把快取數字講成尚未證明的結論**。標題相似、排列比值、名字規則分別被用來說明研究發展、主題轉向、作者身分。已驗證，`wiki/08-findings-limitations.md:11–25`、`analysis/timeline_scan.py:41–44`、`analysis/timeline_shift.py:24–35`。 | P1 | 展示「較早／較晚的標題相似研究」、描述性轉向強度與已知反例。作者歸屬和引用指標有獨立證據後再上畫面。 |

### 2. 專案理解

| 部分 | 目標與設計（已驗證） | 目前缺口或容易混淆之處 |
|---|---|---|
| A | 對 query 先套 filter，再對所有合格論文算相似度取 top-k，建立本機精確答案。`final.pdf` 第 2 頁、`Term_Project_Part_II_filtered_bench.py:323–360,394–401`。 | **已驗證**：harness 分開報對資料集 `closest_ids[:k]` 的 recall 與對本機 Exact 的 recall。兩者若不一致，要先解釋差異。`Term_Project_Part_II_filtered_bench.py:562–563,596–603,646–653`。 |
| B | 全庫 HNSW 先抓候選，再用條件剔除；預設 100 個候選、`k=10`。`Term_Project_Part_II_filtered_bench.py:404–423,661–669`。 | **已驗證**：wiki 的 `100 × selectivity` 明列「相似度與 filter 無關」假設。**推論**：類別與標題很可能相關，這個乘積只能解釋候選短缺機制，不能填入 Recall@10 結果欄。`wiki/02-benchmark-a-b.md:56–66`。 |
| C | 依 filter 種類及符合筆數，在精確掃描、受限 HNSW、自適應後過濾間選路。需在至少 1,000 個 query 和 B 比較。`final.pdf` 第 2–3 頁、`wiki/03-method-c.md:38–69`。 | **已驗證**：repo 有可執行介面的課程範例 `PlannerHNSW`，但團隊的方法仍列未實作。wiki 的「build 不計時」應讀作 build 單獨計時，只有 query latency 排除 build。`wiki/README.md:44–47`、`Term_Project_Part_II_my_method.py:34–67`、`Term_Project_Part_II_filtered_bench.py:23–26`。 |
| D | 讓寫 related work 的研究者先看某類別或作者每年的主題，再用一篇論文作 query，在較早／較晚的時間窗找相似研究。代表作查詢用年度重心，縱向查詢用種子向量。`wiki/04-application-d.md:7–30,47–56`。 | **已驗證**：課程要求同資料集、query、filter、ranked results。秒級排序、OpenAlex、作者消歧、三種範圍及前後各十篇是團隊設計。A–C 使用 metadata 更新日，D 使用 v1 投稿日，兩套 filter 不能互換。`final.pdf` 第 2–3 頁、`wiki/01-dataset.md:37–41`、`wiki/04-application-d.md:34–54`。 |

**已驗證**：資料發布方列明 arXiv 標題使用 `all-MiniLM-L6-v2`、384 維、cosine。harness 在 cosine 模式會重新正規化向量；D 的分析程式則直接使用原向量做內積。本機沒有 `vectors.npy`，無法為 VM 那一份原向量的 norm 或數值排序做獨立背書。`analysis/timeline_vectors.py:81–96`、`Term_Project_Part_II_filtered_bench.py:429–446`。[Qdrant 資料集說明](https://github.com/qdrant/ann-filtering-benchmark-datasets#data)

### 3. 分項診斷

| 部分 | 發現與證據（已驗證） | 嚴重度 | 具體建議（推論） |
|---|---|---|---|
| **A/B** | 本機 18 核、30 GiB RAM；調查時約 22 GiB available，磁碟約剩 7.3 GB。`Dataset/` 不存在，預設 Python 與科學運算 venv 均找不到 FAISS。`--survey` 也會先建／載入完整 payload index，預設只 survey 前 1,000 個 query。證據為 `nproc`、`free -h`、`df -B1 .`、`importlib.util.find_spec('faiss')`、`Term_Project_Part_II_filtered_bench.py:676–690`。 | P0 | 在資料機先跑 survey、`--check-filter 50`、短程 A/B，再同設定正式跑 A/B/C。需要全 10,000 筆形狀統計時明設 `--queries 0 --survey`。保存機器、版本、冷／熱快取與截圖。 |
| **C** | 範本每次建立全長 mask 並求和；小集合呼叫 `ctx.exact_topk(ids,…)` 也會先轉回全長 mask。`--check-filter` 只驗 harness 自己的兩種 filter，不會驗 C 的快速路徑。`Term_Project_Part_II_my_method.py:46–62`、`Term_Project_Part_II_filtered_bench.py:323–332,528–547`。 | P0 | 小集合直接用 posting 算分；另將插件的 eligible rows 與 harness 逐筆比對。先保住可執行、零違規、零錯誤，再調 ANN 參數。 |
| **D** | `cs.CL` 2013 有 333 篇，word2vec `row=400371` 是語意第 3 名，分數 0.670；Bengio 2014 的神經機器翻譯 `row=552898` 是第 1 名。兩個 seed 的縱向結果皆未快取。`analysis/timeline_cache/views/category_cs.CL.json:1`、`views/author.json:1`、`analysis/timeline_vectors.py:17–20`。 | P0 | 只選一條能走到底的主流程。把能點的種子、使用的日期精度、兩欄 filter 和排名資料一起驗收。 |
| **OpenAlex** | repo 沒有 client、SQLite 或覆蓋率結果。wiki 說不能直接查 arXiv ID、統一 100 requests/s、作者查詢用 `per_page=200`。官方文件已支援 `works/arxiv:<id>`，含舊式 ID；免費 key 一般上限為 30 requests/s，正式支援每頁 100，200 為待淘汰相容行為。基本查詢可無 key，cursor 翻過第一頁需要 key。`wiki/05-openalex.md:16–27,39–68`、`git ls-files`。[ID 查詢](https://help.openalex.org/api/get-single-entities/) · [認證與限速](https://help.openalex.org/api/authentication/) · [分頁](https://help.openalex.org/api/paging/) | P1 | 少量 demo 先直接查 arXiv ID，批量另測 DOI；失配才走出版 DOI，再以標題、作者、年份交叉核實。存 `row → work`、匹配方法與抓取日；歧義、確無結果、暫時請求失敗分開。12/15 主流程可完全離線。 |
| **系統架構** | FastAPI、Vue 和 API schema 目前是設計；缺秒級 `v1_ts` 及通用 author rows。wiki 的縱向偽碼 `{"v1_ts":{"lt":t}}` 少一層 `range`，對有此欄位的 payload 呼叫 harness reference 函式會得 `NotImplementedError`。`wiki/04-application-d.md:58–67,84–90`、`wiki/06-system-architecture.md:46–73,87–96`、`Term_Project_Part_II_filtered_bench.py:82–104`。 | P1 | 先固定一個前後端共用回應格式，直接回傳實際送入的 filter、日期精度、符合筆數、排序分數與計時來源。正式版單一常駐搜尋程序載索引；C 單檔不依賴 `app/`。 |
| **評估** | E1–E6 是計畫。`full_pass` 只算全庫相似度；200 個 seed 一次產生的 float32 分數矩陣約 1.59 GiB，尚未套時間、範圍及去重規則。`wiki/07-metrics-evaluation.md:32–43`、`analysis/timeline_vectors.py:91–104`。 | P1 | 批次算 exact，讓 ANN 與 exact 使用相同的秒級條件、同一排除清單與有效 k。分開報 filter 違規、Recall@k、人工相關性、搜尋耗時與整頁耗時。 |
| **交付** | Part II A/B/C 各 6 分、D 20 分、程式評測 10 分；另有簡報 16、報告 10、影片 8。12/15 是 10 分鐘 PDF 簡報；12/28 是總報告 PDF ≤10 頁、C 的 `.py`、10 分鐘 D 影片 `.mp4`。報告要求執行截圖、query time 與 recall。`pdftotext -layout final.pdf -` 第 2–3 頁、`wiki/10-deliverables.md:24–50`。 | P0 | 把 A/B/C 同場輸出、CSV、執行參數及截圖列為實驗產物。預留總報告的 Part I 頁數；簡報與影片另留離線版本和播映檢查時間。 |

### 4. 正確性與一致性

下表的 `views/` 指 `analysis/timeline_cache/views/`。NPY 以 `~/LLM/.venvs/sci/bin/python -B` 搭配 `np.load(..., mmap_mode='r')` 讀取；JSON 以 `json.loads` 核對。**快取彼此一致**與**從原始資料重新算出相同答案**是兩個不同的驗證層級。

| 主題 | 已驗證結果 | 解讀與修正（推論） |
|---|---|---|
| **全量資料與日期** | `v1_ym` 是 int32，`line_offsets`、`update_date_ts` 是 int64，均為 2,138,591 列。offset 從 0 嚴格遞增。v1 為 198604–202210，無 0 或非法月份；由 `np.unique(v1_ym//100, return_counts=True)` 重算的逐年篇數完全等於 `label_year.json["_all"]`。2021 為 181,597 篇，2022 至 10 月為 138,771 篇。更新日年度直方圖亦與 `arxiv_stats.json:228–246` 完全一致。 | 圖上註明 2022 年不完整。offset 單調只驗到排列；VM 應抽查 offset 能讀回正確標題，並對資料版本做指紋。 |
| **類別、投稿者、query** | `label_year.json` 含 176 類，合計 3,580,229 個類別標記，與 `labels_per_paper` 加權總數相同。**wiki 寫投稿者中位數 1 篇，快取顯示 2 篇**。437,776 個 distinct 值包含 `null`，其頻數 15,189；test 的 submitter 條件中位數是 35 筆。range 的 `gt+lt` 有 3,389 個；快取未保存兩種 keyword 的 query 次數，分析程式也只讀 `and[0]`。`wiki/01-dataset.md:20–35`、`analysis/arxiv_stats.json:153–218,247–283`、`analysis/analyze_arxiv.py:32–46,64–86`。 | 分清楚「每個名稱有幾篇」與「測試查到的名稱有幾篇」。wiki 的 labels 3,262、submitter 3,349 及全數恰一條件，保留為 wiki 記錄，回 VM 從 `tests.jsonl` 重數完整形狀。DOI 有值約 61.32% 也只適用前十萬筆。 |
| **arXiv ID 還原** | 按 wiki 函式實際輸入，`704.0001 → 0704.0001`、`704.01 → 0704.0100`、`1501.01 → 1501.01000`，舊式跳脫斜線也能還原。界線 1501 符合 arXiv 規格。但人工輸入 `1399.2` 會產生非法月份，`1501` 會產生非法全零序號。repo 無逐列還原表，現有程式以一般 `json.loads` 讀 payload。`wiki/01-dataset.md:43–67`、`analysis/timeline_scan.py:60–66`、`wiki/09-scripts-and-cache.md:43–47`。[arXiv ID 規格](https://info.arxiv.org/help/arxiv_identifier.html) | 保留 ID 的 JSON 數字原字面值，區分數字／字串，再驗年月、段寬與非零序號。wiki 的 1,720,000 個數字 ID、4 個重複、45,644 個年月差異均未能從本機快取重現；「都因月底公開」也是推論。用 row 當本地鍵，保留碰撞清單，避免 SQLite 以 `arxiv_id` 單一主鍵吞列。 |
| **v1 日期解析** | `v1_ym()` 取 `versions[0]["created"].split()` 固定位置。人工測試中，空列表回 0、v2 排第一會取到 v2 年月、ISO 格式觸發 `IndexError`、缺 `created` 觸發 `KeyError`。現有完整年月快取未見 0。`analysis/timeline_scan.py:28–33,64–70`。 | 正式版按版本標記找 v1、解析含時區的日期成 UTC 秒。無效值保留缺值和計數，排除於前／後比較；在 VM 抽驗同月先後、同秒與亂序版本。這些是程式邊界，沒有證據顯示現有快取大批解析錯誤。 |
| **轉向強度** | `cs.CL` 2015／2019／2020 的快取為 **4.82／4.31／4.72×**；1995–2014 精確範圍是 1.08–1.87×。程式保留兩組原樣本數，做 30 次重分，存 `obs / mean(null)`，無 p 值。它配對的是「達門檻的相鄰年份」；人工輸入只有 2010、2012 時也會輸出 2012 的 drift。`cs.CR` 沒有 shift 欄。`analysis/timeline_shift.py:16–35,50–54`、`analysis/timeline_vectors.py:69–78`、`views/category_cs.CL.json:1`。 | 可標示「超過團隊選定的 4× 描述門檻」。若要主張顯著，增加排列次數，以 `(1＋超過或等於觀測值的次數)/(B＋1)` 算 p，處理跨年多重比較與近零分母。顯示實際比較的兩年；缺年顯示缺口。 |
| **代表作與作者** | `cs.CL` 38,147 列、`cs.CR` 23,947 列、作者 449 列；三份 row 皆唯一，逐列年月與全量 NPY 相符。代表作 row、標題、所屬年及分數降序可核對。類別門檻 20、每年存 5 篇；作者門檻 5、每年存 3 篇。現有結果未做 top-20 或 OpenAlex 重排。449 列來自 448 個完整 Yoshua 名稱加 1 個 `Y.`；1995 的共同作者清單甚至把 `Y. Bengio` 列回本人。`analysis/timeline_vectors.py:81–87,136–150,153–177`、`analysis/timeline_scan.py:41–49`、`surname.json:1`、`views/author.json:1`。 | 統一 wiki 04 的「少於 5」與 wiki 07 的類別 20／作者 5。把現況標為「最接近年度標題重心」。作者頁標明姓名規則與縮寫歧義；沒有 ID 證據前，449 只代表匹配列數。 |
| **科學敘事與縱向結果** | `cs.CL` 同掛 `cs.LG` 由 2008 年 3/70＝4.3%，升至 2019 年 1,871/5,392＝34.7%。GAN 的 `score>0.6` 後續篇數在 2014／2019 是 6／248；先前第 1 名為 2012-12 的 *Layer-wise learning of deep generative models*，0.718。Attention 的 2017 後續第 1 名卻是經濟學論文 *A Random Attention Model*，0.648；GAN 的 2022 清單有相同標題、分數 1.000。`views/category_cs.CL.json:1`、`views/seed_gan.json:1`、`views/seed_attention.json:1`。 | 共標比例能支持類別交集變化。標題近鄰可用於探索，引用、思想傳承和實際影響另需證據。兩個反例值得保留在展示中，說明同類別篩選、去重與人工評估的用途。 |
| **舊快取與正式 D 的距離** | `seed_view()` 用嚴格 `YYYYMM <`／`>`，整個種子月都排除。GAN 同月有 **7,832** 列，Attention 有 **10,236** 列，均含種子自己。輸出為先前 top-5、後續每年 top-3，沒有全時段後續 top-10、去重後排名或搜尋時間。`analysis/timeline_vectors.py:181–204`；核對指令為 `np.count_nonzero(v1_ym == 201406)`、同式查 `201706`。 | 不宜把逐年 top-3 拼成全時段 top-10。同一年的第 4 篇仍可能進全時段前十。正式 D 應採 UTC 秒、排除自身、定義同秒與同標題規則，去重不足時繼續取候選。 |

**已驗證的重現限制**：`VectorFile` 從 NPY header 取列寬，實際用原生 `float32`、逐 row 的連續配置解讀；`top_in_year` 對原始 `V` 直接做內積，寫檔時才將分數四捨五入到三位。**推論**：回 VM 應檢查 dtype、矩陣配置、row norm 分布，並抽幾個年份重算完整精度 top-k。這可以驗證 cosine 排名，也能區別真同分與畫面四捨五入造成的同分。`analysis/timeline_vectors.py:27–45,64–87`。

### 5. C 方法建議

**推論｜首選方案**：小集合用 posting 直接 exact，大集合共用 B 的 `M=32, efConstruction=80` HNSW。以**實際符合筆數**決定搜尋路線。range 可再利用一項本資料集特性：**已驗證**，`np.unique(update_date_ts, return_counts=True)` 只得到 **4,628 個更新日**，全部落在 UTC 整日，最密集的 2007-05-23 單日就有 **130,288 列，約占 6.09%**。harness 已替每個數值建立 posting。將這 4,628 個鍵排序，並為每日 posting 長度做前綴和，兩次二分搜尋即可算出某個區間精確的符合筆數。這也避免用「涵蓋了幾天」來猜候選量。`analysis/update_date_ts.npy`、`Term_Project_Part_II_filtered_bench.py:146–165,169–182`。

#### 每類 query 的成本與路線

以下最小／中位／P90／最大，來自 `analysis/arxiv_stats.json:250–283` 的分位數乘 `N`。成本按每列 `384 × 4 = 1,536 bytes` 計，只含被評分向量的資料量。**已驗證的是筆數與算術，毫秒數、實際記憶體流量及 ANN recall 仍待 VM 實測。**

| Filter | 合格筆數 min／P50／P90／max | 中位數做 exact 的代價 | 建議搜尋方式（推論） |
|---|---:|---:|---|
| `submitter` | 26／35／68／3,400 | 13,440 個乘加項、52.5 KiB；最大也約 4.98 MiB | 直接取得既有 int32 posting，`ctx.scores_rows` 後取前 k。這類全部做 exact；不建立全量 mask。 |
| `labels` | 38／11,393／52,833／167,267 | 4,374,912 個乘加項、16.69 MiB；最大約 245 MiB | 小中型 label 分塊 exact。先比較門檻 20k／50k，再對大 label 比較 exact 和共用圖＋預建 bitmap。只保留在保留集上有收益的分支。 |
| `update_date_ts` | 15,876／575,412／867,508／1,064,071 | 約 2.21 億個乘加項、842.9 MiB；最大約 1.52 GiB | 窄且筆數少時合併對應日期 posting 做 exact。寬區間從 HNSW 取候選，僅對候選查原始日期欄。初始候選數可試 `ceil(3k/s)`，中位 `s≈0.269`、`k=10` 時為 112；再依實測調整 `efSearch`。 |

**已驗證**：wiki 03 將約 1.1 萬筆 × 384 維寫成「0.4 億次、遠小於 1 ms」。實際約 **437 萬個乘加項**，乘和加分開計也只約 875 萬 FLOPs。`ctx.scores_rows` 中的 `X[ids]` 還需要收集離散向量。**推論**：先用 4,096–8,192 列分塊，把單塊向量暫存控制在約 6–12 MiB，合併局部 top-k，以 VM 數據選門檻。`wiki/03-method-c.md:43–51`、`Term_Project_Part_II_filtered_bench.py:310–315`。

**推論｜正確性與排名策略**：

- 只對確認為「單一已知條件」的形狀走快路。`gt` 對下界用 `side="right"`，`lt` 對上界用 `"left"`；`gte/lte` 相應反轉。空集合、未知值、反向區間、`k≤0`、候選少於 k 都要有定義。其他形狀交回 harness 的 mask＋exact。日期大宗集中在單日，端點錯一格就可能多收十幾萬列。
- ANN 回傳後檢查 row 範圍、唯一性及 filter，再依正確 metric 排序。不足 `min(k, eligible)` 時有限次增加候選／`efSearch`，最後回退分塊 exact。**拿滿 k 只證明數量足夠**；要從 exact 對照表判斷是否漏掉高分列。同分可用 row ID 固定顯示順序，另記 top-k 邊界同分對資料集 recall 的影響。
- 先用一段 query 調參，再用不重疊的 `--offset` 區段鎖定參數；正式同場比較至少 1,000 筆。報 overall 與分 filter 的 recall、mean／p95、fallback 比例及零違規。CSV 本身沒有 filter 型別，要按執行 offset 與原 `tests.jsonl` 對齊。TA 選題比例與排名換算公式未公布，不宜用三類等權或單一平均值宣稱一定能拿第幾名。`final.pdf` 第 3 頁、`Term_Project_Part_II_filtered_bench.py:596–610,631–653`。

#### Build、記憶體與 TA 失敗風險

| 項目 | 已驗證的成本來源 | 估算與處置（推論） |
|---|---|---|
| C 額外索引 | 日期數 4,628；posting 已存在。每個全庫 packed bitmap 約 261 KiB。`Term_Project_Part_II_filtered_bench.py:132–137,174–182`、`Term_Project_Part_II_my_method.py:52–59`。 | 日期鍵與前綴和兩個 64-bit 陣列約 **72 KiB**，build 為 `O(4,628 log 4,628)`，可先編列秒級預算。大 label bitmap 按需預建，即使 176 類全建，純 bits 合計約 45 MiB。submitter 只引用既有 posting。 |
| 共用 HNSW | `ctx.X` 約 **3.06 GiB**；`IndexHNSWFlat` 另存向量副本及圖。B 預設先 build，`ctx.get_hnsw(32,80)` 可直接共用同一個物件。`Term_Project_Part_II_filtered_bench.py:366–387,550–560,703–707`。[FAISS 索引空間公式](https://github.com/facebookresearch/faiss/wiki/Faiss-indexes) | 原向量、圖中副本與底層鄰接表合計約 **6.6 GiB 起**，尚有上層圖、payload 與配置尖峰。冷建全圖若每秒加入 200–2,000 列，單圖約 **18 分鐘至 3 小時**；這是條件式排程估算。應用實機加完前幾個 200k 區塊的時間修正。 |
| RAM、磁碟、寫權 | `PayloadIndex.build` 對 title、abstract 等純量也建立字典與大量小陣列；轉存時原列表及新陣列會共存。payload pickle、HNSW 都寫入 dataset 的 `.cache/`。`Term_Project_Part_II_filtered_bench.py:139–205,299–307,366–386`。 | wiki 的 16／24 GB 不是峰值保證。先在資料機量 peak RSS、pickle 大小和快取剩餘空間。C 不另建第二張全庫圖，不依賴本地 `analysis/`、外網或絕對路徑。若 TA 的 dataset 不可寫，預設 harness 本身就可能先失敗，應提前向 TA 確認運行目錄。 |
| 快取正確性 | payload pickle 有來源大小與 mtime 檢查；HNSW 檔名只有 metric、M、efConstruction、N。`Term_Project_Part_II_filtered_bench.py:184–196,366–375`。 | 同 N 但資料內容或列序改變，舊圖可能對錯 row。使用不同資料目錄，記錄資料指紋、列數與維度。交件測一次只有指定 `.py`、沒有團隊快取的乾淨啟動。 |
| 依賴、threads、錯誤可見性 | 範本頂層 import FAISS；`--threads` 設定 FAISS OpenMP。build 例外會中止，warm-up 的 search 例外會被略過，正式查詢才記 errors。`Term_Project_Part_II_my_method.py:30–31`、`Term_Project_Part_II_filtered_bench.py:555–590,692–694`。 | 只交一個有唯一名稱的 `METHODS` 實例，依賴標準庫、NumPy、FAISS。先在目標版檢查 selector 與 `params=`，不支援就走已測過的精確路線；預設 B 仍需要 FAISS。固定並記錄 `--threads` 與 BLAS 執行緒數。以正式 CSV 的 `errors/invalid/violations/incomplete` 驗收。 |

### 6. D 的範圍建議

#### 12/15 前的最小可行 demo

| 優先順序 | 可展示內容 | 驗收方式 |
|---|---|---|
| **首選｜推論** | `cs.CL` 時間軸 → 2013 的 333 篇 → 點語意第 3 名 word2vec → 顯示較早／較晚的相似論文。前半使用既有快取，在 VM **只為 `row=400371`** 匯出秒級前後各 top-10，採全 arXiv 單一範圍。預計算 filtered exact 即可支持這個案例。 | 一份離線資料能重播完整路徑。畫面能回答「查詢向量來自哪篇、哪個時間條件、合格多少篇、為何這篇排前面」。預算結果寫明預計算方法；已有原查詢耗時才顯示該數字。 |
| **VM 來不及時｜已驗證可用資料，組裝方式為推論** | `cs.CL` 2017 → 從當年論文清單選 **Attention**。它確實出現在 `cat_cs.CL.json` 的 201706、`row=858497`。展示「2017-06 以前」top-5，以及「2017-07 至 12」top-3。兩個窗分別有 **1,269,136** 與 **64,282** 個 eligible rows，可直接由 `v1_ym.npy` 重算。`views/seed_attention.json:1`、`analysis/timeline_vectors.py:181–203`。 | 入口標示「當年論文」，兩欄寫出真實月份、k 與快取來源，查詢耗時標「未記錄」。右欄首篇經濟學反例可直接回答「為什麼使用者需要再限同類別」。 |
| **簡報保障｜推論** | 提前錄好上述其中一條真實操作，在 PDF 放關鍵畫面。10 分鐘可分配為使用者與痛點 2 分、操作 4 分、結果與反例 2 分、評估及限制 2 分。 | 關網仍可播完整流程。快取讀取、渲染、原搜尋時間分列。已快取的年份圖只載一次時，不能用「現場做數十次 ANN」解釋畫面速度。 |

**推論｜12/28 完整範圍**：保留 FastAPI＋Vue、類別年度時間軸、可點選的代表作、任選支援種子後真正執行的秒級雙向搜尋、全庫／同類別切換、查詢檢視器與 D 評估。先落實 UTC 邊界、去重、候選不足、2022 不完整標記，再接一位經核實的作者。OpenAlex 若通過匹配抽查，把年度語意 top-20 補齊，再按有值的引用百分位重排顯示 5 篇；若覆蓋不足，保留語意排名，公開缺值比例。引用百分位是同類型、年份、子領域內的指標，應記錄抓取日。`wiki/04-application-d.md:47–56,93–111`、`wiki/07-metrics-evaluation.md:24–41`。[OpenAlex 指標定義](https://help.openalex.org/data/works/attributes/#citation_normalized_percentile)

**推論｜優先延後**：任意作者的全網搜尋與完整消歧、同作者範圍、月／季切換、F9 連續換種子、F10 擴散曲線、完整共作者／同行頁、現場 OpenAlex 查詢。若保留作者頁，清楚顯示「姓名匹配筆數、已對應 work 筆數、最後納入筆數」。這些功能都排在可重現的雙向搜尋之後。

### 7. 時程與關鍵路徑

以下是依四人團隊與兩個期限提出的**推論／排程建議**。D 的簡報素材與 A/B/C 的機器驗證可並行；兩者共用資料版本，不必互等完整系統。

| 日期 | D 與對外交付 | A/B/C 與驗收 |
|---|---|---|
| **12/10–11** | 凍結一條 demo 路徑、時間精度和欄位。從資料機匯出 word2vec 案例，同時整理 repo 可獨立展示的 Attention 備案。 | 確認原始檔、FAISS／NumPy、可寫快取、RAM、磁碟。先量 payload 冷建，再啟動 B 的共享圖；保存各階段紀錄。 |
| **12/12** | **決策點**：word2vec 秒級雙欄與合格數若未齊，切為月級 Attention。完成一個可點擊、可離線的畫面。 | 跑短程 A/B，核對 exact agreement、filter 形狀與記憶體。C 完成 posting exact、日期計數與通用 fallback 的第一版。 |
| **12/13–15** | 12/13 錄真實操作、完成 PDF；12/14 在簡報機斷網彩排兩次；12/15 交付 10 分鐘簡報。 | 背景完成 A/B 首輪及 C 正確性驗證，保存獨立輸出檔名，避免預設 CSV 被覆寫。 |
| **12/16–20** | 秒級 v1、動態縱向查詢、去重及 query inspector 上線；OpenAlex 另做分層抽樣，覆蓋率和人工錯配率分開統計。 | 比較 exact 門檻、range 候選倍率及 `efSearch`。留一個不重疊的 offset 檢查穩定性，選定單一插件。 |
| **12/21–24** | 完成 E1 零違規、E2 分層 seed 的 exact 對照、E3 延遲。E4 依 wiki 方案做 10 seeds × 2 欄 × top-5，由兩人獨立判讀，報 P@5 與一致性。 | 固定機器、版本及 threads，A/B/C 同場跑 ≥1,000 筆。保留 Summary、分桶表、每類 recall/latency、peak RSS、截圖。 |
| **12/25–28** | 12/25–26 合併 ≤10 頁總報告並錄 10 分鐘 mp4；12/27 檢查 PDF 頁數、影片長度與音畫；12/28 交件。 | 12/26 前以乾淨目錄和最終單一 `.py` 完整重跑，12/27 留作修復。以成功退出、零錯誤／違規及可對回報告數字為驗收條件。 |

### 8. 需要團隊決定的問題

| 決策 | 建議選項（推論） | 最晚決定 |
|---|---|---|
| 哪台機器負責全量資料與正式實驗？ | 指定已持有同一版本原始資料、能寫 `.cache/`、能保留長時間程序的一台；確認備援資料路徑與可重跑時段。 | **12/10** |
| 12/15 要示範哪一條真實路徑？ | 優先 word2vec 秒級雙欄。到點缺資料就採 Attention 月級路徑，連投影片上的 filter、k 和標題一起切換。 | **12/12** |
| 畫面上的「前人／後續」與「代表作」分別承諾什麼？ | 前後欄承諾時間合規與標題相似；代表作先承諾接近年度重心。引用百分位有已核實資料後另列。 | **12/12** |
| 作者與 OpenAlex 要做到什麼深度？ | 簡報先採離線類別案例。期末優先做一位經核實作者，按新／舊 ID、年代與有無出版 DOI 抽樣；對命中人工抽查，並公布未匹配比例，再決定是否開放任意作者搜尋。 | **12/18** |
| C 以哪組參數交 TA？ | 須同時滿足單檔乾淨啟動、零違規和零執行錯誤，再從保留集 recall–latency 曲線選擇。若兩方案差異小，選額外 RAM 較少、建置較快的方案。 | **12/22** |
| 何時停止加功能？ | 12/24 凍結功能。最後四天留給正式 1,000 筆證據、乾淨重跑、報告與影片；尚未取得覆蓋率或正確性證據的功能列為限制。 | **12/24** |