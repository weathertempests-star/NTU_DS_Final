"""邊界測試：k <= 0、k = 1、k 很大、空集合、未知值、多條件（退回路線）、degraded 路線。

每個案例都檢查：回傳 id 不重複、都在 filter 內、筆數 = min(k, 符合筆數)，並列出與 Exact 的 recall。
用法：.venv/bin/python partc/test_edge_cases.py Dataset/arxiv_small
"""
import importlib.util
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Term_Project_Part_II_filtered_bench import Context, PayloadIndex, load_tests, load_vectors, prepare_query  # noqa: E402


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else "Dataset/arxiv_small"
    spec = importlib.util.spec_from_file_location("plug_e", ROOT / "Term_Project_Part_II_my_method.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    payload = PayloadIndex.load(folder)
    tests = load_tests(folder, 60)
    X = load_vectors(folder, "cosine")
    ctx = Context(folder, X, payload, "cosine")
    m = mod.METHODS[0]
    m.build(ctx)
    conds = [t["conditions"] for t in tests[:30]] + [
        {"and": [{"labels": {"match": {"value": "no.such.label"}}}]},
        {"and": [{"submitter": {"match": {"value": "Nobody At All"}}}]},
        {"and": [{"update_date_ts": {"range": {"gt": 2e9, "lt": 1e9}}}]},
        {"and": [{"update_date_ts": {"range": {"gte": 0}}}]},                       # 全部
        {"and": [{"labels": {"match": {"any": ["cs.CL", "cs.LG"]}}}]},
        {"and": [{"labels": {"match": {"value": "hep-ph"}}},
                 {"update_date_ts": {"range": {"gt": 1.2e9, "lt": 1.25e9}}}]},
        {"or": [{"labels": {"match": {"value": "cs.CL"}}}, {"labels": {"match": {"value": "cs.LG"}}}]},
        {},
    ]
    q = prepare_query(tests[0]["query"], "cosine")
    bad = 0
    for degraded in (False, True):
        m.degraded = degraded
        for c in conds:
            mask = payload.mask(c)
            n_ok = int(mask.sum())
            for k in (0, 1, 10, 100, 700):
                out = m.search(q, c, k)
                ex = ctx.exact_topk(mask, q, k)
                ok = (len(out) == len(set(out)) == min(max(k, 0), n_ok)
                      and all(mask[i] for i in out))
                rec = len(set(out) & set(ex)) / len(ex) if ex else 1.0
                if not ok or rec < (0.99 if k <= 10 else 0.97):   # 大 k 只是近似，放寬
                    bad += 1
                    print(f"  BAD degraded={degraded} k={k} n_ok={n_ok} returned={len(out)} recall={rec:.3f} {str(c)[:100]}")
    print("EDGE TESTS", "PASSED" if bad == 0 else f"FAILED ({bad})")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
