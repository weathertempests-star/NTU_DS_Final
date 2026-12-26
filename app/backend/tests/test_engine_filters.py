"""eligible_rows 與逐筆參考實作的比對（只用小型資料 Dataset/arxiv_small）。

參考實作不使用 posting list 或排序索引：類別直接從 payloads.jsonl 每筆的 labels 取得，
數值條件對每一列直接比較原始值，最後 AND 起來。

執行：.venv/bin/python -m pytest app/backend/tests/test_engine_filters.py -q
"""
import json
import math

import numpy as np
import pytest

from app.backend import config
from app.backend.data.store import DataStore
from app.backend.engine.filters import eligible_rows

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"
N_RANDOM = 300


@pytest.fixture(scope="module")
def store():
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE, load_vectors=False)
    yield s
    s.close()


@pytest.fixture(scope="module")
def store_missing():
    """同一份資料，但把約 5% 的 v1_ts 改成 −1（小型資料本身沒有缺值）。"""
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE, load_vectors=False)
    rng = np.random.default_rng(7)
    v = s.v1_ts.copy()
    v[rng.random(s.n) < 0.05] = -1
    v[0] = -1
    s.v1_ts = v
    s._sorted.clear()
    yield s
    s.close()


@pytest.fixture(scope="module")
def row_labels():
    """每一列的 labels（直接讀 payloads.jsonl，與 posting list 無關）。"""
    out = []
    with open(SMALL_DATA / "payloads.jsonl", "rb") as f:
        for line in f:
            out.append(json.loads(line).get("labels") or [])
    return out


@pytest.fixture(scope="module")
def label_matrix(row_labels):
    vocab = sorted({lab for labs in row_labels for lab in labs})
    idx = {lab: j for j, lab in enumerate(vocab)}
    M = np.zeros((len(row_labels), len(vocab)), dtype=bool)
    for r, labs in enumerate(row_labels):
        for lab in labs:
            M[r, idx[lab]] = True
    return vocab, idx, M


def reference_mask(store, label_matrix, conds):
    _, idx, M = label_matrix
    mask = np.ones(store.n, dtype=bool)
    for cond in conds:
        (field, spec), = cond.items()
        if field == "not":
            m = ~reference_mask(store, label_matrix, spec["and"] if "and" in spec else [spec])
        elif field == "labels":
            body = spec["match"]
            labs = [body["value"]] if "value" in body else body["any"]
            m = np.zeros(store.n, dtype=bool)
            for lab in labs:
                if lab in idx:
                    m |= M[:, idx[lab]]
        elif field in ("v1_ts", "update_date_ts"):
            v = getattr(store, field)
            m = v != -1
            for op, x in spec["range"].items():
                m &= {"gt": v > x, "gte": v >= x, "lt": v < x, "lte": v <= x}[op]
        elif field == "rows":
            m = np.zeros(store.n, dtype=bool)
            ids = [r for r in spec["match"]["any"] if 0 <= r < store.n]
            m[ids] = True
        mask &= m
    return mask


def reference(store, label_matrix, flt):
    """逐列判斷的參考實作；沒有條件時回 None。"""
    conds = flt.get("and", []) if flt else []
    return np.flatnonzero(reference_mask(store, label_matrix, conds)) if conds else None


def random_value(rng, values):
    """邊界值：多半取資料中實際存在的時間戳（剛好在邊界上），少數取範圍外、浮點或無限大。"""
    valid = values[values >= 0]
    u = rng.random()
    if u < 0.6:
        return int(valid[rng.integers(len(valid))])
    if u < 0.75:
        return float(valid[rng.integers(len(valid))]) + float(rng.choice([-0.5, 0.0, 0.5]))
    if u < 0.85:
        return int(rng.integers(int(valid.min()), int(valid.max()) + 1))
    if u < 0.95:
        return int(rng.choice([int(valid.min()) - 1, int(valid.min()), int(valid.max()),
                               int(valid.max()) + 1, 0, -1, -5, 2 ** 40]))
    return float(rng.choice([math.inf, -math.inf]))


def random_filter(rng, store, vocab):
    conds = []
    for _ in range(int(rng.integers(1, 4))):
        t = rng.choice(["labels", "labels_any", "v1_ts", "update_date_ts", "rows"],
                       p=[0.3, 0.1, 0.25, 0.25, 0.1])
        if t == "labels":
            lab = vocab[rng.integers(len(vocab))] if rng.random() < 0.9 else "zz.UNKNOWN"
            conds.append({"labels": {"match": {"value": lab}}})
        elif t == "labels_any":
            labs = [vocab[i] for i in rng.integers(len(vocab), size=int(rng.integers(1, 4)))]
            if rng.random() < 0.3:
                labs.append("zz.UNKNOWN")
            conds.append({"labels": {"match": {"any": labs}}})
        elif t == "rows":
            ids = rng.integers(-3, store.n + 3, size=int(rng.integers(0, 50))).tolist()
            ids += ids[:3]                                    # 重複值
            conds.append({"rows": {"match": {"any": ids}}})
        else:
            values = getattr(store, str(t))
            ops = [op for op in ("gt", "gte", "lt", "lte") if rng.random() < 0.45] or ["gt"]
            conds.append({str(t): {"range": {op: random_value(rng, values) for op in ops}}})
    return {"and": conds}


def negate_some(rng, flt):
    """把部分條件改成 not：單一條件或 {"and": [...]}，偶爾兩層。"""
    out = []
    for cond in flt["and"]:
        u = rng.random()
        out.append(cond if u < 0.4 else {"not": cond} if u < 0.7 else {"not": {"and": [cond, *flt["and"][:1]]}} if u < 0.9
                   else {"not": {"not": cond}})
    return {"and": out}


def check(store, label_matrix, flt):
    got = eligible_rows(store, flt)
    ref = reference(store, label_matrix, flt)
    if ref is None:
        assert got is None
        return 0
    assert got is not None and got.dtype == np.int64
    assert np.array_equal(got, ref), (flt, len(got), len(ref))
    return len(ref)


@pytest.mark.parametrize("which", ["store", "store_missing"])
def test_random_filters_match_reference(request, which, label_matrix):
    s = request.getfixturevalue(which)
    vocab = label_matrix[0]
    rng = np.random.default_rng(2026 + (which == "store_missing"))
    sizes = [check(s, label_matrix, random_filter(rng, s, vocab)) for _ in range(N_RANDOM)]
    assert sizes.count(0) >= 10                               # 有足夠的空結果
    assert sum(1 for x in sizes if x > 50_000) >= 10          # 也有大結果


@pytest.mark.parametrize("which", ["store", "store_missing"])
def test_random_negations_match_reference(request, which, label_matrix):
    s = request.getfixturevalue(which)
    rng = np.random.default_rng(77 + (which == "store_missing"))
    sizes = [check(s, label_matrix, negate_some(rng, random_filter(rng, s, label_matrix[0]))) for _ in range(N_RANDOM)]
    assert sum(1 for x in sizes if x > 50_000) >= 10 and sum(1 for x in sizes if x < 1000) >= 10


def test_not_excludes_rows(store, store_missing, label_matrix):
    cl = store.label_rows("cs.CL")
    gone = [int(r) for r in cl[:5]]
    left = eligible_rows(store, {"and": [{"labels": {"match": {"value": "cs.CL"}}}, {"not": {"rows": {"match": {"any": gone}}}}]})
    assert np.array_equal(left, cl[5:])
    everything_else = eligible_rows(store, {"not": {"rows": {"match": {"any": gone}}}})      # 只有 not 一個條件
    assert len(everything_else) == store.n - 5 and not np.isin(gone, everything_else).any()
    # 缺值不符合範圍，所以會被 not 選到
    missing = np.flatnonzero(store_missing.v1_ts == -1)
    assert np.array_equal(eligible_rows(store_missing, {"not": {"v1_ts": {"range": {"gte": 0}}}}), missing)


@pytest.mark.parametrize("field", ["v1_ts", "update_date_ts"])
def test_exact_boundaries(store, label_matrix, field):
    """在實際存在（含重複值）的時間戳上，gt/gte/lt/lte 的邊界都與參考一致。"""
    values = getattr(store, field)
    uniq, counts = np.unique(values, return_counts=True)
    picks = list(uniq[:3]) + list(uniq[-3:]) + list(uniq[np.argsort(-counts)[:5]])
    for x in picks:
        x = int(x)
        for op in ("gt", "gte", "lt", "lte"):
            check(store, label_matrix, {"and": [{field: {"range": {op: x}}}]})
        n_eq = int((values == x).sum())
        gte = len(eligible_rows(store, {"and": [{field: {"range": {"gte": x}}}]}))
        gt = len(eligible_rows(store, {"and": [{field: {"range": {"gt": x}}}]}))
        assert gte - gt == n_eq
        eq = eligible_rows(store, {"and": [{field: {"range": {"gte": x, "lte": x}}}]})
        assert len(eq) == n_eq
        assert len(eligible_rows(store, {"and": [{field: {"range": {"gt": x, "lt": x}}}]})) == 0


def test_missing_v1_never_matches(store_missing, label_matrix):
    s = store_missing
    missing = np.flatnonzero(s.v1_ts == -1)
    assert len(missing) > 0
    for spec in ({"gte": -1}, {"lte": -1}, {"gt": -10, "lt": 10}, {"lt": 2 ** 40}, {"gte": -math.inf}):
        got = eligible_rows(s, {"and": [{"v1_ts": {"range": spec}}]})
        assert not np.isin(missing, got).any()
        check(s, label_matrix, {"and": [{"v1_ts": {"range": spec}}]})
    assert len(eligible_rows(s, {"and": [{"v1_ts": {"range": {"lt": 0}}}]})) == 0


def test_empty_and_none(store, label_matrix):
    assert eligible_rows(store, None) is None
    assert eligible_rows(store, {}) is None
    assert eligible_rows(store, {"and": []}) is None
    vmax = int(store.v1_ts.max())
    for flt in ({"and": [{"labels": {"match": {"value": "zz.UNKNOWN"}}}]},
                {"and": [{"v1_ts": {"range": {"gt": vmax}}}]},
                {"and": [{"v1_ts": {"range": {"gt": 5, "lt": 3}}}]},
                {"and": [{"v1_ts": {"range": {"gt": math.inf}}}]},
                {"and": [{"rows": {"match": {"any": []}}}]},
                {"and": [{"rows": {"match": {"any": [-1, store.n]}}}]},
                {"and": [{"labels": {"match": {"value": "cs.CL"}}}, {"rows": {"match": {"any": [0]}}}]}):
        got = eligible_rows(store, flt)
        assert got is not None and len(got) == 0 and got.dtype == np.int64, flt
        check(store, label_matrix, flt)


def test_rows_and_bare_condition(store, label_matrix):
    cl = store.label_rows("cs.CL")
    pick = [int(cl[0]), int(cl[5]), 1, 2, int(cl[5])]
    got = eligible_rows(store, {"and": [{"rows": {"match": {"any": pick}}},
                                        {"labels": {"match": {"value": "cs.CL"}}}]})
    assert got.tolist() == sorted({int(cl[0]), int(cl[5])})
    bare = eligible_rows(store, {"labels": {"match": {"value": "cs.CL"}}})
    assert np.array_equal(bare, cl.astype(np.int64))
    assert eligible_rows(store, {"and": [{"rows": {"match": {"value": 3}}}]}).tolist() == [3]


@pytest.mark.parametrize("flt", [
    {"and": [{"submitter": {"match": {"value": "x"}}}]},             # 未知欄位
    {"and": [{"v1_ts": {"range": {"ne": 3}}}]},                      # 未知運算子
    {"and": [{"v1_ts": {"range": {"gt": "2014"}}}]},                 # 非數值
    {"and": [{"v1_ts": {"range": {"gt": True}}}]},
    {"and": [{"v1_ts": {"range": {"gt": float("nan")}}}]},
    {"and": [{"v1_ts": {"range": {}}}]},
    {"and": [{"v1_ts": {"match": {"value": 3}}}]},                   # 數值欄位用 match
    {"and": [{"labels": {"range": {"gt": 3}}}]},                     # 類別用 range
    {"and": [{"labels": {"match": {"except": ["cs.CL"]}}}]},
    {"and": [{"labels": {"match": {"value": 3}}}]},
    {"and": [{"rows": {"match": {"any": [1.5]}}}]},
    {"and": [{"rows": {"range": {"gt": 3}}}]},
    {"and": [{"labels": {"match": {"value": "cs.CL"}, "range": {"gt": 1}}}]},
    {"and": {"labels": {"match": {"value": "cs.CL"}}}},              # and 不是 list
    {"and": ["cs.CL"]},
    {"or": [{"labels": {"match": {"value": "cs.CL"}}}]},             # 不支援 or
    {"must": [{"labels": {"match": {"value": "cs.CL"}}}]},
    {"not": {}},                                                     # not 裡面沒有條件
    {"not": {"and": []}},
    {"not": [{"labels": {"match": {"value": "cs.CL"}}}]},            # not 要是物件
    {"and": [{"not": {"labels": {"match": {"value": 3}}}}]},
    "cs.CL",
])
def test_invalid_filters_raise(store, flt):
    with pytest.raises(ValueError):
        eligible_rows(store, flt)
