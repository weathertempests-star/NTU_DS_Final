# WP-T 轉變詞／時期／兩段比較（契約 C1）：回報

> 2026-12-11｜Build 階段｜擁有檔案：`app/backend/services/terms.py`（新）、`services/timeline.py`、`api/timeline.py`、`tests/test_terms.py`（新）、`tests/test_timeline_api.py`

## 做了什麼

- **`app/backend/services/terms.py`（新）**
  - `title_terms(title)` 處理標題：
    - 去 LaTeX：數學式保留內容，例如 `$k$-means` → `k-means`；`\emph`、`\"a` 這類指令與重音去掉。
    - 轉小寫、去掉所有格。
    - 依標點切成片語。雙字詞只在同一片語內取，所以 `BERT: Pre-training` 不會產生 `bert pre-training`。
    - 單字 = 非停用詞、不含數字、長度 ≥ 3；雙字詞 = 相鄰、兩個都非停用詞、不含數字。
    - 每篇標題同一個詞只算一次。
  - `build_table` 建逐年詞頻表：只保留全部合計 ≥ 8 次的詞，但每年的總詞次仍用全部的詞計算。
  - `z_scores`：log-odds 加 informative Dirichlet prior（Monroe et al., 2008）。prior 是該類別全部標題的詞頻，α₀ = 10；兩邊合計 < 8 次的詞不回傳。
  - `select_terms(z, k, side, counts=None)` 實作規則 (a)–(d)：
    - (a) 與已選詞共用單字的詞跳過，簡單的單複數視為同一個詞（network／networks）。
    - (b) 兩個入選單字合起來是同一邊 z > 0 的雙字詞時，改回傳雙字詞。
    - (c) 同分依字母序。
    - (d) 不回傳含數字的詞。
  - `era_bounds`、`eras`：
    - 候選分界 = major 且非 incomplete 的年份。依 ratio 取前 3，依年份排序後，丟掉會讓任一時期 < 2 年的分界（保留較早的）。
    - `label` = 該時期相對其他年份最突出的 ≤ 2 個詞；`vs_prev` 每邊 ≤ 2 個詞。
  - `timeline_terms` 的快取：
    - 結果寫到 `<cache>/timeline/terms_<type>_<id>_<hash>.json`，每個實體一個檔。
    - 簽章含資料（rows × 年份）、所有參數、停用詞與泛用詞的雜湊、`TERMS_VERSION`、比較的年份對與時期分界。簽章不符就重算並覆寫。
    - 詞頻表另有行程內 LRU（6 個實體），給 `/timeline/compare` 重複使用。
  - `compare`：兩段時間各 ≤ 5 個詞；參數不合法或某段 < 20 篇時丟 `ValueError`。
- **`services/timeline.py`**（排列檢定與 `CACHE_VERSION` 都沒動）
  - 新增 `shift_level()`：major = ratio ≥ 3 且 p ≤ 0.01；moderate = ratio ≥ 1.5 且 p ≤ 0.05；其他為 stable。
  - `timeline()` 先深拷貝，再合併 `shift.level`、`shift.terms` 與 `eras`。
  - 新增 `compare()`，負責驗證參數、取實體與逐年 rows，再交給 terms。
- **`api/timeline.py`**：`GET /api/timeline/compare`。區間不合法或某段 < 20 篇 → 400；未知類別 → 404；未知 entity_type → 400；缺參數 → 422。前端 `api.compare` 的參數名稱（`a_from`／`a_to`／`b_from`／`b_to`）已核對一致。

## 契約以外多出的東西、與契約的差異

1. **泛用詞 `GENERIC_UNIGRAMS`（103 個）**：這些詞不單獨出現，但可以出現在雙字詞裡。
   - 例如 network、model、learning、data、image、time、word、features、fast、joint、diverse、text，以及語言名稱（arabic、polish…）。
   - 原因：放進停用詞會把 `neural networks`、`language models`、`word representations`、`big data` 一起刪掉。
   - 這是依任務「必要時擴充停用詞」做的，作法是另外一份清單，而不是直接加進停用詞。
2. **`X-based` 視為 `X`**：`transformer-based` 與 `transformer` 算同一個詞，不會同時出現。
3. **規則 (b) 多一個條件**：雙字詞的篇數要 ≥ 0.5 ×（兩個單字中較少那個的篇數）才合併，參數是 `MERGE_SHARE`。
   - 原因：只照契約（z > 0）時，全量資料會產生 `adversarial deep`（cs.LG 時期）這種怪詞。
   - `select_terms` 不給 `counts` 時行為與契約完全相同，測試兩種情況都有。
4. **規則 (a) 比契約嚴格**：除了「單字 ⊂ 雙字詞」，兩個雙字詞共用單字也只留一個（language models／language model），依計畫 §2.2-B 第 3 點。
5. **顯著門檻 `Z_MIN = 1.96`**：|z| 未達門檻的詞不選。契約沒有寫門檻。小年份因此常是 0 個詞，例如 cs.CL 1997–2011 大多沒有詞。
6. **`eras[].count`**：每個時期的篇數，多出的欄位。
7. 只有一個時期時 `label = []`，因為沒有「其他年份」可以比。`compare` 在 from > to 時也回 400。

## 測試

pytest 預設的暫存目錄 `C:\Users\user\AppData\Local\Temp\pytest-of-user` 在這個環境無法讀取（`PermissionError`，與程式無關），所以加了 `--basetemp`：

```
python -m pytest app/backend/tests/test_terms.py app/backend/tests/test_timeline.py app/backend/tests/test_timeline_api.py -q -p no:cacheprovider --basetemp=<scratchpad>/pt
41 passed in 8.02s
python -m pytest app/backend/tests -q -p no:cacheprovider --basetemp=<scratchpad>/pt
237 passed, 1 skipped in 44.37s
```

`test_terms.py`（20 個測試）涵蓋：

- **斷詞**：片語邊界、LaTeX 與重音、數字、長度、停用詞與泛用詞、`-based`、每篇只算一次。
- **選詞規則**：(a) 單字與雙字詞、共用單字、單複數；(b) 合併、反向 z 不合併、down 邊、share 條件；(c) 同分與 dict 順序無關；(d) 含數字、門檻、nan。
- **z 分數**：與公式逐項比對；剪詞門檻與兩組合計門檻分開測。
- **level 與時期**：`shift_level` 的邊界值；`era_bounds` 的前 3、相鄰、第一期與最後一期太短、incomplete、p 不夠小、多於 3 個候選；`eras` 涵蓋所有年份並產生 label 與 vs_prev。
- **合併進時間軸**：小型資料 hep-ph 的 level、terms、eras。快取測試包括：讀磁碟時不重建詞頻表、停用詞改變後重算並覆寫同一個檔、快取檔壞掉時重算、回傳深拷貝；另外把門檻調低，讓分界真的切出時期。
- **compare 服務層**：篇數正確，各種錯誤情況。

`test_timeline_api.py` 新增 `/timeline` 的新欄位、`/timeline/compare` 的 200／400／404／422。

## 全量檢查（只有 WP-T 載入全量，看完後已結束程式）

- 第一次跑時載入全量向量（4.1 s），補算 cs.CV、stat.ML 的排列檢定，寫入 `app/data_cache/timeline/category_{cs.CV,stat.ML}_*.json`，n_perm = 1000，其他參數照預設。cs.CL、cs.LG 讀既有快取。之後只用 `load_vectors=False`。
- **詞第一次計算的時間**：cs.LG（120,711 篇）**4.9 s**（目標 30 s），其中讀標題 1.7 s；cs.CV 3.4 s；stat.ML 2.2 s；cs.CL 1.6 s。之後讀快取。
- 4 個類別的 `terms_category_*.json` 已寫入 `app/data_cache/timeline/`，WP-I 和 WP-D 可以直接用。

### 調整前後（第一次只有契約列的停用詞與規則 → 最後版本）

| 位置 | 調整前 | 調整後 |
|---|---|---|
| cs.CL 2016 ↓ | space · embedding · **arabic** | embedding · evolution · comparable |
| cs.CL 2018 ↑ | **scalable · prediction · diverse** | commonsense · textual · clinical |
| cs.CL 2020 ↑ | transformers · self-supervised · **transformer-based** | transformers · self-supervised · multilingual |
| cs.CV 2017 ↑ | generative adversarial · **network · learning** | generative adversarial · skin lesion · self-supervised |
| cs.LG 2017–2019 時期 vs_prev ↑ | **adversarial deep** · neural | deep · adversarial |
| stat.ML 2018 ↓ | tensor · **big** · sparse | tensor · big data · sparse |

計畫 §1 發現 5 提到的雜訊詞：
- `semeval-2019` 被數字規則濾掉。
- `arabic`、`polish` 等語言名稱只在雙字詞裡出現。
- `neural` 與 `networks` 不會再被當成兩個詞選出：networks 是泛用詞，雙字詞 `neural networks` 會直接入選。

### 結果表（最後版本；逐年表只列篇數 ≥ 300 或程度不是「平穩」的年份）

#### cs.CL（38,147 篇）

| 時期 | 篇數 | label | 相對前一時期 |
|---|---|---|---|
| 1994–2014 | 2,991 | grammars · statistical | — |
| 2015–2018 | 8,651 | recurrent neural · deep | ↓ grammars · lexical → ↑ neural · deep |
| 2019–2022 | 26,505 | language models · transformer | ↓ recurrent neural · convolutional → ↑ language models · transformer |

| 年 | 篇數 | ratio | 程度 | ↓ | ↑ |
|---|---|---|---|---|---|
| 1996 | 202 | 1.53 | 有變化 | — | speech · rules |
| 1997 | 164 | 1.82 | 有變化 | — | — |
| 2006 | 52 | 1.81 | 有變化 | — | — |
| 2007 | 66 | 1.61 | 有變化 | — | — |
| 2012 | 225 | 1.70 | 有變化 | semantics | — |
| 2013 | 333 | 1.59 | 有變化 | — | speech recognition · neural |
| 2014 | 557 | 1.47 | 平穩 | speech | — |
| 2015 | 832 | 4.83 | 明顯 | word representations · grammar · logic | neural · deep · embedding |
| 2016 | 1,691 | 2.59 | 有變化 | embedding · evolution · comparable | neural machine · attention · comprehension |
| 2017 | 2,399 | 1.91 | 有變化 | recurrent · neural networks · distributional | adversarial · transfer · news |
| 2018 | 3,729 | 1.82 | 有變化 | grounded · word embeddings · topic | commonsense · textual · clinical |
| 2019 | 5,392 | 4.42 | 明顯 | recurrent neural · code-mixed · rnns | transformer · bert · pre-trained |
| 2020 | 7,123 | 4.70 | 明顯 | neural · embeddings · question | transformers · self-supervised · multilingual |
| 2021 | 8,080 | 3.06 | 明顯 | neural · embeddings · deep | language models · contrastive · few-shot |
| 2022（不完整） | 5,910 | 2.90 | 有變化 | bert · attention · neural | prompt · large language · prompting |

#### cs.CV（82,771 篇）

| 時期 | 篇數 | label | 相對前一時期 |
|---|---|---|---|
| 1998–2014 | 3,921 | wavelet · sparse | — |
| 2015–2016 | 5,895 | convolutional · dictionary | ↓ wavelet · face recognition → ↑ deep · convolutional |
| 2017–2020 | 41,251 | deep · convolutional | ↓ recognition · dictionary → ↑ generative adversarial · attention |
| 2021–2022 | 31,704 | transformer · contrastive | ↓ convolutional · deep → ↑ transformer · contrastive |

| 年 | 篇數 | ratio | 程度 | ↓ | ↑ |
|---|---|---|---|---|---|
| 2004 | 35 | 2.13 | 有變化 | — | — |
| 2011 | 380 | 1.53 | 有變化 | handwritten · image segmentation · human face | filtering |
| 2012 | 579 | 1.13 | 平穩 | — | color |
| 2013 | 862 | 1.63 | 有變化 | super-resolution · tracking · fractal | deep · convolutional · registration |
| 2014 | 1,342 | 3.73 | 明顯 | transform · wavelet · stochastic | convolutional · deep · object |
| 2015 | 2,264 | 8.27 | 明顯 | sparse · sparsity · sensing | deep · semantic · cnn |
| 2016 | 3,631 | 3.56 | 明顯 | dictionary · fields · clustering | fully convolutional · residual · adversarial |
| 2017 | 5,723 | 6.64 | 明顯 | attributes · manifolds · binary | generative adversarial · skin lesion · self-supervised |
| 2018 | 8,591 | 4.58 | 明顯 | neural networks · action · convolutional | attention · unsupervised · adversarial |
| 2019 | 11,598 | 4.19 | 明顯 | convolutional · deep · optical flow | few-shot · architecture search · self-supervised |
| 2020 | 15,339 | 4.36 | 明顯 | adversarial networks · convolutional · generative | chest · contrastive · self-supervised |
| 2021 | 17,196 | 6.80 | 明顯 | deep · neural networks · convolutional | transformer · contrastive · vision |
| 2022（不完整） | 14,508 | 5.02 | 明顯 | deep · convolutional · generative adversarial | transformer · masked · diffusion |

#### cs.LG（120,711 篇）

| 時期 | 篇數 | label | 相對前一時期 |
|---|---|---|---|
| 1997–2016 | 12,141 | clustering · matrix | — |
| 2017–2019 | 35,013 | deep · adversarial | ↓ clustering · sparse → ↑ deep · adversarial |
| 2020–2022 | 73,557 | federated · graph neural | ↓ deep · recurrent → ↑ federated · graph neural |

| 年 | 篇數 | ratio | 程度 | ↓ | ↑ |
|---|---|---|---|---|---|
| 2000 | 36 | 1.88 | 有變化 | — | — |
| 2001 | 23 | 1.55 | 有變化 | — | — |
| 2007 | 84 | 1.67 | 有變化 | — | — |
| 2010 | 334 | 1.11 | 平穩 | detection · propagation | clustering |
| 2011 | 469 | 1.10 | 平穩 | inference | convex |
| 2012 | 1,338 | 3.27 | 明顯 | online learning · recognition · games | bayesian · inference |
| 2013 | 1,407 | 2.41 | 有變化 | latent · causal · graphs | deep · neural · clustering |
| 2014 | 1,739 | 2.41 | 有變化 | bayesian · hidden · mixtures | convolutional · neural network · deep |
| 2015 | 2,484 | 5.19 | 明顯 | ensemble · vector · protein | deep · recurrent neural · convolutional |
| 2016 | 3,576 | 3.25 | 明顯 | pca · multi-armed · subspace | adversarial · bayesian optimization · interactive |
| 2017 | 5,250 | 7.94 | 明顯 | asynchronous · unsupervised learning · distributed | generative adversarial · deep · neural network |
| 2018 | 10,492 | 2.62 | 有變化 | recurrent · deep convolutional · online learning | graph · segmentation · brain |
| 2019 | 19,271 | 4.16 | 明顯 | deep · stochastic · convolutional neural | transformer · federated · graph neural |
| 2020 | 25,875 | 5.61 | 明顯 | deep · recurrent neural · convolutional networks | federated · chest · contrastive |
| 2021 | 26,494 | 6.14 | 明顯 | deep · chest · captioning | federated · transformers · contrastive |
| 2022（不完整） | 21,188 | 3.23 | 明顯 | deep · convolutional · adversarial | diffusion · transformer · masked |

#### stat.ML（56,138 篇）

| 時期 | 篇數 | label | 相對前一時期 |
|---|---|---|---|
| 2002–2016 | 9,156 | sparse · matrix | — |
| 2017–2020 | 37,963 | deep · neural | ↓ sparse · matrix → ↑ neural · deep |
| 2021–2022 | 9,019 | causal · offline | ↓ deep · adversarial → ↑ causal · linear |

| 年 | 篇數 | ratio | 程度 | ↓ | ↑ |
|---|---|---|---|---|---|
| 2011 | 432 | 1.51 | 有變化 | — | — |
| 2012 | 1,151 | 2.56 | 有變化 | regression · sparsity · pursuit | latent |
| 2013 | 1,187 | 2.06 | 有變化 | latent · hierarchical · nonparametric | neural · regression · clustering |
| 2014 | 1,359 | 1.46 | 平穩 | clustering · mixtures · bayesian networks | variational inference · aggregation · principal |
| 2015 | 1,823 | 1.96 | 有變化 | ensemble · recognition · logistic regression | deep · neural networks · stochastic |
| 2016 | 2,643 | 3.28 | 明顯 | bayesian · pca · multi-armed | neural networks · adversarial · semi-supervised |
| 2017 | 4,052 | 9.00 | 明顯 | generalized · bounds · sparse | deep · neural · adversarial |
| 2018 | 8,395 | 10.74 | 明顯 | tensor · big data · sparse | reinforcement · deep · adversarial |
| 2019 | 12,751 | 2.69 | 有變化 | deep · generative adversarial · stochastic | graph neural · federated · transformer |
| 2020 | 12,765 | 7.15 | 明顯 | deep · convolutional · driving | federated · contrastive · graph neural |
| 2021 | 5,220 | 23.98 | 明顯 | deep · adversarial · graph | bayesian · causal · gaussian |
| 2022（不完整） | 3,799 | 1.41 | 平穩 | classification · learning models · alignment | metric · linear bandits · physics-informed |

`/timeline/compare` 抽查（最後版本）：

| 類別 | a | b | ↓ | ↑ |
|---|---|---|---|---|
| cs.CL | 2013–16（3,413） | 2017–18（6,128） | statistical · distributional semantics · recurrent neural · compositional · topic | adversarial · transfer · end-to-end · neural machine · generation |
| cs.CL | 1994–2014（2,991） | 2015–18（8,651） | grammars · lexical · statistical · semantics · probabilistic | recurrent neural · deep · embeddings · machine translation · question |
| cs.CV | 2015–18（20,209） | 2019–22（58,641） | fully convolutional · deep · neural networks · recurrent · recognition | self-supervised · transformer · few-shot · domain · point cloud |
| cs.LG | 2017–19（35,013） | 2020–22（73,557） | deep · recurrent · convolutional · adversarial · generative | federated · graph neural · contrastive · transformer · self-supervised |
| stat.ML | 2012–16（8,163） | 2017–20（37,963） | sparse · matrix · bayesian · graphical · clustering | neural · deep · adversarial · reinforcement learning · graph |

## 已知問題

- **截斷的三字詞**：只取到雙字詞，所以會看到 `recurrent neural`、`neural machine`、`large language`、`deep convolutional`。意思看得懂，但不是完整術語。需要的話前端可以顯示成 `recurrent neural …`，或之後加三字詞。
- **`deep` 常出現在 2019–2022 的 ↓**：這是真的訊號（標題不再特別寫 deep），不是雜訊，但重複出現。
- **規則 (d) 會濾掉 `covid-19`、`word2vec`、`gpt-3`、`t5`**：COVID 年只看得到 `chest`（胸部 X 光）。這是契約規定的取捨。
- **零星的弱詞**：`rnns`、`question`（來自 question answering）、`learning models`（stat.ML 2022）、`interactive`。目前不再擴充泛用詞，以免刪掉真訊號。
- **stat.ML 2021 的 ratio 是 23.98（全表最大），不是研究主題的轉向**：
  - 2018–2020 年 89–95% 的 stat.ML 論文同時掛 cs.LG，而且 stat.ML 是第一個類別的只有 13–23%；2021 年篇數從 12,765 降到 5,220（−59%），第一個類別是 stat.ML 的比例回到 29%。
  - 所以 2021 主要是 arXiv 交叉列表的組成改變。它成了 stat.ML 的分界（2021–2022 時期：causal · offline）。
  - 建議 WP-D 寫進報告的限制，並在 D1 評估時特別標註。
- **時期分界依 ratio 取前 3，會偏向論文多的近年**：cs.LG 2012（3.27，明顯）沒被選為分界，因為 2017、2020、2021 的 ratio 都更大。這和「倍數隨篇數變大」是同一個問題（D1），改指標時分界會跟著變。

## 需要主 agent 處理的事

- **port 8000 上有一個不是我啟動的 uvicorn（PID 26936）**，跑的是舊程式。WP-I 啟動真實後端前要先處理它，否則新欄位與 `/timeline/compare` 不會生效。我沒有動它。
- **pytest 要加 `--basetemp`**：其他 agent 或 WP-I 跑 pytest 時如果遇到 `pytest-of-user` 的 `PermissionError`，加 `--basetemp=<可寫目錄>` 就好。
- 如果之後要再調停用詞或泛用詞：清單在 `terms.py` 開頭。改了以後詞的快取會自動失效，排列檢定的快取不受影響。
- WP-FT 的 mock 可以直接照上面 cs.CL 的時期表與 2019 年的 terms 寫。
