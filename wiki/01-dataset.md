# 01 資料集：arXiv titles

[← 回首頁](README.md)

## 檔案

| 檔案 | 大小 | 內容 |
|---|---|---|
| `vectors.npy` | 3.3 GB | (2,138,591, 384) float32，已 L2-normalized；encoder 為 all-MiniLM-L6-v2，只編碼**標題** |
| `payloads.jsonl` | 3.6 GB | 每行一篇論文的完整 arXiv metadata；第 i 行對應 `vectors.npy` 第 i 列 |
| `tests.jsonl` | 93 MB | 10,000 個 query：384 維向量、一個 filter、25 個 `closest_ids` 與 `closest_scores` |
| `filters.json` | 0.3 MB | 產生 test 用的候選值：176 個 label、11,954 個 submitter、時間範圍 |

位置：`Final/Dataset/arxiv/`。

## Payload 欄位

| 用途 | 欄位 | 說明 |
|---|---|---|
| benchmark filter | `labels` | 176 種 arXiv 類別；每篇 1–13 個，55% 只有 1 個 |
| benchmark filter | `submitter` | 437,776 個不同值；中位數每人 1 篇；15,189 筆為 null |
| benchmark filter | `update_date_ts` | Unix timestamp，2007-05 到 2022-10 |
| D 使用 | `versions[0].created` | v1 投稿時間，D 的時間軸用這個 |
| D 使用 | `authors_parsed` | `[姓, 名, 後綴]` 的列表，作者索引用 |
| D 顯示 | `id`、`title`、`abstract`、`authors`、`categories`、`doi`、`journal-ref` | `doi` 在前 10 萬筆中約 61% 有值 |

## Test query 的 filter

每個 query 只有**一個條件**：

| 類型 | 數量 | 運算子 | 符合筆數中位數 | selectivity（最小–最大） |
|---|---|---|---|---|
| `labels` | 3,262 | `match` | 約 11,393（0.53%） | 0.0018% – 7.8% |
| `submitter` | 3,349 | `match` | 約 35（0.0016%） | 0.0012% – 0.16% |
| `update_date_ts` | 3,389 | `range`（只有 `gt` + `lt`） | 約 575,412（27%） | 0.74% – 50% |

## 時間欄位：用 v1，不用 `update_date_ts`

- `update_date_ts` 是 metadata **最後更新日**，不是發表日。它的年份分布在 2007、2009、2015 年有異常高峰（推測是 arXiv 批次更新）。
- D 的時間軸一律用 `versions[0].created`（v1 投稿日）。範圍是 1986–2022 年，2022 年只到 10 月。
- **benchmark（A–C）仍照 `update_date_ts` 計算**，因為 test 的條件用的是它。

## arXiv id 還原（與 OpenAlex 比對前必做）

`payload.id` 有三種形式：

| 形式 | 筆數 | 例子 | 問題 |
|---|---|---|---|
| JSON 數字 | 1,720,000 | `704.0001` | 開頭與結尾的 0 會不見 |
| 舊式字串 | 414,117 | `acc-phys\/9411001` | 斜線被跳脫 |
| 新式字串 | 4,474 | `2209.14285` | 無 |

還原規則（以**原始文字**處理，不要先轉成 float）：

```python
def normalize_arxiv_id(raw: str) -> str:
    """還原 arXiv id：補回開頭與結尾的 0，並移除跳脫斜線。"""
    v = raw.replace("\\/", "/")
    if "/" in v:                        # 舊式，例如 hep-th/9901001
        return v
    left, _, right = v.partition(".")
    left = left.zfill(4)                # 704 -> 0704
    width = 5 if int(left) >= 1501 else 4   # 2015 年起序號為 5 位
    return f"{left}.{right.ljust(width, '0')}"
```

驗證結果：還原後 2,138,591 筆中有 2,138,587 個不同 id（4 筆重複）；`1406.2661`（GAN）與 `1706.03762`（Attention）都正確。另有 45,644 筆的 id 年月與 v1 年月不同，這是正常現象（月底投稿、隔月公開），不是錯誤。

## 資源需求

| 項目 | 需求 |
|---|---|
| 向量載入 | 約 3.3 GB RAM |
| HNSW index | 再加約 3.3 GB 向量副本 + graph |
| 建議 | 在 Windows 本機、RAM ≥ 16 GB 執行 benchmark 與後端 |
| 掛載磁碟讀取 | 在 Linux VM 經掛載磁碟用 mmap 隨機讀取會出現 Bus error；改用一般檔案讀取（見 [09](09-scripts-and-cache.md)） |
