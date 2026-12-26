# 08 發現與限制

[← 回首頁](README.md)

以下數字都由本專案的資料與程式算出（2026-12-10；7–10 與 L11–L15 為 2026-12-11 batch2 新增），程式見 [09](09-scripts-and-cache.md)。

## 發現

| # | 發現 | 數據 | 可用在 |
|---|---|---|---|
| 1 | cs.CL 的轉向點在 2015 與 2019–2020 年 | 轉向倍數（1,000 次排列）2015 年 4.83×、2019 年 4.42×、2020 年 4.70×、2021 年 3.06×，都是「明顯轉向」；1995–2014 年都在 1.0–1.9× 之間。舊版 30 次排列是 4.82／4.31／4.72 | 簡報例子、報告 |
| 2 | 代表作標題能說出各時期的主題 | 2013 年 word2vec（*Efficient Estimation of Word Representations in Vector Space*）、2019 年 XLNet 等預訓練、2021 年 *Improving language models by retrieving from trillions of tokens* | Demo |
| 3 | cs.CL 與機器學習合流 | 同時標記 cs.LG 的比例：2008 年 4% → 2019 年 35%；cs.AI 2022 年 28%；cs.IR 從 20% 降到 5% | 時間軸頁 |
| 4 | 作者軌跡清楚 | Yoshua Bengio（449 篇）：Boltzmann machine → 2014 年神經機器翻譯 → RNN → 因果與高階認知 → 2022 年 GFlowNets；轉向強度最高為 2014 年 1.41×、2019 年 1.42× | 12/23 起原型的作者時間軸可重現（450 篇，以 OpenAlex 作者 ID 計）；逐年轉向見 L17 |
| 5 | 想法擴散可量化 | GAN 原始論文之後，相似度 > 0.6 的論文從 2014 年 6 篇增加到 2019 年 248 篇；2018、2020 年 cs.CV 超過 cs.LG；2018 年起出現 eess.IV | 延伸功能 F10 |
| 6 | 前人研究查得到合理結果 | GAN 之前最相似的是 *Layer-wise learning of deep generative models*（2012-12，0.718） | 縱向查詢 |
| 7 | 轉向倍數會隨篇數變大 | 雜訊基準 null 與篇數成反比（4 個建議類別 log–log 斜率 −0.93 至 −1.00）；cs.LG 2021 年 6.14×、2012 年 3.27×，但扣雜訊差距 1.04 × 10⁻³ 與 11.7 × 10⁻³，相差 11 倍；Spearman(倍數, 篇數) = 0.68–0.82 | 說明卡、報告限制、D1（見 [評估報告](../reports/2026-12-11-shift-metric-evaluation.md)） |
| 8 | 標題關鍵詞說得出「從什麼轉到什麼」 | cs.CL 2019：↓ recurrent neural → ↑ transformer · bert · pre-trained；2015：↑ neural · deep · embedding；cs.LG 2017：↑ generative adversarial；cs.CV 2021：↑ transformer · contrastive · vision | 時間軸 tooltip、代表論文標題列、AI 轉變卡的提示 |
| 9 | 時期標籤清楚 | cs.CL ≤2014 grammars · statistical｜2015–18 recurrent neural · deep｜2019–22 language models · transformer；cs.CV ≤2014 wavelet · sparse｜2015–16 convolutional · dictionary｜2017–20 deep · convolutional｜2021–22 transformer · contrastive；cs.LG ≤2016 clustering · matrix｜2017–19 deep · adversarial｜2020–22 federated · graph neural；stat.ML ≤2016 sparse · matrix｜2017–20 deep · neural｜2021–22 causal · offline | 簡報、時期條 |
| 10 | 兩段比較抓得到典範轉移 | cs.CL 2015–18 → 2019–22：↓ recurrent neural · convolutional · deep · statistical · memory；↑ language models · transformer · pre-trained · pre-training · generation | 時間軸頁底部的比較卡 |

## 限制與對策

| # | 限制 | 證據 | 對策 |
|---|---|---|---|
| L1 | 原始 drift 會被樣本數影響 | cs.CL 的 drift：2005 年 0.12、2021 年 0.0015 | 改用排列檢定的轉向強度 |
| L2 | 向量只來自標題，會抓到字面意思 | 以 *Attention Is All You Need* 為種子，2017 年最相似的是 *A Random Attention Model*（econ.EM，0.648） | 縱向查詢提供「同類別」範圍；介面提示。轉變詞可切到「標題＋摘要」（F18），但向量（轉向強度、代表論文、縱向查詢）仍只有標題 |
| L3 | 同名標題 | 2022 年另一篇也叫 *Generative Adversarial Networks*（cs.CV），相似度 1.0 | 縱向查詢去除與種子同標題的論文 |
| L4 | 同名作者 | 姓 Bengio 至少 3 位：Yoshua 448 篇、Samy 59 篇（另 4 篇寫成 S.）、Emmanuel 14 篇 | 以 OpenAlex 作者 ID 區分，候選由使用者選（12/23，見 L16） |
| L5 | `update_date_ts` 不是發表日 | 年份分布在 2007、2009、2015 年有異常高峰 | D 使用 v1 投稿日 |
| L6 | arXiv id 存成數字會掉 0 | 1,720,000 筆是 JSON 數字，例如 `704.0001` | 依 [01](01-dataset.md) 的規則還原 |
| L7 | 資料只到 2022-10 | 2022 年 v1 投稿只有 138,771 篇（2021 年 181,597 篇） | 圖上標示「不完整」 |
| L8 | 小樣本年份不穩定 | Bengio 2011 年只有 6 篇；GAN 擴散 2014–2015 年只有 6、16 篇 | 設最低篇數門檻並標註 |
| L9 | 重要程度依賴 OpenAlex 對應 | cs.CL 38,147 篇全部對應到（status = ok）；其他類別抓取中（見 [05](05-openalex.md)） | 首頁依覆蓋率顯示標籤；百分位保護 |
| L10 | 有重複 id | 還原後有 4 筆 id 重複 | 縱向查詢去重時一併處理 |
| L11 | 轉向倍數不能跨年比大小 | 見發現 7 | 介面只顯示三級用詞，說明卡寫明限制；12/28 報告的限制段落見 [評估報告](../reports/2026-12-11-shift-metric-evaluation.md) §5 |
| L12 | 高倍數不一定是主題轉向 | stat.ML 2021 年 23.98×（全表最大）：2018–2020 年 89–95% 的 stat.ML 論文同時掛 cs.LG，2021 年篇數 −59%，屬於 arXiv 交叉列出的組成改變；它仍成為 stat.ML 的時期分界（2021–22 causal · offline） | 報告限制；換指標也解決不了（B 同樣排第 1）。首頁 stat.ML 建議卡片改為直接帶到 2017 年（↑ deep · neural · adversarial），不落在 2021 |
| L13 | 轉變詞有雜訊、會漏詞 | 雙字詞會截斷三字詞（recurrent neural、large language）；含數字的詞一律濾掉，所以 covid-19、word2vec、gpt-3 不會出現；零星弱詞（rnns、question、code-mixed）；小年份常常沒有詞（cs.CL 1997–2011 大多 0 個） | 介面註明「統計訊號，可能有雜訊」；AI 轉變卡的 prompt 也註明。「標題＋摘要」模式（F18）補回部分漏詞：cs.CL 2015 ↑ 多 recurrent neural、attention，2019 ↑ 多 fine-tuning；詞彙仍以標題為錨，所以只在摘要出現的詞不會被選 |
| L14 | 百分位保護讓部分論文暫時沒有百分位 | 群組（v1 年 × first_label）抓取覆蓋率 < 0.9 時不算百分位；cs.CL 有百分位的論文從 95.8% 降到 79.6%，因為交叉列出的論文所在群組還沒抓完 | 全量抓取完成後回升 |
| L15 | demo 的 AI 快取會隨抓取進度失效 | 代表論文依百分位重排，群組覆蓋率跨過 0.9 後前 5 名可能改變，shift 請求的 rows 跟著變；WP-I 判斷 cs.CL 2020、2013 的轉變卡幾乎確定會失效 | 抓取完成後、12/15 前用 e2e-real 重建一次快取（見 [10](10-deliverables.md)） |

## 未實作

| # | 項目 | 狀態 | 影響與說法 |
|---|---|---|---|
| L16 | 作者以 OpenAlex 的作者 ID 區分，可能分錯或合併 | 12/23 完成作者時間軸與同作者範圍（683,618 位至少 2 篇的作者）。同一人可能有多個 ID（*Terence Tao* 有 282 篇與 2 篇兩個），縮寫姓名的高能物理作者會混在一起（*D. Wang* 1,322 篇） | 候選附篇數、活躍年份、主要類別讓使用者辨認；同名時不自動合併 |
| L17 | 個別作者的逐年轉向大多不顯著 | 每年只有數篇到數十篇。Yoshua Bengio 450 篇全部是「平穩」（最高 2014 年 1.41×），Edward Witten 有 4 年是「有變化」 | 作者每年 5 篇才計算；頁面自動比較前後期用詞（Bengio 1995–2018 → 2019–2022：↓ deep、recurrent neural、translation，↑ representation learning） |

## 收藏、推薦論文與帳號的限制（2026-12-24）

| # | 限制 | 說明 | 對策 |
|---|---|---|---|
| L18 | 帳號只存在執行後端的那台電腦 | 專案在本機執行，沒有共用的伺服器；換到另一台電腦的後端就沒有這個帳號 | 用 JSON 匯出、匯入搬移收藏 |
| L19 | 忘記密碼只能靠救援碼 | 沒有寄信功能，所以不收 email；救援碼也遺失就無法重設 | 註冊時提供複製與下載；登入後可在帳號頁重新產生 |
| L20 | 試錯次數只記在記憶體 | 重新啟動後端就歸零；多個後端行程也不共用 | 課程原型只跑一個行程。公開部署時要改存共用的地方 |
| L21 | 公開部署前還要補的事 | 沒有 https 時 cookie 不帶 Secure；放在反向代理後面時，來源位址會是代理的位址，次數限制會把所有人算在一起 | 需要 https，並讓代理帶上真正的來源位址 |
| L22 | 推薦只看標題向量 | 和 L2 相同：標題字面相似就會被推薦；也沒有用到點擊或評分 | 每篇寫明接近哪一篇收藏，使用者自己判斷；可加類別與年份 |
