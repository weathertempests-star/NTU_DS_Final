"""對抗性測試（review 補充）：直接打 FilterRouter 最容易出錯的地方。

  1. 時間倒排表的 list 邊界：直接呼叫 _scan／_search_range，lo、hi 落在 chunk 邊界、
     邊界 ±1、整份資料尾端、exact_below 門檻 ±1；檢查粗排候選全部在 [lo, hi) 內
     （IDSelectorRange 有效）、不重複、筆數 = min(k, hi - lo)、與精確結果的 recall。
  2. range 界限：落在重複值上、±0.5、int／float／超大 int／±inf、bool 界限、
     Qdrant {"key": ...} 寫法；快速 filter 必須與 payload.eligible 逐筆相同。
  3. 奇怪形狀：{"and": dict}、巢狀 and、重複 leaf、or／not 單一元素、match 內多個鍵、
     一個欄位多個運算、未知運算子、unhashable 欄位名。harness 丟例外時，外掛也要丟同類例外；
     否則回傳結果必須合法（不重複、都在 filter 內、筆數正確）。
  4. query 是 float64 或非連續陣列時，結果與 float32 連續陣列相同。
  5. 另一種 metric（l2、ip）：build 後快速路線仍合法、recall 接近 1。
  6. faiss 建索引時就丟例外（模擬舊版 faiss）：build 不可中斷，改走精確路線。

用法：.venv/bin/python partc/test_adversarial.py Dataset/arxiv_small
只用小型資料；不使用網路、不讀寫資料集以外的檔案。
"""
import importlib.util
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Term_Project_Part_II_filtered_bench import (  # noqa: E402
    Context, PayloadIndex, load_tests, load_vectors, prepare_query)

FAILS = []


def check(ok, msg):
    if not ok:
        FAILS.append(msg)
        print("  FAIL", msg)


def load_plugin():
    spec = importlib.util.spec_from_file_location("plug_adv", ROOT / "Term_Project_Part_II_my_method.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def valid_result(out, mask, k, tag):
    """回傳值合法：int、不重複、都在 mask 內、筆數 = min(k, 符合筆數)。"""
    n_ok = int(mask.sum())
    check(len(out) == len(set(out)), f"{tag}: duplicate ids")
    check(all(0 <= int(i) < len(mask) and mask[int(i)] for i in out), f"{tag}: id outside filter")
    check(len(out) == min(max(k, 0), n_ok), f"{tag}: returned {len(out)} expected {min(max(k, 0), n_ok)}")


def test_range_lists(m, ctx, queries):
    """1. list 邊界與 selector。"""
    info = m.ranges["update_date_ts"]
    perm, M, ch, ex = info["perm"], info["m"], m.chunk, m.exact_below
    cases = [(0, M), (ch, 2 * ch), (3 * ch, 5 * ch), (3 * ch + 1, 5 * ch - 1), (3 * ch - 1, 5 * ch + 1),
             (3 * ch, M), (M - ex - 1, M), (M - ex, M), (0, ex), (0, ex + 1), (ch - 7, ch - 7 + ex + 1),
             (ch - 1, 2 * ch + 1), ((M // ch) * ch, M), ((M // ch) * ch - 1, M - 1), (5, M - 5)]
    cases = [(lo, hi) for lo, hi in cases if 0 <= lo < hi <= M]
    recs = []
    for lo, hi in cases:
        elig = np.zeros(ctx.n, dtype=bool)
        elig[perm[lo:hi]] = True
        for qi, q in enumerate(queries):
            for k in (1, 10, 100):
                tag = f"range lo={lo} hi={hi} q={qi} k={k}"
                if hi - lo > ex and m.codec == "bin":  # 二元碼：段內位置加 lo 後都在 [lo, hi)
                    pos = lo + m._scan_bin(info["index"][lo:hi], q, k)
                    check(pos.min() >= lo and pos.max() < hi, f"{tag}: bin candidates outside [lo,hi)")
                    check(len(pos) == len(np.unique(pos)) == min(hi - lo, max(m.bin_rerank, 6 * k)),
                          f"{tag}: bin candidates {len(pos)}")
                elif hi - lo > ex:                    # 直接檢查粗排候選（精排前）都在 [lo, hi)
                    l0, l1 = lo // ch, (hi - 1) // ch + 1
                    sel = None
                    if lo != l0 * ch or (hi != l1 * ch and hi != M):
                        import faiss
                        sel = faiss.IDSelectorRange(lo, hi, True)
                    pos = m._scan(info["index"], l0, l1, q, k, sel)
                    check(len(pos) > 0 and pos.min() >= lo and pos.max() < hi,
                          f"{tag}: coarse candidates outside [lo,hi): min={pos.min() if len(pos) else None} "
                          f"max={pos.max() if len(pos) else None}")
                    check(len(pos) == len(np.unique(pos)), f"{tag}: duplicate coarse candidates")
                    check(len(pos) == min(hi - lo, max(m.rerank, 2 * k + m.rerank // 2)),
                          f"{tag}: coarse candidates {len(pos)}")
                out = m._search_range("update_date_ts", lo, hi, q, k)
                valid_result(out, elig, k, tag)
                exact = ctx.exact_topk(elig, q, k)
                recs.append(len(set(out) & set(exact)) / max(1, len(exact)))
    r = float(np.mean(recs))
    print(f"[1] range list boundaries: {len(cases)} (lo,hi) cases x {len(queries)} queries x 3 k, "
          f"mean recall vs exact {r:.4f}")
    check(r >= 0.99, f"range boundary recall {r:.4f} < 0.99")


def range_conditions(payload):
    """2. 各種 range 界限。"""
    col = payload.numeric["update_date_ts"]
    vals = np.unique(col[~np.isnan(col)])
    v = [float(vals[i]) for i in (0, 1, len(vals) // 3, len(vals) // 2, -2, -1)]
    f = "update_date_ts"
    out = []
    for a in v:
        for b in v:
            for ops in (("gt", "lt"), ("gte", "lte"), ("gt", "lte"), ("gte", "lt")):
                out.append({"and": [{f: {"range": {ops[0]: a, ops[1]: b}}}]})
        out += [{"and": [{f: {"range": {"gt": a - 0.5}}}]}, {"and": [{f: {"range": {"gte": a + 0.5}}}]},
                {"and": [{f: {"range": {"lt": int(a)}}}]}, {"and": [{f: {"range": {"lte": int(a)}}}]},
                {"key": f, "range": {"gte": a, "lte": a}}, {f: {"range": {"gt": a, "gte": a - 1, "lt": 2 ** 62}}}]
    out += [{"and": [{f: {"range": {"gt": 2 ** 70}}}]}, {"and": [{f: {"range": {"lt": -(2 ** 70)}}}]},
            {"and": [{f: {"range": {"lte": float("inf")}}}]}, {"and": [{f: {"range": {"gte": float("-inf")}}}]},
            {"and": [{f: {"range": {"gt": True}}}]}, {"and": [{f: {"range": {"lt": "2020"}}}]},
            {"and": [{f: {"range": {"gt": float("nan")}}}]}, {"and": [{f: {"range": {}}}]}]
    return out


def odd_shapes():
    """3. 奇怪形狀。"""
    L = {"labels": {"match": {"value": "cs.CL"}}}
    S = {"labels": {"match": {"value": "hep-ph"}}}
    R = {"update_date_ts": {"range": {"gt": 1.2e9, "lt": 1.3e9}}}
    return [
        {"and": L}, {"must": [L]}, {"and": [{"and": [L]}]}, {"and": [{"must": {"and": [R]}}]},
        {"and": [L, L]}, {"and": [L, S]}, {"or": [L]}, {"should": L}, {"not": [L]}, {"must_not": [R]},
        {"and": [L], "or": [S]}, L, R, {"key": "labels", "match": {"value": "cs.CL"}},
        {"key": "labels", "match": {"value": "cs.CL"}, "range": {"gt": 0}},
        {"labels": {"match": {"value": "cs.CL", "any": ["hep-ph"]}}},
        {"labels": {"match": {"value": "cs.CL"}, "range": {"gt": 0}}},
        {"labels": {"match": {"any": ["cs.CL"]}}}, {"labels": {"match": {"except": ["cs.CL"]}}},
        {"labels": {"match": {"text": "cs."}}}, {"labels": {"match": {}}},
        {"labels": {"match": {"value": True}}}, {"labels": {"match": {"value": 1}}},
        {"labels": {"match": {"value": {"x": 1}}}},
        {"update_date_ts": {"match": {"value": 1}}}, {"labels": {"range": {"gt": 0}}},
        {"labels": {"between": [1, 2]}}, {"update_date_ts": {"range": {"between": 1}}},
        {"key": ["labels"], "match": {"value": "cs.CL"}}, {"and": []}, {"and": [{}]}, {},
        {"submitter": {"match": {"value": None}}}, {"license": {"match": {"value": None}}},
    ]


def compare_filter_and_search(m, ctx, conds, q, tag):
    n_raise = 0
    for i, c in enumerate(conds):
        try:
            mask = ctx.payload.mask(c)
            ref_exc = None
        except Exception as e:                       # noqa: BLE001
            ref_exc = type(e)
        for k in (1, 10):
            try:
                out = m.search(q, c, k)
                exc = None
            except Exception as e:                   # noqa: BLE001
                exc = type(e)
            if ref_exc is not None:
                n_raise += 1
                check(exc is ref_exc, f"{tag}[{i}] harness raises {ref_exc}, plugin {exc}: {c}")
                continue
            check(exc is None, f"{tag}[{i}] plugin raised {exc}: {c}")
            if exc is None:
                valid_result(out, mask, k, f"{tag}[{i}] k={k} {str(c)[:80]}")
        if ref_exc is None:
            got = m.eligible_rows(c)
            check(np.array_equal(np.asarray(got, dtype=np.int64), np.flatnonzero(mask)),
                  f"{tag}[{i}] eligible_rows mismatch: {c}")
    print(f"[{tag}] {len(conds)} conditions checked ({n_raise} raise in both)")


def test_query_layout(m, q, conds):
    """4. float64／非連續 query。"""
    q64 = q.astype(np.float64)
    big = np.zeros(2 * len(q), dtype=np.float32)
    big[::2] = q
    qnc = big[::2]                                   # 非連續 view
    for c in conds:
        a = m.search(q, c, 10)
        check(m.search(q64, c, 10) == a, f"float64 query differs: {c}")
        check(m.search(qnc, c, 10) == a, f"non-contiguous query differs: {c}")
    print(f"[4] query dtype/layout: {len(conds)} conditions")


def test_metric(mod, folder, payload, tests, metric):
    """5. 其他 metric。"""
    X = load_vectors(folder, metric)
    ctx = Context(folder, X, payload, metric)
    m = mod.FilterRouter()
    m.build(ctx)
    check(not m.degraded, f"{metric}: degraded")
    recs = []
    for t in tests[:150]:
        q = prepare_query(t["query"], metric)
        c = t["conditions"]
        mask = payload.mask(c)
        out = m.search(q, c, 10)
        valid_result(out, mask, 10, f"metric={metric}")
        ex = ctx.exact_topk(mask, q, 10)
        if ex:
            recs.append(len(set(out) & set(ex)) / len(ex))
    r = float(np.mean(recs))
    print(f"[5] metric={metric}: mean recall vs exact {r:.4f} over {len(recs)} queries")
    check(r >= 0.99, f"metric {metric} recall {r:.4f}")


def test_build_failure(mod, ctx, tests):
    """6. faiss 建索引就丟例外（模擬舊版 faiss）：build 不可中斷，查詢走精確路線且結果與 Exact 相同。"""
    import faiss
    orig = faiss.IndexIVFPQFastScan

    def boom(*a, **kw):
        raise AttributeError("simulated: IndexIVFPQFastScan missing")

    faiss.IndexIVFPQFastScan = boom
    try:
        m = mod.FilterRouter(codec="pq")
        m.build(ctx)
    finally:
        faiss.IndexIVFPQFastScan = orig
    check(m.degraded, "build failure did not set degraded")
    for t in tests[:60]:
        q = prepare_query(t["query"], ctx.metric)
        c = t["conditions"]
        mask = ctx.payload.mask(c)
        out = m.search(q, c, 10)
        valid_result(out, mask, 10, "build-failure")
        check(set(out) == set(ctx.exact_topk(mask, q, 10)), f"build-failure: not exact for {c}")
    print("[6] faiss build failure -> degraded exact path: 60 queries")


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else "Dataset/arxiv_small"
    mod = load_plugin()
    payload = PayloadIndex.load(folder)
    tests = load_tests(folder, 200)
    X = load_vectors(folder, "cosine")
    ctx = Context(folder, X, payload, "cosine")
    queries = [prepare_query(t["query"], "cosine") for t in tests[:4]]
    rng = np.random.default_rng(7)
    queries.append(np.ascontiguousarray(X[int(rng.integers(ctx.n))]))   # 與資料列完全相同的 query

    for codec in ("pq", "bin", "auto"):              # auto = 交件預設（依機器選 pq 或 bin）
        m = mod.FilterRouter(codec=codec)
        m.build(ctx)
        check(not m.degraded, f"cosine {codec}: degraded (self-test failed)")
        test_range_lists(m, ctx, queries)
        compare_filter_and_search(m, ctx, range_conditions(payload), queries[0], "2-range")
        compare_filter_and_search(m, ctx, odd_shapes(), queries[1], "3-shapes")
        test_query_layout(m, queries[2], [t["conditions"] for t in tests[:40]])
        m.degraded = True                                # degraded 路線也要合法
        compare_filter_and_search(m, ctx, odd_shapes() + [t["conditions"] for t in tests[:40]],
                                  queries[3], "3-shapes-degraded")
        m.degraded = False
    test_build_failure(mod, ctx, tests)
    del X, ctx
    for metric in ("l2", "ip"):
        test_metric(mod, folder, payload, tests, metric)

    print("ADVERSARIAL TESTS", "PASSED" if not FAILS else f"FAILED ({len(FAILS)})")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
