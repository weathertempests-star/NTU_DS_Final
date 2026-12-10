"""把 harness 的逐 query CSV 依 filter 類型（labels／submitter／update_date_ts）分組彙整。

CSV 本身沒有 filter 類型，所以用 tests.jsonl 依 query 編號（加上 --offset）對齊。
輸出每個方法、每個類型的 recall@k（對 closest_ids）、vs exact、平均／p95 毫秒。

用法：.venv/bin/python partc/summarize.py Dataset/arxiv_small partc/results/x.csv [--offset 0]
"""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("csv")
    ap.add_argument("--offset", type=int, default=0)
    args = ap.parse_args()

    kinds = []
    with (Path(args.dataset) / "tests.jsonl").open(encoding="utf-8") as f:
        for i, line in enumerate(f):
            if i < args.offset:
                continue
            c = json.loads(line)["conditions"]
            leaf = c["and"][0] if isinstance(c, dict) and "and" in c and len(c["and"]) == 1 else {}
            kinds.append(next(iter(leaf), "other"))
            if len(kinds) >= 200_000:
                break
    rows = defaultdict(lambda: defaultdict(list))
    order = []
    with open(args.csv, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            m = r["method"]
            if m not in order:
                order.append(m)
            kind = kinds[int(r["query"])]
            for key in (kind, "ALL"):
                rows[m][key].append((float(r["recall"]) if r["recall"] not in ("", "nan") else np.nan,
                                     float(r["recall_vs_exact"]) if r["recall_vs_exact"] not in ("", "nan") else np.nan,
                                     float(r["latency_ms"])))
    groups = ["ALL", "labels", "submitter", "update_date_ts"]
    print(f"{'method':34s}" + "".join(f"{g:>34s}" for g in groups))
    print(f"{'':34s}" + "".join(f"{'recall  vsExact  mean   p95':>34s}" for _ in groups))
    for m in order:
        cells = []
        for g in groups:
            a = np.array(rows[m].get(g, []), dtype=float)
            if len(a) == 0:
                cells.append(f"{'-':>34s}")
                continue
            cells.append(f"{np.nanmean(a[:, 0]):8.4f} {np.nanmean(a[:, 1]):8.4f} "
                         f"{a[:, 2].mean():7.3f} {np.percentile(a[:, 2], 95):7.3f}".rjust(34))
        print(f"{m[:34]:34s}" + "".join(cells))


if __name__ == "__main__":
    main()
