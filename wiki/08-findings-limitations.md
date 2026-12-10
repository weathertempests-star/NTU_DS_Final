# 08 發現與限制

[← 回首頁](README.md)

以下數字都由本專案的資料與程式算出（2026-12-10），程式見 [09](09-scripts-and-cache.md)。

## 發現

| # | 發現 | 數據 | 可用在 |
|---|---|---|---|
| 1 | cs.CL 的轉向點在 2015 與 2019–2020 年 | 轉向強度 2015 年 4.82×、2019 年 4.31×、2020 年 4.72×；1995–2014 年都在 1.1–1.9× 之間 | 簡報例子、報告 |
| 2 | 代表作標題能說出各時期的主題 | 2013 年 word2vec（*Efficient Estimation of Word Representations in Vector Space*）、2019 年 XLNet 等預訓練、2021 年 *Improving language models by retrieving from trillions of tokens* | Demo |
| 3 | cs.CL 與機器學習合流 | 同時標記 cs.LG 的比例：2008 年 4% → 2019 年 35%；cs.AI 2022 年 28%；cs.IR 從 20% 降到 5% | 時間軸頁 |
| 4 | 作者軌跡清楚 | Yoshua Bengio（449 篇）：Boltzmann machine → 2014 年神經機器翻譯 → RNN → 因果與高階認知 → 2022 年 GFlowNets；轉向強度最高為 2014 年 1.41×、2019 年 1.42× | 作者頁 |
| 5 | 想法擴散可量化 | GAN 原始論文之後，相似度 > 0.6 的論文從 2014 年 6 篇增加到 2019 年 248 篇；2018、2020 年 cs.CV 超過 cs.LG；2018 年起出現 eess.IV | 延伸功能 F10 |
| 6 | 前人研究查得到合理結果 | GAN 之前最相似的是 *Layer-wise learning of deep generative models*（2012-12，0.718） | 縱向查詢 |

## 限制與對策

| # | 限制 | 證據 | 對策 |
|---|---|---|---|
| L1 | 原始 drift 會被樣本數影響 | cs.CL 的 drift：2005 年 0.12、2021 年 0.0015 | 改用排列檢定的轉向強度 |
| L2 | 向量只來自標題，會抓到字面意思 | 以 *Attention Is All You Need* 為種子，2017 年最相似的是 *A Random Attention Model*（econ.EM，0.648） | 縱向查詢提供「同類別」範圍；介面提示 |
| L3 | 同名標題 | 2022 年另一篇也叫 *Generative Adversarial Networks*（cs.CV），相似度 1.0 | 縱向查詢去除與種子同標題的論文 |
| L4 | 同名作者 | 姓 Bengio 至少 3 位：Yoshua 448 篇、Samy 59 篇（另 4 篇寫成 S.）、Emmanuel 14 篇 | 以 OpenAlex 候選作者讓使用者選 |
| L5 | `update_date_ts` 不是發表日 | 年份分布在 2007、2009、2015 年有異常高峰 | D 使用 v1 投稿日 |
| L6 | arXiv id 存成數字會掉 0 | 1,720,000 筆是 JSON 數字，例如 `704.0001` | 依 [01](01-dataset.md) 的規則還原 |
| L7 | 資料只到 2022-10 | 2022 年 v1 投稿只有 138,771 篇（2021 年 181,597 篇） | 圖上標示「不完整」 |
| L8 | 小樣本年份不穩定 | Bengio 2011 年只有 6 篇；GAN 擴散 2014–2015 年只有 6、16 篇 | 設最低篇數門檻並標註 |
| L9 | 重要程度依賴 OpenAlex 對應 | 對應率未實測 | 先做 E5 覆蓋率實測（見 [07](07-metrics-evaluation.md)） |
| L10 | 有重複 id | 還原後有 4 筆 id 重複 | 縱向查詢去重時一併處理 |
