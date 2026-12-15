"""標題詞索引（engine/lexical.py）：CSR 正確性、拼錯容錯、前綴補全、filter 限制。

索引建在 tmp_path，只用小型資料的前 LIMIT 篇（不依賴本機已建好的索引）。
執行：python -m pytest app/backend/tests/test_lexical.py -q
"""
import json

import numpy as np
import pytest

from app.backend import config
from app.backend.data.store import DataStore
from app.backend.engine import lexical as lx

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"
LIMIT = 20_000

pytestmark = pytest.mark.skipif(not (SMALL_CACHE / "v1_ts.npy").exists() or
                                not (SMALL_DATA / "payloads.jsonl").exists(),
                                reason="需要 Dataset/arxiv_small 與 app/data_cache_small")


@pytest.fixture(scope="module")
def store():
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE, load_vectors=False)
    yield s
    s.close()


@pytest.fixture(scope="module")
def index(store, tmp_path_factory):
    d = tmp_path_factory.mktemp("title_index")
    lx.build_title_index(store, d, limit=LIMIT, log=None)
    return lx.TitleIndex(d)


@pytest.fixture(scope="module")
def titles(store):
    return [store.payload(r).get("title") for r in range(LIMIT)]


# ---------------------------------------------------------------- 斷詞與編輯距離

def test_tokenize_and_stem():
    assert lx.tokenize("Graph Neural Networks for the $k$-Means Problem") == \
        ["graph", "neural", "network", "mean", "problem"]          # 單一字母（k）不收
    assert lx.stem("studies") == "study" and lx.stem("analysis") == "analysis" and lx.stem("process") == "process"
    assert lx.tokenize("the of and") == []


@pytest.mark.parametrize("a,b,d", [("network", "network", 0), ("netwrok", "network", 1),
                                   ("trasformer", "transformer", 1), ("atention", "attention", 1),
                                   ("kitten", "sitting", 3)])
def test_edit_distance(a, b, d):
    assert lx.edit_distance(a, b, 3) == d
    if d > 0:                                          # 超過 limit 時提早結束，只保證 > limit
        assert lx.edit_distance(a, b, d - 1) > d - 1


# ---------------------------------------------------------------- 索引內容

def test_postings_match_brute_force(index, titles):
    """隨機抽詞：posting list = 標題斷詞後含有該詞的 rows（遞增、不重複）。"""
    toks = [set(lx.tokenize(t)) for t in titles]
    rng = np.random.default_rng(0)
    for wid in rng.choice(len(index.words), 40, replace=False):
        w = index.words[wid]
        expect = [r for r, ts in enumerate(toks) if w in ts]
        got = index.postings(wid).tolist()
        assert got == expect, w
    assert index.meta["n"] == LIMIT
    assert int(index.lens[5]) == min(len(toks[5]), 255)


def test_vocab_sorted_and_trigram_csr(index):
    assert index.words == sorted(index.words)
    assert len(index.tri_indptr) == lx.N_TRI + 1 and index.tri_indptr[-1] == len(index.tri_words)
    w = "network"
    wid = index.word_id(w)
    assert wid is not None
    for c in np.unique(lx.trigrams(w)):
        assert wid in index.tri_words[index.tri_indptr[c]:index.tri_indptr[c + 1]]


# ---------------------------------------------------------------- 模糊展開

def test_typo_is_corrected(index):
    tm = index.expand("netwrok")                      # 相鄰對調
    assert tm.correction == "network" and tm.head == "network"
    assert ("network", 1.0) in [(w, s) for w, s, _ in tm.variants]


def test_common_word_is_not_expanded(index):
    tm = index.expand("network")
    assert tm.correction is None and [w for w, _, _ in tm.variants] == ["network"]


def test_rare_correct_word_is_kept(index):
    """罕見但正確的詞：只有常見得多的變體才會被當成更正。"""
    rare = next(w for w in index.words if len(w) >= 6 and w.isalpha() and 1 <= index.df[index.word_id(w)] <= 3)
    tm = index.expand(rare)
    assert rare in [w for w, _, _ in tm.variants]
    if tm.correction:
        assert index.df[index.word_id(tm.correction)] >= lx.DOMINANT * index.df[index.word_id(rare)]


def test_prefix_completion_for_last_token(index):
    terms = index.analyze("neural netw")
    last = terms[-1]
    assert last.prefix and "network" in [w for w, _, _ in last.variants] and last.correction is None
    # 最後一個字後面有空白 → 不是打字中，不做前綴補全
    assert not index.analyze("neural netw ")[-1].prefix


# ---------------------------------------------------------------- 搜尋

def test_exact_title_ranks_itself_first(index, titles):
    rng = np.random.default_rng(1)
    hits = 0
    for r in rng.choice(LIMIT, 20, replace=False):
        if len(set(lx.tokenize(titles[r]))) < 4:
            continue
        res = index.search(titles[r], top=10)
        assert len(res.rows) and res.rows.dtype == np.int64
        hits += int(r in res.rows[:3].tolist())
    assert hits >= 10


def test_search_with_typos_finds_the_paper(index, titles):
    r = next(i for i, t in enumerate(titles) if "network" in lx.tokenize(t) and len(lx.tokenize(t)) >= 4)
    toks = lx.tokenize(titles[r])
    query = " ".join(("netwrok" if t == "network" else t) for t in toks)
    res = index.search(query, top=5)
    assert r in res.rows.tolist()
    assert {"from": "netwrok", "to": "network"} in [{"from": t.token, "to": t.correction}
                                                     for t in res.terms if t.correction]


def test_search_respects_eligible_rows(index):
    elig = np.arange(0, LIMIT, 7, dtype=np.int64)
    res = index.search("neural network learning", elig, top=50)
    assert len(res.rows) > 0 and set(res.rows.tolist()) <= set(elig.tolist())
    assert np.all(np.diff(res.scores) <= 1e-6)                 # 分數降冪
    full = index.search("neural network learning", None, top=LIMIT)
    assert res.matched == len(set(full.rows.tolist()) & set(elig.tolist()))


def test_empty_and_stopword_queries(index):
    for q in ["", "the of and", "!!!"]:
        res = index.search(q)
        assert len(res.rows) == 0 and res.matched == 0


def test_missing_index_raises(tmp_path):
    with pytest.raises(lx.SearchIndexMissing):
        lx.TitleIndex(tmp_path)
    (tmp_path / "title_meta.json").write_text(json.dumps({"version": lx.INDEX_VERSION, "n": 5}))
    with pytest.raises(lx.SearchIndexMissing):
        lx.TitleIndex(tmp_path, n_expected=6)


def test_prior_breaks_ties(index):
    """同分的標題依先驗排序；prior_w = 0 時與沒給先驗相同。"""
    base = index.search("model", top=50)
    tied = base.rows[base.scores == base.scores[0]]
    assert len(tied) >= 2, "需要同分的標題"
    prior = np.zeros(len(index.lens), dtype=np.float32)
    prior[tied[-1]] = 1.0
    out = index.search("model", top=50, prior=prior, prior_w=0.3)
    assert out.rows[0] == tied[-1]
    same = index.search("model", top=50, prior=prior, prior_w=0.0)
    assert same.rows.tolist() == base.rows.tolist()
