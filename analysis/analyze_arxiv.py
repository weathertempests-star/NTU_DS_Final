"""
分析 arXiv filtered-ANN 資料集 (Analyze the arXiv dataset).
用法: python analyze_arxiv.py <arxiv 資料夾> <輸出資料夾>
以串流 (streaming) 方式讀 payloads.jsonl，避免一次載入 3.6 GB。
"""
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np


def scan_payloads(path):
    """讀 payload，只回傳 filter 用到的欄位統計 (labels / submitter / timestamp)。"""
    labels, submitters, n_labels = Counter(), Counter(), Counter()
    keys, nulls = Counter(), Counter()
    ts = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f):
            p = json.loads(line)
            if i < 100_000:                      # 欄位結構只抽樣前 10 萬筆
                keys.update(p.keys())
                nulls.update(k for k, v in p.items() if v in (None, ""))
            labels.update(p.get("labels") or [])
            n_labels[len(p.get("labels") or [])] += 1
            submitters[p.get("submitter")] += 1
            ts.append(p.get("update_date_ts", -1))
    return labels, submitters, n_labels, keys, nulls, np.asarray(ts, dtype=np.int64)


def selectivity(cond, labels, submitters, ts_sorted, n):
    """計算單一 test 條件的符合比例 (eligible rows / N)。"""
    (field, rule), = cond["and"][0].items()
    if field == "labels":
        cnt = labels[rule["match"]["value"]]
    elif field == "submitter":
        cnt = submitters[rule["match"]["value"]]
    else:                                         # update_date_ts range
        r = rule["range"]
        lo = r.get("gte", r.get("gt", -np.inf))
        hi = r.get("lte", r.get("lt", np.inf))
        lo_side = "left" if "gte" in r else "right"
        hi_side = "right" if "lte" in r else "left"
        cnt = np.searchsorted(ts_sorted, hi, hi_side) - np.searchsorted(ts_sorted, lo, lo_side)
    return field, int(cnt) / n


def year_hist(ts):
    """每年論文數 (依 update_date_ts)。"""
    years = ts.astype("datetime64[s]").astype("datetime64[Y]").astype(int) + 1970
    y, c = np.unique(years, return_counts=True)
    return {int(a): int(b) for a, b in zip(y, c)}


def main(folder, out):
    folder, out = Path(folder), Path(out)
    out.mkdir(exist_ok=True)
    labels, subs, n_labels, keys, nulls, ts = scan_payloads(folder / "payloads.jsonl")
    np.save(out / "update_date_ts.npy", ts)       # 給 filter 層重用
    n = len(ts)
    ts_sorted = np.sort(ts)

    sel = {"labels": [], "submitter": [], "update_date_ts": []}
    range_ops = Counter()
    with open(folder / "tests.jsonl", encoding="utf-8") as f:
        for line in f:
            c = json.loads(line)["conditions"]
            field, s = selectivity(c, labels, subs, ts_sorted, n)
            sel[field].append(s)
            if field == "update_date_ts":
                range_ops[tuple(sorted(c["and"][0][field]["range"]))] += 1

    q = [0, 0.1, 0.25, 0.5, 0.75, 0.9, 1]
    stats = {
        "n_rows": n,
        "payload_keys": dict(keys), "payload_null_ratio_first100k": {k: v / 100_000 for k, v in nulls.items()},
        "n_distinct_labels": len(labels), "labels_top20": labels.most_common(20),
        "labels_bottom10": labels.most_common()[-10:], "labels_per_paper": dict(sorted(n_labels.items())),
        "n_distinct_submitters": len(subs), "submitters_top10": subs.most_common(10),
        "submitter_count_quantiles": np.quantile(list(subs.values()), q).tolist(),
        "ts_quantiles": np.quantile(ts, q).tolist(), "ts_invalid": int((ts < 0).sum()),
        "year_hist": year_hist(ts),
        "range_ops": {str(k): v for k, v in range_ops.items()},
        "selectivity_quantiles": {k: np.quantile(v, q).tolist() for k, v in sel.items()},
        "selectivity_rows_median": {k: float(np.median(v) * n) for k, v in sel.items()},
    }
    (out / "arxiv_stats.json").write_text(json.dumps(stats, indent=1, default=int), encoding="utf-8")
    print("done")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
