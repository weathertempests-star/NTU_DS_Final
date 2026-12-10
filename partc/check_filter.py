"""驗證 FilterRouter 的快速 filter（posting list + 排序索引）與 harness 的 ctx.payload.eligible 完全一致。

測試內容：
  1. tests.jsonl 的前 N 個真實條件（預設 500，可用 --offset 換一段）。
  2. 以真實條件為基礎的邊界案例：gt/gte/lt/lte 落在剛好存在的日期值、±1 秒、反向區間、
     NaN 與 float 界限、空集合、未知類別／投稿者、Qdrant {"key": ...} 寫法、bare leaf、
     "must" 鍵、多條件 AND（應走退回路線）。
只需要 payloads（不載入向量）。結果不一致時列出差異並以 exit code 1 結束。

用法：.venv/bin/python partc/check_filter.py Dataset/arxiv_small --tests 500
"""
import argparse
import importlib.util
import json
import random
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Term_Project_Part_II_filtered_bench import PayloadIndex, load_tests  # noqa: E402


def load_router_class(plugin):
    spec = importlib.util.spec_from_file_location("partc_plugin_under_test", plugin)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.FilterRouter


def edge_cases(tests, payload, rng):
    """由真實條件衍生出邊界案例。"""
    out = []
    vals = np.unique(payload.numeric["update_date_ts"][~np.isnan(payload.numeric["update_date_ts"])])
    for t in tests:
        leaf = t["conditions"]["and"][0]
        (field, rule), = leaf.items()
        if field == "update_date_ts":
            b = rule["range"]
            day = float(vals[rng.integers(len(vals))])
            day2 = float(vals[rng.integers(len(vals))])
            lo, hi = min(day, day2), max(day, day2)
            for ops in (("gt", "lt"), ("gte", "lte"), ("gt", "lte"), ("gte", "lt")):
                out.append({"and": [{field: {"range": {ops[0]: lo, ops[1]: hi}}}]})
                out.append({"and": [{field: {"range": {ops[0]: int(lo) - 1, ops[1]: int(hi) + 1}}}]})
            out.append({"and": [{field: {"range": {"gt": b["lt"], "lt": b["gt"]}}}]})       # 反向
            out.append({"and": [{field: {"range": {"gte": lo, "lte": lo}}}]})               # 單日
            out.append({"and": [{field: {"range": {"gt": lo, "lt": lo}}}]})                 # 空
            out.append({"and": [{field: {"range": {"gt": b["gt"] + 0.5}}}]})                 # 只有下界、float
            out.append({"and": [{field: {"range": {"lt": b["lt"]}}}]})                       # 只有上界
            out.append({field: {"range": b}})                                                # bare leaf
            out.append({"must": {"key": field, "range": b}})                                 # Qdrant 寫法
        else:
            v = rule["match"]["value"]
            out.append({"and": [{field: {"match": {"value": v + "__unknown__"}}}]})
            out.append({"key": field, "match": {"value": v}})
            out.append({field: {"match": {"value": v}}})
    out += [
        {"and": [{"update_date_ts": {"range": {"gt": float("nan"), "lt": 2e9}}}]},
        {"and": [{"update_date_ts": {"range": {"gt": -1e18, "lt": 1e18}}}]},
        {"and": [{"update_date_ts": {"range": {"gt": float("-inf")}}}]},
        {"and": [{"labels": {"match": {"value": 123}}}]},
        {"and": [{"labels": {"match": {"value": None}}}]},
        {"and": [{"labels": {"match": {"value": ["cs.CL"]}}}]},                             # unhashable
        {"and": [{"no_such_field": {"match": {"value": "x"}}}]},
        {"and": [{"no_such_field": {"range": {"gt": 1}}}]},
        {"and": [{"labels": {"match": {"any": ["cs.CL", "cs.LG"]}}}]},                     # 退回路線
        {"and": [{"labels": {"match": {"value": "cs.CL"}}},
                 {"update_date_ts": {"range": {"gt": 1.5e9, "lt": 1.6e9}}}]},               # 退回路線
        {"and": []},
        {},
    ]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--tests", type=int, default=500)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--plugin", default=str(ROOT / "Term_Project_Part_II_my_method.py"))
    args = ap.parse_args()

    payload = PayloadIndex.load(args.dataset)
    tests = load_tests(args.dataset, args.tests, args.offset)
    router = load_router_class(args.plugin)()
    t = time.perf_counter()
    router.build_filter_only(payload)
    print(f"filter layer built in {time.perf_counter() - t:.2f}s")

    rng = np.random.default_rng(0)
    random.seed(0)
    real = [t["conditions"] for t in tests]
    edges = edge_cases(tests[:120], payload, rng)
    bad = fast = 0
    for label, conds in (("real", real), ("edge", edges)):
        n_ok = n_fast = 0
        for c in conds:
            try:
                ref = payload.eligible(c)
            except NotImplementedError:
                continue
            got = router.eligible_rows(c)
            n_fast += router.plan(c) is not None
            if len(got) == len(ref) and np.array_equal(np.asarray(got, dtype=np.int64), ref):
                n_ok += 1
            else:
                bad += 1
                print(f"  MISMATCH ({label}) ref={len(ref):,} fast={len(got):,}  "
                      f"{json.dumps(c, default=str)[:200]}")
        fast += n_fast
        print(f"{label}: {n_ok}/{len(conds)} identical, {n_fast} on the fast path")
    print("FILTER CHECK", "PASSED" if bad == 0 else f"FAILED ({bad} mismatches)")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
