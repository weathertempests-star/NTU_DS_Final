# 轉向指標評估（D1）：倍數 A 與扣雜訊差距 B

> 2026-12-11（台北）｜WP-D｜依據：`app/data_cache/timeline/` 的排列檢定快取（n_perm = 1,000）與轉變詞快取（`terms_category_*.json`）｜沒有改程式，也沒有載入全量資料
>
> 範圍：計畫 [2026-12-11-part-d-ux-iteration-plan.md](2026-12-11-part-d-ux-iteration-plan.md) 的待決事項 D1。12/15 已決定用 A。本文件回答 12/28 報告要不要改用 B。

## 0. 結論

**建議 12/28 報告不改用 B。** 維持 A（倍數加三級用詞），B 當補充的效果量放進報告表格，並寫進限制。

1. **照 D1 的定義（只要求 p ≤ 0.01），B 的前 3 名大多是篇數很少的早年。**
   - cs.CL 是 2006／2007／2003（52–66 篇），cs.LG 是 2000／2001／2007（23–84 篇）。這些年份都沒有轉變詞。雜訊範圍有 ±0.015–0.039，和差距本身（0.023–0.102）同一個量級。
   - 4 個類別共 12 個名次中，轉變詞說得出方法轉變的：A 有 11 個，B 只有 3 個。
2. **加上「當年 ≥ 200 篇」後，B 的結果比較合理，但只抓到深度學習那一波。**
   - 計畫寫的 cs.CL「2015／2012／2013」其實隱含這個門檻；只看 p 時並不是這個結果。
   - 加門檻後 12 個名次中有 8 個對得上轉變詞。但 cs.CL 2019–20、cs.CV 2021、cs.LG 2020–21 的 transformer／自監督轉向都不在前 3 名。
   - 如果用 B 來切時期，cs.CL 會變成 ≤2011｜2012–14｜2015–22，時期條上就不再有 transformer。
3. **倍數會受篇數影響，這點已經確定，但用說明卡與報告的限制處理就夠了。**
   - 雜訊基準 null 約與篇數成反比，log–log 斜率為 −0.93 到 −1.00。
   - 因為 B = (ratio − 1) × null，同樣大小的 B，篇數多 10 倍時，倍數超過 1 的部分也大約多 10 倍。
   - 例子：cs.LG 2021 的倍數是 6.14×，但 B 只有 2012（3.27×）的 1/11。
4. **p 值和 z 分數都不能取代 A 或 B。**
   - p 在每個類別都有 9–13 個年份停在下限 0.001，所以只能當門檻，不能用來排序。
   - z = B ÷ null_sd 的前 3 名年份和 A 相同，與篇數的相關也和 A 一樣。
5. **如果之後要根本解決篇數的影響，可以改用等量抽樣：** 每年抽同樣篇數（例如 200 篇）再算倍數。這要重跑排列檢定，排在 12/28 之後。

## 1. 兩種指標

| | A：倍數（目前使用） | B：扣雜訊差距 |
|---|---|---|
| 定義 | ratio = obs ÷ null | obs − null |
| 意義 | 實際差距是巧合差距的幾倍，比較接近「有多確定不是巧合」 | 扣掉抽樣雜訊後，平均標題實際移動了多少，比較接近「變了多少」 |
| 篇數多的年份 | 容易被高估：null 變小，ratio 變大 | 期望值不受篇數影響，但篇數少時雜訊大（約 ±1.96 × null_sd） |
| 快取裡有沒有 | 有 | 有（obs、null 都在），不用重算 |

符號說明：
- obs = 1 − cos(前一年重心, 當年重心)。
- null = 把兩年的論文混在一起、隨機分成兩組，重複 1,000 次所得差距的平均；null_sd 是這 1,000 次的標準差。
- p = (1 + 隨機差距 ≥ obs 的次數) ÷ 1,001，最小是 0.001。
- n_h 是兩年篇數的調和平均。

兩者的關係是 **B = (ratio − 1) × null**，而 null 約與 n_h 成反比：

| 類別 | log(null) 對 log(n_h) 的斜率 | Spearman(null, n_h) | Spearman(A, n_h) | Spearman(B, n_h) |
|---|---|---|---|---|
| cs.CL | −0.97 | −0.98 | +0.68 | −0.73 |
| cs.CV | −1.00 | −1.00 | +0.82 | −0.53 |
| cs.LG | −0.96 | −1.00 | +0.74 | −0.36 |
| stat.ML | −0.93 | −1.00 | +0.77 | +0.19 |

- **A 偏向篇數多的年份，B 偏向篇數少的年份**（4 個類別中有 3 個如此）。B 偏向小年份有兩個原因：一是早期類別小，組成本來就變動大；二是小年份的雜訊大，扣掉平均雜訊後仍可能留下很大的正值。
- 補充：另外兩個有快取的類別中，cs.CR 的 Spearman(A, n_h) = +0.70；astro-ph（1992–2008）是 −0.30。「倍數隨篇數變大」的意思是**同樣大小的變化**，篇數越多倍數越大，不代表每個類別的倍數都和篇數正相關。null ∝ 1/n 在 6 個類別都成立，斜率為 −0.89 到 −1.00。

## 2. 前 3 名

規則：只看 p ≤ 0.01 的年份，排除不完整的 2022，與時期分界的候選規則相同。B′ 是另外加上「當年 ≥ 200 篇」的 B。

### 2.1 cs.CL

| 名次 | A | B | B′（當年 ≥ 200 篇） |
|---|---|---|---|
| 1 | **2015** 4.83×：↓ word representations · grammar · logic ↑ neural · deep · embedding | **2006**（52 篇）82.1 ± 29.4：沒有詞 | **2015** 20.3 ± 1.6：同 A |
| 2 | **2020** 4.70×：↓ neural · embeddings · question ↑ transformers · self-supervised · multilingual | **2007**（66 篇）35.6 ± 17.5：沒有詞 | **2012**（225 篇）16.4 ± 6.9：↓ semantics |
| 3 | **2019** 4.42×：↓ recurrent neural · code-mixed · rnns ↑ transformer · bert · pre-trained | **2003**（55 篇）23.3 ± 15.1：沒有詞 | **2013**（333 篇）8.5 ± 4.2：↑ speech recognition · neural |

B 的單位是 10⁻³，± 為 1.96 × null_sd。

### 2.2 cs.CV

| 名次 | A | B | B′ |
|---|---|---|---|
| 1 | **2015** 8.27×：↓ sparse · sparsity · sensing ↑ deep · semantic · cnn | **2004**（35 篇）173.9 ± 46.8：沒有詞 | **2015** 17.5 ± 0.7 |
| 2 | **2021** 6.80×：↓ deep · neural networks · convolutional ↑ transformer · contrastive · vision | **2015** 17.5 ± 0.7 | **2014** 10.9 ± 1.2：↓ transform · wavelet · stochastic ↑ convolutional · deep · object |
| 3 | **2017** 6.64×：↓ attributes · manifolds · binary ↑ generative adversarial · skin lesion · self-supervised | **2014** 10.9 ± 1.2 | **2010**（293 篇）9.9 ± 5.9：↑ face |

### 2.3 cs.LG

| 名次 | A | B | B′ |
|---|---|---|---|
| 1 | **2017** 7.94×：↓ asynchronous · unsupervised learning · distributed ↑ generative adversarial · deep · neural network | **2000**（36 篇）101.6 ± 38.1：沒有詞 | **2012** 11.7 ± 1.5：↓ online learning · recognition · games ↑ bayesian · inference |
| 2 | **2021** 6.14×：↓ deep · chest · captioning ↑ federated · transformers · contrastive | **2001**（23 篇）66.4 ± 39.2：沒有詞 | **2015** 8.2 ± 0.6：↓ ensemble · vector · protein ↑ deep · recurrent neural · convolutional |
| 3 | **2020** 5.61×：↓ deep · recurrent neural · convolutional networks ↑ federated · chest · contrastive | **2007**（84 篇）33.2 ± 14.6：沒有詞 | **2017** 7.0 ± 0.3：同 A 第 1 名 |

### 2.4 stat.ML

| 名次 | A | B（= B′） |
|---|---|---|
| 1 | **2021** 23.98×：↓ deep · adversarial · graph ↑ bayesian · causal · gaussian | **2021** 13.2 ± 0.2 |
| 2 | **2018** 10.74×：↓ tensor · big data · sparse ↑ reinforcement · deep · adversarial | **2017** 10.4 ± 0.4：↓ generalized · bounds · sparse ↑ deep · neural · adversarial |
| 3 | **2017** 9.00×：同 B 第 2 名 | **2012** 8.1 ± 1.6：↓ regression · sparsity · pursuit ↑ latent |

**stat.ML 2021 兩種指標都排第 1，但它不是研究主題的轉向。** 2018–2020 年 89–95% 的 stat.ML 論文同時掛 cs.LG；2021 年篇數從 12,765 降到 5,220（−59%），這是 arXiv 交叉列出的組成改變（WP-T 回報）。這個問題兩種指標都有，換指標解決不了。

### 2.5 改用 B′ 切時期的結果

| 類別 | 現在（A） | 改用 B′ 切時期（取前 3，每期至少 2 年） |
|---|---|---|
| cs.CL | ≤2014｜2015–18｜2019–22 | ≤2011｜2012–14｜2015–22 |
| cs.CV | ≤2014｜2015–16｜2017–20｜2021–22 | ≤2009｜2010–13｜2014–22 |
| cs.LG | ≤2016｜2017–19｜2020–22 | ≤2011｜2012–14｜2015–16｜2017–22 |
| stat.ML | ≤2016｜2017–20｜2021–22 | ≤2011｜2012–16｜2017–20｜2021–22 |

改用 B′ 後，cs.CL、cs.CV、cs.LG 的最後一個時期都會把 RNN／CNN 年代和 transformer 年代併在一起。12/15 簡報的敘事（cs.CL 2019–22 = language models · transformer）會跟著消失。

## 3. 和轉變詞對照

判定方式（每個名次一個判定，判定只看詞）：

- ✓：↑ 的詞裡至少有一個方法或模型家族，例如 neural、deep、convolutional、transformer、bert、adversarial、federated、contrastive、self-supervised、reinforcement、bayesian。
- △：有詞，但 ↑ 沒有方法或模型家族的詞。
- ✗：沒有任何詞，或是已知的類別組成改變（stat.ML 2021）。

| 類別 | A | B（D1 原定義） | B′（當年 ≥ 200 篇） |
|---|---|---|---|
| cs.CL | ✓ ✓ ✓ | ✗ ✗ ✗ | ✓ △ ✓ |
| cs.CV | ✓ ✓ ✓ | ✗ ✓ ✓ | ✓ ✓ △ |
| cs.LG | ✓ ✓ ✓ | ✗ ✗ ✗ | ✓ ✓ ✓ |
| stat.ML | ✗ ✓ ✓ | ✗ ✓ △ | ✗ ✓ △ |
| **合計（✓／△／✗）** | **11／0／1** | **3／1／8** | **8／3／1** |

**這個對照偏向 A，結果要打折看。**
- 轉變詞要 |z| ≥ 1.96 才入選，而 z 和倍數一樣會隨篇數變大。所以小年份本來就很難有詞。
- 依篇數分組的平均詞數（每年 ↓、↑ 合計最多 6 個）：

| 類別 | 當年 < 200 篇 | 200–999 篇 | ≥ 1,000 篇 |
|---|---|---|---|
| cs.CL | 0.1 個（15 年中 14 年沒有詞） | 2.3 個（6 年） | 6.0 個（6 年） |
| cs.CV | 0.7 個（6 年中 4 年沒有詞） | 3.0 個（4 年） | 6.0 個（8 年） |
| cs.LG | 0.0 個（9 年都沒有詞） | 1.7 個（3 年） | 5.9 個（10 年） |
| stat.ML | 2.0 個（2 年） | 0.0 個（2 年） | 5.8 個（10 年） |

**撇開這個偏差，仍有兩點支持 A。**
1. **轉變詞是畫面上用來解釋轉向的唯一依據。** B 選出的小年份沒有詞，使用者在 tooltip 和代表論文標題列只會看到「明顯轉向」卻看不到轉了什麼。即使 B 抓到的是真的變化，畫面上也說明不了。
2. **和一般認知的轉折比較，A 涵蓋兩波，B′ 只涵蓋前一波。** 一般認知的轉折是：神經網路／詞向量 2013–15、CNN 2014–15、GAN 2016–17、BERT／transformer 2018–20、ViT／自監督 2020–21。
   - A 的 12 個名次中，除了 stat.ML 2021，都對得上這些轉折。stat.ML 2018（↑ reinforcement · deep · adversarial）比其他類別晚一年，是深度學習與 GAN 進入 stat.ML 的時間。
   - B′ 落在 2012–2017 那一波（cs.CL 2013、2015；cs.CV 2014、2015；cs.LG 2015、2017），但沒有選到 2019 年以後的任何年份。原因是大類別主題多，某個子領域崛起時，平均重心只會移動一點點。例如 cs.CL 2019 的 B 是 2.69 × 10⁻³，只有 2013 年的 1/3。

**B 在篇數相近的年份之間是有用的。** 只看兩年都 ≥ 1,000 篇的年份時，B 的前 3 名是：cs.CL 2019／2020／2017、cs.CV 2015／2017／2016、cs.LG 2015／2017／2013、stat.ML 2021／2017／2018。這些都對得上轉變詞，適合放在報告裡當「變了多少」的補充欄。

## 4. 其他觀察

| # | 觀察 | 數據 | 影響 |
|---|---|---|---|
| 1 | p 值在下限 | 停在 0.001 的年份：cs.CL 10／28、cs.CV 10／19、cs.LG 13／23、stat.ML 9／15 | p 只能當「是否顯著」的門檻，不能排序 |
| 2 | z = B ÷ null_sd 和 A 等價 | 4 個類別 z 的前 3 名都和 A 相同（順序可能不同）；Spearman(z, n_h) 為 0.68–0.82，和 A 一樣 | z 不是解法 |
| 3 | B 的雜訊範圍 | cs.CL 2006：82.1 ± 29.4（52 篇）；2015：20.3 ± 1.6（832 篇）；2019：2.69 ± 0.22（5,392 篇） | 用 B 時一定要有篇數門檻，或顯示區間 |
| 3b | 改用 B 的下界（B − 1.96 × null_sd）排序也不夠 | 前 3 名：cs.CL 2006／2015／2007、cs.CV 2004／2015／2014、cs.LG 2000／2001／2007、stat.ML 2021／2017／2018 | 保守排序仍偏向小年份，所以篇數門檻是必要的 |
| 4 | 計畫 D1 的數字要更正 | 計畫寫「改用 B 時 cs.CL 前三名 2015／2012／2013（只算 p ≤ 0.01）」 | 只算 p ≤ 0.01 時是 2006／2007／2003；要再加「當年 ≥ 200 篇」才是 2015／2012／2013 |
| 5 | cs.LG 的例子 | 2012：1,338 篇、3.27×、B = 11.7 × 10⁻³；2021：26,494 篇、6.14×、B = 1.04 × 10⁻³ | B 相差 11 倍，n_h 相差 38 倍，所以倍數反而較大。可直接用在報告的限制 |

## 5. 12/28 報告怎麼寫

1. **主要指標維持 A。** 介面已經只顯示三級用詞（明顯轉向／有變化／平穩），倍數只放在 tooltip 與表格。說明卡第 4 點已寫明「論文越多的年份，越容易得到大倍數」。
2. **報告加一張對照表：** 每個類別列 A 與 B′ 的前 3 名（本文件 §2），以及 null 與篇數的 log–log 斜率（§1）。圖可以用 x = n_h（對數）、y = null（對數），4 個類別各一條線。
3. **限制段落（可直接用）：**
   > 轉向程度以排列檢定的倍數（實際重心距離 ÷ 隨機分組的平均距離）表示。隨機分組的距離約與篇數成反比（4 個類別的 log–log 斜率為 −0.93 至 −1.00），所以同樣大小的主題移動，在論文多的年份會得到較大的倍數。例如 cs.LG 2021 年（26,494 篇）的倍數是 6.14×，2012 年（1,338 篇）是 3.27×，但扣掉雜訊後的實際距離 2012 年是 2021 年的 11 倍。因此倍數適合判斷「這一年的變化是否超過巧合」，不適合比較不同年份「變了多少」。我們也評估過扣雜訊後的距離（obs − null），但它在篇數少的早年雜訊很大，而且會漏掉大類別裡子領域的崛起（例如 cs.CL 2019 年的 transformer），所以只作為補充。另外，stat.ML 2021 年的高倍數主要來自 arXiv 交叉列出的組成改變，不是研究主題的轉向。
4. **介面（選做，P1）：** 在「以表格檢視」加一欄「實際差距（扣雜訊）」，只顯示兩年都 ≥ 200 篇的年份。只改前端（`Timeline.vue`），不影響時期與快取。
5. **等量抽樣（12/28 之後）：** 每年隨機抽同樣篇數再做排列檢定，倍數就可以跨年比較。需要改 `services/timeline.py`、提高 `CACHE_VERSION`，並載入全量向量重算 4 個類別（耗時未實測）。抽樣後每年的雜訊基準相同，倍數就只反映變化大小；代價是大年份的估計變得較不精確，篇數少於抽樣數的年份也要另外處理。

## 附錄 A：逐年數據

- 「篇數（前一年）」是當年新發表的篇數，括號內是比較對象 `prev_year` 的篇數。
- B 的單位是 10⁻³，括號內為 ±1.96 × null_sd。
- p 顯示到小數第 3 位，0.001 就是下限（1／1,001）。
- 程度依契約 C1：明顯 = ratio ≥ 3 且 p ≤ 0.01；有變化 = ratio ≥ 1.5 且 p ≤ 0.05；其他為平穩。
- ↓／↑ 取自 `terms_category_*.json`。
- ＊ 表示資料不完整（2022 年只到 10 月）。

#### cs.CL（38,147 篇；有轉向值的年份 28 個）

| 年 | 篇數（前一年） | A 倍數 | B ×10⁻³（±1.96 sd） | p | 程度 | ↓ | ↑ |
|---|---|---|---|---|---|---|---|
| 1995 | 225（223） | 1.19 | 2.13（±3.39） | 0.112 | 平穩 | speech | categorial |
| 1996 | 202（225） | 1.53 | 6.57（±3.83） | 0.002 | 有變化 | — | speech · rules |
| 1997 | 164（202） | 1.82 | 12.49（±4.73） | 0.001 | 有變化 | — | — |
| 1998 | 113（164） | 1.21 | 4.28（±6.37） | 0.109 | 平穩 | — | tree |
| 1999 | 58（113） | 1.19 | 6.36（±10.16） | 0.107 | 平穩 | — | — |
| 2000 | 122（58） | 1.03 | 1.07（±10.58） | 0.374 | 平穩 | — | — |
| 2001 | 79（122） | 1.32 | 9.21（±8.98） | 0.039 | 平穩 | — | — |
| 2002 | 66（79） | 1.41 | 16.22（±11.99） | 0.010 | 平穩 | — | — |
| 2003 | 55（66） | 1.48 | 23.26（±15.08） | 0.008 | 平穩 | — | — |
| 2004 | 54（55） | 1.25 | 15.02（±17.18） | 0.060 | 平穩 | — | — |
| 2005 | 25（54） | 1.18 | 18.74（±32.28） | 0.129 | 平穩 | — | — |
| 2006 | 52（25） | 1.81 | 82.12（±29.39） | 0.002 | 有變化 | — | — |
| 2007 | 66（52） | 1.61 | 35.64（±17.45） | 0.003 | 有變化 | — | — |
| 2008 | 70（66） | 1.19 | 9.83（±14.68） | 0.104 | 平穩 | — | — |
| 2009 | 91（70） | 1.24 | 9.81（±11.48） | 0.059 | 平穩 | — | — |
| 2010 | 86（91） | 1.22 | 8.64（±11.20） | 0.073 | 平穩 | — | — |
| 2011 | 125（86） | 1.36 | 13.67（±10.78） | 0.015 | 平穩 | — | — |
| 2012 | 225（125） | 1.70 | 16.41（±6.91） | 0.001 | 有變化 | semantics | — |
| 2013 | 333（225） | 1.59 | 8.52（±4.20） | 0.002 | 有變化 | — | speech recognition · neural |
| 2014 | 557（333） | 1.47 | 4.16（±2.64） | 0.007 | 平穩 | speech | — |
| 2015 | 832（557） | 4.83 | 20.27（±1.59） | 0.001 | 明顯 | word representations · grammar · logic | neural · deep · embedding |
| 2016 | 1,691（832） | 2.59 | 4.73（±0.88） | 0.001 | 有變化 | embedding · evolution · comparable | neural machine · attention · comprehension |
| 2017 | 2,399（1,691） | 1.91 | 1.55（±0.50） | 0.001 | 有變化 | recurrent · neural networks · distributional | adversarial · transfer · news |
| 2018 | 3,729（2,399） | 1.82 | 0.96（±0.34） | 0.001 | 有變化 | grounded · word embeddings · topic | commonsense · textual · clinical |
| 2019 | 5,392（3,729） | 4.42 | 2.69（±0.22） | 0.001 | 明顯 | recurrent neural · code-mixed · rnns | transformer · bert · pre-trained |
| 2020 | 7,123（5,392） | 4.70 | 2.16（±0.17） | 0.001 | 明顯 | neural · embeddings · question | transformers · self-supervised · multilingual |
| 2021 | 8,080（7,123） | 3.06 | 1.01（±0.15） | 0.001 | 明顯 | neural · embeddings · deep | language models · contrastive · few-shot |
| 2022＊ | 5,910（8,080） | 2.90 | 1.05（±0.16） | 0.001 | 有變化 | bert · attention · neural | prompt · large language · prompting |

#### cs.CV（82,771 篇；有轉向值的年份 19 個）

| 年 | 篇數（前一年） | A 倍數 | B ×10⁻³（±1.96 sd） | p | 程度 | ↓ | ↑ |
|---|---|---|---|---|---|---|---|
| 2004 | 35（25） | 2.13 | 173.86（±46.79） | 0.001 | 有變化 | — | — |
| 2005 | 31（35） | 1.08 | 9.79（±37.46） | 0.262 | 平穩 | — | — |
| 2006 | 38（31） | 0.96 | -4.27（±30.76） | 0.587 | 平穩 | — | — |
| 2007 | 61（38） | 1.07 | 6.02（±23.41） | 0.286 | 平穩 | — | — |
| 2008 | 85（61） | 1.32 | 19.90（±16.59） | 0.021 | 平穩 | — | classification |
| 2009 | 147（85） | 1.24 | 9.60（±10.87） | 0.055 | 平穩 | classification · matching | recognition |
| 2010 | 293（147） | 1.49 | 9.94（±5.94） | 0.003 | 平穩 | — | face |
| 2011 | 380（293） | 1.53 | 6.71（±3.83） | 0.007 | 有變化 | handwritten · image segmentation · human face | filtering |
| 2012 | 579（380） | 1.13 | 1.22（±2.76） | 0.176 | 平穩 | — | color |
| 2013 | 862（579） | 1.63 | 3.93（±1.80） | 0.003 | 有變化 | super-resolution · tracking · fractal | deep · convolutional · registration |
| 2014 | 1,342（862） | 3.73 | 10.86（±1.20） | 0.001 | 明顯 | transform · wavelet · stochastic | convolutional · deep · object |
| 2015 | 2,264（1,342） | 8.27 | 17.48（±0.72） | 0.001 | 明顯 | sparse · sparsity · sensing | deep · semantic · cnn |
| 2016 | 3,631（2,264） | 3.56 | 3.69（±0.40） | 0.001 | 明顯 | dictionary · fields · clustering | fully convolutional · residual · adversarial |
| 2017 | 5,723（3,631） | 6.64 | 5.25（±0.28） | 0.001 | 明顯 | attributes · manifolds · binary | generative adversarial · skin lesion · self-supervised |
| 2018 | 8,591（5,723） | 4.58 | 2.13（±0.17） | 0.001 | 明顯 | neural networks · action · convolutional | attention · unsupervised · adversarial |
| 2019 | 11,598（8,591） | 4.19 | 1.33（±0.11） | 0.001 | 明顯 | convolutional · deep · optical flow | few-shot · architecture search · self-supervised |
| 2020 | 15,339（11,598） | 4.36 | 1.07（±0.09） | 0.001 | 明顯 | adversarial networks · convolutional · generative | chest · contrastive · self-supervised |
| 2021 | 17,196（15,339） | 6.80 | 1.53（±0.08） | 0.001 | 明顯 | deep · neural networks · convolutional | transformer · contrastive · vision |
| 2022＊ | 14,508（17,196） | 5.02 | 1.10（±0.08） | 0.001 | 明顯 | deep · convolutional · generative adversarial | transformer · masked · diffusion |

#### cs.LG（120,711 篇；有轉向值的年份 23 個）

| 年 | 篇數（前一年） | A 倍數 | B ×10⁻³（±1.96 sd） | p | 程度 | ↓ | ↑ |
|---|---|---|---|---|---|---|---|
| 2000 | 36（25） | 1.88 | 101.63（±38.08） | 0.001 | 有變化 | — | — |
| 2001 | 23（36） | 1.55 | 66.44（±39.18） | 0.006 | 有變化 | — | — |
| 2002 | 44（23） | 1.28 | 34.77（±42.66） | 0.066 | 平穩 | — | — |
| 2003 | 30（44） | 1.31 | 35.26（±36.43） | 0.045 | 平穩 | — | — |
| 2004 | 38（30） | 0.79 | -24.92（±35.33） | 0.947 | 平穩 | — | — |
| 2005 | 67（38） | 0.90 | -8.18（±21.91） | 0.751 | 平穩 | — | — |
| 2006 | 77（67） | 1.17 | 9.07（±14.21） | 0.111 | 平穩 | — | — |
| 2007 | 84（77） | 1.67 | 33.24（±14.56） | 0.001 | 有變化 | — | — |
| 2008 | 131（84） | 0.99 | -0.56（±11.49） | 0.489 | 平穩 | — | — |
| 2009 | 230（131） | 0.91 | -2.14（±6.88） | 0.708 | 平穩 | — | — |
| 2010 | 334（230） | 1.11 | 1.59（±4.34） | 0.208 | 平穩 | detection · propagation | clustering |
| 2011 | 469（334） | 1.10 | 1.00（±2.90） | 0.248 | 平穩 | inference | convex |
| 2012 | 1,338（469） | 3.27 | 11.69（±1.46） | 0.001 | 明顯 | online learning · recognition · games | bayesian · inference |
| 2013 | 1,407（1,338） | 2.41 | 3.77（±0.75） | 0.001 | 有變化 | latent · causal · graphs | deep · neural · clustering |
| 2014 | 1,739（1,407） | 2.41 | 3.51（±0.74） | 0.001 | 有變化 | bayesian · hidden · mixtures | convolutional · neural network · deep |
| 2015 | 2,484（1,739） | 5.19 | 8.25（±0.57） | 0.001 | 明顯 | ensemble · vector · protein | deep · recurrent neural · convolutional |
| 2016 | 3,576（2,484） | 3.25 | 3.19（±0.41） | 0.001 | 明顯 | pca · multi-armed · subspace | adversarial · bayesian optimization · interactive |
| 2017 | 5,250（3,576） | 7.94 | 6.96（±0.28） | 0.001 | 明顯 | asynchronous · unsupervised learning · distributed | generative adversarial · deep · neural network |
| 2018 | 10,492（5,250） | 2.62 | 1.04（±0.17） | 0.001 | 有變化 | recurrent · deep convolutional · online learning | graph · segmentation · brain |
| 2019 | 19,271（10,492） | 4.16 | 1.12（±0.10） | 0.001 | 明顯 | deep · stochastic · convolutional neural | transformer · federated · graph neural |
| 2020 | 25,875（19,271） | 5.61 | 1.07（±0.06） | 0.001 | 明顯 | deep · recurrent neural · convolutional networks | federated · chest · contrastive |
| 2021 | 26,494（25,875） | 6.14 | 1.04（±0.06） | 0.001 | 明顯 | deep · chest · captioning | federated · transformers · contrastive |
| 2022＊ | 21,188（26,494） | 3.23 | 0.50（±0.06） | 0.001 | 明顯 | deep · convolutional · adversarial | diffusion · transformer · masked |

#### stat.ML（56,138 篇；有轉向值的年份 15 個）

| 年 | 篇數（前一年） | A 倍數 | B ×10⁻³（±1.96 sd） | p | 程度 | ↓ | ↑ |
|---|---|---|---|---|---|---|---|
| 2008 | 102（43） | 0.97 | -1.51（±14.09） | 0.536 | 平穩 | bayesian | — |
| 2009 | 163（102） | 1.28 | 7.38（±7.18） | 0.036 | 平穩 | classification · high-dimensional | sparse |
| 2010 | 250（163） | 0.95 | -0.91（±4.97） | 0.620 | 平穩 | — | — |
| 2011 | 432（250） | 1.51 | 5.55（±3.18） | 0.003 | 有變化 | — | — |
| 2012 | 1,151（432） | 2.56 | 8.15（±1.62） | 0.001 | 有變化 | regression · sparsity · pursuit | latent |
| 2013 | 1,187（1,151） | 2.06 | 3.01（±0.82） | 0.001 | 有變化 | latent · hierarchical · nonparametric | neural · regression · clustering |
| 2014 | 1,359（1,187） | 1.46 | 1.26（±0.79） | 0.006 | 平穩 | clustering · mixtures · bayesian networks | variational inference · aggregation · principal |
| 2015 | 1,823（1,359） | 1.96 | 2.21（±0.63） | 0.001 | 有變化 | ensemble · recognition · logistic regression | deep · neural networks · stochastic |
| 2016 | 2,643（1,823） | 3.28 | 4.09（±0.50） | 0.001 | 明顯 | bayesian · pca · multi-armed | neural networks · adversarial · semi-supervised |
| 2017 | 4,052（2,643） | 9.00 | 10.41（±0.38） | 0.001 | 明顯 | generalized · bounds · sparse | deep · neural · adversarial |
| 2018 | 8,395（4,052） | 10.74 | 7.79（±0.23） | 0.001 | 明顯 | tensor · big data · sparse | reinforcement · deep · adversarial |
| 2019 | 12,751（8,395） | 2.69 | 0.74（±0.12） | 0.001 | 有變化 | deep · generative adversarial · stochastic | graph neural · federated · transformer |
| 2020 | 12,765（12,751） | 7.15 | 2.16（±0.10） | 0.001 | 明顯 | deep · convolutional · driving | federated · contrastive · graph neural |
| 2021 | 5,220（12,765） | 23.98 | 13.21（±0.16） | 0.001 | 明顯 | deep · adversarial · graph | bayesian · causal · gaussian |
| 2022＊ | 3,799（5,220） | 1.41 | 0.36（±0.25） | 0.016 | 平穩 | classification · learning models · alignment | metric · linear bandits · physics-informed |
## 附錄 B：重現方式

只讀快取，不需要載入向量。在 repo 根目錄執行：

```python
import glob, json
def load(prefix, cat):
    return json.load(open(glob.glob(f"app/data_cache/timeline/{prefix}category_{cat}_*.json")[0], encoding="utf-8"))
for cat in ["cs.CL", "cs.CV", "cs.LG", "stat.ML"]:
    tl, tm = load("", cat), load("terms_", cat)
    n = {y["year"]: y["count"] for y in tl["years"]}
    rows = [dict(year=y["year"], n=y["count"], n0=n[y["shift"]["prev_year"]], A=y["shift"]["ratio"],
                 B=y["shift"]["obs"] - y["shift"]["null"], sd=y["shift"]["null_sd"], p=y["shift"]["p"],
                 terms=tm["years"].get(str(y["year"])))
            for y in tl["years"] if y["shift"]]
    sig = [r for r in rows if r["p"] <= 0.01 and r["year"] < 2022]      # 2022 不完整
    print(cat, "A", [r["year"] for r in sorted(sig, key=lambda r: -r["A"])[:3]],
          "B", [r["year"] for r in sorted(sig, key=lambda r: -r["B"])[:3]],
          "B'", [r["year"] for r in sorted([r for r in sig if r["n"] >= 200], key=lambda r: -r["B"])[:3]])
```

斜率是 `numpy.polyfit(log(n_h), log(null), 1)` 的一次項，n_h = 2 ÷ (1/n + 1/n0)。Spearman 用平均名次處理同分。快取簽章：cs.CL `3461657e`、cs.CV `f61993f6`、cs.LG `773b52ef`、stat.ML `c14b2684`（檔名中的雜湊）。
