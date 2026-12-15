"""轉變詞與時期（batch2 WP-T，契約 C1）的單元測試：斷詞、選詞規則、z 分數、時期切分，
以及合併進時間軸與 /timeline/compare 的服務層（小型資料 Dataset/arxiv_small，快取寫到 tmp_path）。

執行：python -m pytest app/backend/tests/test_terms.py -q
"""
import math

import numpy as np
import pytest

from app.backend import config
from app.backend.data.store import DataStore
from app.backend.services import terms
from app.backend.services import timeline as svc

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"


@pytest.fixture(autouse=True)
def _no_openalex_db(tmp_path_factory, monkeypatch):
    """不受本機已抓的 OpenAlex 資料影響（與 test_timeline.py 相同）。"""
    from app.backend.openalex import store as oa_store
    monkeypatch.setattr(config, "DATA_CACHE_DIR", tmp_path_factory.mktemp("no_openalex"))
    oa_store.reset_cache()
    yield
    oa_store.reset_cache()


@pytest.fixture(autouse=True)
def _fresh_caches():
    svc._mem_cache.clear()
    terms.reset_cache()
    yield
    svc._mem_cache.clear()
    terms.reset_cache()


@pytest.fixture(scope="module")
def store():
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE)
    yield s
    s.close()


# ---------------------------------------------------------------- 斷詞

def test_title_terms_bigrams_within_phrase():
    got = terms.title_terms("BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding")
    assert {"bert", "pre-training", "deep bidirectional", "bidirectional transformers",
            "language understanding"} <= got
    assert "bert pre-training" not in got                  # 冒號是片語邊界
    assert "transformers language" not in got              # 中間隔著停用詞 for
    assert not any(w in got for w in ("of", "for", "deep of"))


def test_title_terms_latex_accents_and_case():
    got = terms.title_terms(r"$k$-Means Clustering with $\ell_1$-Regularization: the Sp\"arck Jones \emph{Model}")
    assert {"k-means", "k-means clustering", "sparck jones", "jones model"} <= got
    assert "model" not in got                              # 泛用詞：不單獨出現，但可在雙字詞裡
    assert not any("ell" in w or "emph" in w or "$" in w or "\\" in w for w in got)
    assert terms.title_terms("Café Société") == {"cafe", "societe", "cafe societe"}
    assert terms.title_terms("NEURAL Networks") == terms.title_terms("neural networks")


def test_title_terms_filters_digits_short_and_stopwords():
    got = terms.title_terms("SemEval-2019 Shared Task 6: word2vec and GPT-3 for 3D Explainable AI "
                            "via a Novel Approach Using Transformer-based Encoders")
    assert not any(any(ch.isdigit() for ch in w) for w in got)        # semeval-2019、word2vec、gpt-3、3d
    assert "ai" not in got and "explainable ai" in got               # 長度 ≤ 2 的單字不算，雙字詞可以
    for w in ("via", "novel", "approach", "using", "based", "method", "study", "analysis", "paper",
              "towards", "new"):
        assert w in terms.STOPWORDS and w not in got
    assert {"shared", "shared task", "transformer", "transformer encoders", "encoders"} <= got
    assert "task" not in got and not any("based" in w for w in got)  # 泛用詞；transformer-based → transformer


def test_title_terms_counts_once_per_title():
    t = terms.build_table({2000: ["Neural networks and neural networks: neural networks"] * 8 + ["other"] * 8})
    i = t.vocab.index("neural networks")
    assert t.counts[0, i] == 8                              # 每篇只算一次
    assert t.papers.tolist() == [16]


# ---------------------------------------------------------------- 選詞規則

def test_select_rule_a_no_unigram_with_its_bigram():
    z = {"neural networks": 9.0, "neural": 8.0, "networks": 7.5, "deep": 5.0, "translation": 4.0}
    assert terms.select_terms(z, 3) == ["neural networks", "deep", "translation"]
    z2 = {"neural": 9.0, "neural networks": 8.0, "deep": 5.0, "translation": 4.0}
    got = terms.select_terms(z2, 3)
    assert got == ["neural", "deep", "translation"]
    assert not any("neural" in w and w != "neural" for w in got)


def test_select_rule_a_shared_word_and_plural():
    z = {"language models": 9.0, "language model": 8.0, "transformer": 7.0, "transformers": 6.5,
         "pre-trained language": 6.0, "bert": 5.0}
    assert terms.select_terms(z, 3) == ["language models", "transformer", "bert"]


def test_select_rule_b_merge_two_unigrams():
    z = {"neural": 9.0, "networks": 8.0, "neural networks": 0.5, "deep": 4.0}
    assert terms.select_terms(z, 3) == ["neural networks", "deep"]
    # 雙字詞依出現順序（networks neural 不存在時，neural networks 仍可由後選的 neural 合成）
    z2 = {"networks": 9.0, "neural": 8.0, "neural networks": 3.0, "deep": 4.0}
    assert terms.select_terms(z2, 3) == ["neural networks", "deep"]
    # 雙字詞在另一邊（z ≤ 0）時不合併
    z3 = {"neural": 9.0, "networks": 8.0, "neural networks": -2.0, "deep": 4.0}
    assert terms.select_terms(z3, 3) == ["neural", "networks", "deep"]
    # down 邊：同一邊 = z < 0
    z4 = {"recurrent": -9.0, "neural": -8.0, "recurrent neural": -1.0, "attention": 6.0}
    assert terms.select_terms(z4, 3, side=-1) == ["recurrent neural"]
    assert terms.select_terms(z4, 3, side=1) == ["attention"]


def test_select_rule_c_deterministic():
    z = {"beta": 5.0, "alpha": 5.0, "gamma": 5.0, "delta": 5.0, "eps": 1.0}
    want = ["alpha", "beta", "delta"]                      # 同分依字母序
    assert terms.select_terms(z, 3) == want
    assert terms.select_terms(dict(reversed(list(z.items()))), 3) == want
    assert all(terms.select_terms(z, 3) == want for _ in range(5))


def test_select_rule_d_no_digits_and_threshold():
    z = {"semeval-2019": 20.0, "word2vec": 15.0, "bert": 5.0, "noise": 1.0, "nan": float("nan")}
    assert terms.select_terms(z, 3) == ["bert"]           # 含數字的詞、|z| < Z_MIN、nan 都不選
    assert terms.select_terms({"a b": -3.0}, 3, side=1) == []
    assert terms.select_terms({}, 3) == []
    assert terms.select_terms({f"w{i}x": 9.0 for i in range(7)}, 3) == []
    assert len(terms.select_terms({f"w{c}x": 9.0 for c in "abcdefg"}, 5)) == 5


# ---------------------------------------------------------------- z 分數

def naive_z(c1, c2, n1, n2, a, a0):
    d = math.log((c2 + a) / (n2 + a0 - c2 - a)) - math.log((c1 + a) / (n1 + a0 - c1 - a))
    return d / math.sqrt(1 / (c2 + a) + 1 / (c1 + a))


def test_z_scores_match_formula_and_min_count():
    titles = {2000: ["parsing grammars"] * 30 + ["neural parsing"] * 6 + ["rare word"] * 3 + ["tiny"] * 2,
              2001: ["neural networks"] * 36 + ["parsing grammars"] * 6 + ["rare word"] * 2 + ["tiny"] * 3,
              2002: ["rare word"] * 5}
    t = terms.build_table(titles)
    assert "tiny" not in t.vocab and "rare word" in t.vocab   # 全部合計 5 次 < 8 → 剪掉；rare word 10 次留著
    # 總詞次含被剪掉的詞；word、networks 是泛用詞，不單獨算
    assert t.totals.tolist() == [3 * 30 + 3 * 6 + 2 * 3 + 2, 2 * 36 + 3 * 6 + 2 * 2 + 3, 2 * 5]
    s1, s2 = np.array([True, False, False]), np.array([False, True, False])
    z = terms.z_scores(t, s1, s2)
    assert "rare word" not in z and "rare" not in z            # 這兩年合計 5 次 < MIN_COUNT
    bg_total = float(t.totals.sum())
    for w in ("neural", "parsing", "grammars", "neural networks", "parsing grammars"):
        i = t.vocab.index(w)
        c1, c2 = t.counts[0, i], t.counts[1, i]
        a = terms.ALPHA0 * t.counts[:, i].sum() / bg_total     # prior = 全部標題的詞頻
        assert z[w] == pytest.approx(naive_z(c1, c2, t.totals[0], t.totals[1], a, terms.ALPHA0), rel=1e-9)
    assert z["neural networks"] > terms.Z_MIN and z["parsing grammars"] < -terms.Z_MIN
    st = terms.shift_terms(t, s1, s2, 3)
    assert st["up"] in (["neural"], ["neural networks"])       # 共用單字 → 只列一個
    assert st["down"] == ["parsing grammars"]                  # parsing、grammars 合成雙字詞（規則 b）


def test_merge_requires_share_when_counts_given():
    z = {"adversarial": 9.0, "deep": 8.0, "adversarial deep": 3.0, "graph": 5.0}
    assert terms.select_terms(z, 3) == ["adversarial deep", "graph"]       # 沒給次數：只看 z
    few = {"adversarial": 400, "deep": 900, "adversarial deep": 30, "graph": 200}
    assert terms.select_terms(z, 3, counts=few) == ["adversarial", "deep", "graph"]
    many = {"adversarial": 400, "deep": 900, "adversarial deep": 250, "graph": 200}
    assert terms.select_terms(z, 3, counts=many) == ["adversarial deep", "graph"]


# ---------------------------------------------------------------- 時期

def Y(year, ratio=None, p=0.001, level=None, incomplete=False):
    shift = None if ratio is None else {"ratio": ratio, "p": p, "level": level or svc.shift_level({"ratio": ratio, "p": p})}
    return {"year": year, "count": 100, "shift": shift, "incomplete": incomplete}


def test_shift_level():
    assert svc.shift_level(None) is None
    assert svc.shift_level({"ratio": 3.0, "p": 0.01}) == "major"
    assert svc.shift_level({"ratio": 3.5, "p": 0.02}) == "moderate"
    assert svc.shift_level({"ratio": 1.5, "p": 0.05}) == "moderate"
    assert svc.shift_level({"ratio": 1.49, "p": 0.001}) == "stable"
    assert svc.shift_level({"ratio": 2.0, "p": 0.06}) == "stable"
    assert svc.shift_level({"ratio": None, "p": 0.5}) == "stable"


def test_era_bounds_top3_sorted_and_min_length():
    ys = [Y(1994)] + [Y(y, 1.2) for y in range(1995, 2015)] + [
        Y(2015, 4.8), Y(2016, 2.6), Y(2017, 1.9), Y(2018, 1.8), Y(2019, 4.4), Y(2020, 4.7), Y(2021, 3.06),
        Y(2022, 9.9, incomplete=True)]
    # 前 3 名 = 2015、2020、2019（2022 incomplete 不算、2021 排第 4）；2020 與 2019 相鄰 → 保留 2019
    assert terms.era_bounds(ys) == [2015, 2019]


def test_era_bounds_edges():
    assert terms.era_bounds([]) == []
    assert terms.era_bounds([Y(2000), Y(2001, 1.2), Y(2002, 1.1)]) == []           # 沒有 major
    assert terms.era_bounds([Y(2000), Y(2001, 5.0), Y(2002, 1.1), Y(2003, 1.1)]) == []   # 第一期只有 1 年
    assert terms.era_bounds([Y(2000), Y(2001, 1.1), Y(2002, 5.0), Y(2003, 1.1)]) == [2002]
    assert terms.era_bounds([Y(2000), Y(2001, 1.1), Y(2002, 1.1), Y(2003, 5.0)]) == []   # 最後一期只有 1 年
    # 第一個分界因第一期太短被丟掉後，下一個分界仍以第一年為起點判斷
    assert terms.era_bounds([Y(2000), Y(2001, 6.0), Y(2002, 5.0), Y(2003, 1.0), Y(2004, 1.0)]) == [2002]
    # p 不夠小的 major 候選不算；level 以 shift.level 為準
    assert terms.era_bounds([Y(2000), Y(2001), Y(2002, 5.0, p=0.02), Y(2003, 1.0)]) == []
    # 超過 3 個候選只取 ratio 前 3
    ys = [Y(2000)] + [Y(y, r) for y, r in zip(range(2001, 2012), [1, 1, 5, 1, 6, 1, 7, 1, 4, 1, 1])]
    assert terms.era_bounds(ys) == [2003, 2005, 2007]


def test_eras_cover_all_years_with_labels():
    titles = {2000: ["grammar parsing"] * 30, 2001: ["grammar parsing"] * 30,
              2002: ["deep transformers"] * 30, 2003: ["deep transformers"] * 30, 2005: ["deep transformers"] * 5}
    t = terms.build_table(titles)
    out = terms.eras(t, [2002])
    assert [(e["from"], e["to"], e["count"]) for e in out] == [(2000, 2001, 60), (2002, 2005, 65)]
    assert out[0]["vs_prev"] is None
    # 單字與雙字詞同分時先選到單字，另一個單字再依規則 (b) 合成雙字詞
    assert out[0]["label"] == ["grammar parsing"] and out[1]["label"] == ["deep transformers"]
    assert out[1]["vs_prev"] == {"down": ["grammar parsing"], "up": ["deep transformers"]}
    single = terms.eras(t, [])
    assert single == [{"from": 2000, "to": 2005, "count": 125, "label": [], "vs_prev": None}]
    assert terms.eras(terms.build_table({}), []) == []


# ---------------------------------------------------------------- 合併進時間軸（小型資料）

def test_timeline_has_level_terms_eras(store, tmp_path):
    out = svc.timeline("category", "hep-ph", store=store, cache_dir=tmp_path, n_perm=100)
    shifted = [y for y in out["years"] if y["shift"]]
    assert shifted
    for y in shifted:
        s = y["shift"]
        assert s["level"] == svc.shift_level(s)
        assert set(s["terms"]) == {"down", "up"}
        for side in ("down", "up"):
            assert len(s["terms"][side]) <= terms.YEAR_K
            assert not any(any(ch.isdigit() for ch in w) for w in s["terms"][side])
        assert not set(s["terms"]["down"]) & set(s["terms"]["up"])
    assert any(y["shift"]["terms"]["up"] for y in shifted)            # hep-ph 每年數千篇，一定有詞
    years = [y["year"] for y in out["years"]]
    assert out["eras"][0]["from"] == years[0] and out["eras"][-1]["to"] == years[-1]
    assert sum(e["count"] for e in out["eras"]) == out["entity"]["dated"]
    assert list(tmp_path.glob("terms_category_hep-ph_*.json"))


def test_timeline_terms_cache(store, tmp_path, monkeypatch):
    a = svc.timeline("category", "hep-ph", store=store, cache_dir=tmp_path, n_perm=100)
    files = list(tmp_path.glob("terms_category_hep-ph_*.json"))
    assert len(files) == 1
    # 第二次（記憶體快取被清掉）讀磁碟快取：不重算詞頻表
    svc._mem_cache.clear()
    terms.reset_cache()
    monkeypatch.setattr(terms, "build_table", lambda *a, **k: pytest.fail("should read terms cache"))
    b = svc.timeline("category", "hep-ph", store=store, cache_dir=tmp_path, n_perm=100)
    assert b["years"] == a["years"] and b["eras"] == a["eras"]
    monkeypatch.undo()
    # 停用詞改變 → 簽章不同 → 重算並覆寫同一個檔
    terms.reset_cache()
    monkeypatch.setattr(terms, "STOPWORDS", terms.STOPWORDS | {"lhc"})
    c = svc.timeline("category", "hep-ph", store=store, cache_dir=tmp_path, n_perm=100)
    assert len(list(tmp_path.glob("terms_category_hep-ph_*.json"))) == 1
    assert not any("lhc" in w for y in c["years"] if y["shift"] for side in ("down", "up")
                   for w in y["shift"]["terms"][side])
    # 壞掉的快取檔 → 重算，不丟例外
    monkeypatch.undo()
    files[0].write_text("{not json", encoding="utf-8")
    terms.reset_cache()
    svc._mem_cache.clear()
    d = svc.timeline("category", "hep-ph", store=store, cache_dir=tmp_path, n_perm=100)
    assert d["years"] == a["years"] and d["eras"] == a["eras"]
    # 回傳的是深拷貝：改回應不污染快取
    d["years"][1]["shift"]["terms"]["up"].append("x")
    d["eras"][0]["label"].append("x")
    e = svc.timeline("category", "hep-ph", store=store, cache_dir=tmp_path, n_perm=100)
    assert e["years"] == a["years"] and e["eras"] == a["eras"]


def test_timeline_eras_follow_major_years(store, tmp_path, monkeypatch):
    """把門檻調低讓小型資料出現 major 年份：時期依分界切開。"""
    monkeypatch.setattr(svc, "MAJOR_RATIO", 1.0)
    monkeypatch.setattr(svc, "MAJOR_P", 1.0)
    out = svc.timeline("category", "hep-ph", store=store, cache_dir=tmp_path, n_perm=100)
    majors = [y["year"] for y in out["years"] if y["shift"] and y["shift"]["level"] == "major"]
    assert majors == [2008, 2009, 2010]
    bounds = terms.era_bounds(out["years"])
    assert [e["from"] for e in out["eras"]][1:] == bounds and len(bounds) == 1
    assert out["eras"][1]["vs_prev"] is not None and len(out["eras"][1]["label"]) <= terms.ERA_LABEL_K


# ---------------------------------------------------------------- /timeline/compare（服務層）

def test_compare(store):
    out = svc.compare("category", "hep-ph", 2007, 2008, 2009, 2010, store=store)
    rows, _ = svc.entity_rows(store, "category", "hep-ph")
    by = svc._rows_by_year(store, rows)
    assert out["a"] == {"from": 2007, "to": 2008, "count": len(by[2007]) + len(by[2008])}
    assert out["b"] == {"from": 2009, "to": 2010, "count": len(by[2009]) + len(by[2010])}
    assert 0 < len(out["terms"]["up"]) <= terms.COMPARE_K and 0 < len(out["terms"]["down"]) <= terms.COMPARE_K
    assert out == svc.compare("category", "hep-ph", 2007, 2008, 2009, 2010, store=store)


def test_compare_errors(store):
    with pytest.raises(ValueError):
        svc.compare("category", "hep-ph", 2007, 2009, 2009, 2010, store=store)      # a_to ≥ b_from
    with pytest.raises(ValueError):
        svc.compare("category", "hep-ph", 2008, 2007, 2009, 2010, store=store)      # from > to
    with pytest.raises(ValueError):
        svc.compare("category", "cs.CL", 2007, 2007, 2011, 2012, store=store)      # b 段 0 篇
    with pytest.raises(svc.EntityNotFound):
        svc.compare("category", "no.such", 2007, 2008, 2009, 2010, store=store)
    with pytest.raises(ValueError):
        svc.compare("galaxy", "hep-ph", 2007, 2008, 2009, 2010, store=store)


# ---------------------------------------------------------------- 標題＋摘要模式（text="title_abstract"）

TA_CAT = "nucl-ex"          # 小型資料約 2,600 篇：可在請求中現算


def test_text_terms_abstract_only_and_stopwords():
    t, a = terms.text_terms("Neural Machine Translation",
                            r"We show that \emph{attention} mechanisms outperform baselines in neural machine translation.")
    assert t == terms.title_terms("Neural Machine Translation")
    assert "attention" in a and "attention mechanisms" in a
    assert not (a & t)                                         # 標題已有的詞不重複計
    assert not any(w in a for w in ("show", "baselines", "outperform"))   # 摘要停用詞
    assert terms.text_terms("Neural Machine Translation", None) == (t, set())


def _docs():
    """2019 與 2020 的標題詞頻相同；fine-tuning 只在 2020 的摘要出現。"""
    def year(n_ft):
        docs = []
        for i in range(40):
            title = "Pre-trained language models" if i % 2 else "Machine translation with transformers"
            ab = "We study fine-tuning of encoders." if i < n_ft else "We study encoders."
            docs.append((title, ab))
        docs.append(("Fine-tuning pre-trained models", ""))         # 讓 fine-tuning 進標題詞彙（錨）
        docs.append(("Fine-tuning language models", ""))
        docs.append(("Fine-tuning encoders", ""))
        docs.append(("Fine-tuning transformers", ""))
        return docs
    return {2019: year(0), 2020: year(30)}


def test_field_table_anchored_vocab_and_title_view():
    docs = _docs()
    docs[2020].append(("Machine translation with transformers", "zebra zebra zebra"))
    ft = terms.build_field_table(docs)
    plain = terms.build_table({y: [t for t, _ in d] for y, d in docs.items()})
    assert ft.vocab == plain.vocab and "zebra" not in ft.vocab          # 只出現在摘要的詞不進詞彙
    tv = ft.title_view()
    assert np.array_equal(tv.counts, plain.counts) and np.array_equal(tv.totals, plain.totals)
    assert np.allclose(tv.prior, plain.prior)
    s1, s2 = ft.year_mask(2019, 2019), ft.year_mask(2020, 2020)
    assert terms.shift_terms(tv, s1, s2, 5) == terms.shift_terms(plain, s1, s2, 5)
    w0 = terms.build_field_table(docs, weight=0.0)                      # 權重 0 = 標題模式
    assert terms.shift_terms(w0, s1, s2, 5) == terms.shift_terms(plain, s1, s2, 5)


def test_field_table_abstract_signal_moves_term_up():
    docs = _docs()
    ft = terms.build_field_table(docs)
    s1, s2 = ft.year_mask(2019, 2019), ft.year_mask(2020, 2020)
    ta = terms.shift_terms(ft, s1, s2, 3)
    tt = terms.shift_terms(ft.title_view(), s1, s2, 3)
    assert "fine-tuning" in ta["up"] and "fine-tuning" not in tt["up"]
    assert "fine-tuning" in terms._new_terms(ta, tt)


def test_field_table_pool_and_npz_roundtrip(tmp_path):
    import multiprocessing as mp
    docs = _docs()
    a = terms.build_field_table(docs, chunk=7)
    with mp.Pool(2) as pool:
        b = terms.build_field_table(docs, pool=pool, chunk=7)
    assert np.array_equal(a.counts_abs, b.counts_abs) and np.array_equal(a.totals_abs, b.totals_abs)
    p = tmp_path / "t.npz"
    terms.save_field_table(p, a, "sig1")
    c = terms.load_field_table(p, "sig1")
    assert c.vocab == a.vocab and np.array_equal(c.counts, a.counts) and np.array_equal(c.prior, a.prior)
    assert terms.load_field_table(p, "other") is None
    assert terms.load_field_table(tmp_path / "missing.npz") is None


def test_title_mode_params_unchanged(store):
    """標題模式的參數鍵與簽章不可變（timeline 快取與 /llm/shift 離線快取都靠它）。"""
    assert set(terms._params()) == {"v", "alpha0", "min_count", "z_min", "merge_share", "year_k", "era_label_k",
                                    "era_vs_k", "max_bounds", "min_era_years", "stop"}
    rows, _ = svc.entity_rows(store, "category", TA_CAT)
    by = svc._rows_by_year(store, rows)
    assert terms.data_signature(store, by) == terms.data_signature(store, by, text="title")
    assert terms.data_signature(store, by, text="title_abstract") != terms.data_signature(store, by)
    with pytest.raises(ValueError):
        terms._params("abstract")


def test_timeline_title_abstract(store, tmp_path, monkeypatch):
    plain = svc.timeline("category", TA_CAT, store=store, cache_dir=tmp_path, n_perm=100)
    assert plain["entity"]["text"] == "title" and plain["entity"]["abstract_status"] is None
    for y in plain["years"]:
        if y["shift"]:
            assert "terms_title" not in y["shift"] and "abstract_terms" not in y["shift"]
    out = svc.timeline("category", TA_CAT, store=store, cache_dir=tmp_path, n_perm=100, text="title_abstract")
    ent = out["entity"]
    assert ent["text"] == ent["text_requested"] == "title_abstract" and ent["abstract_status"] == "ready"
    assert [y["count"] for y in out["years"]] == [y["count"] for y in plain["years"]]
    for y, p in zip(out["years"], plain["years"]):
        if y["shift"]:
            assert y["shift"]["terms_title"] == p["shift"]["terms"]          # 給 /llm/shift 的詞不變
            assert y["shift"]["ratio"] == p["shift"]["ratio"]                # 轉向強度仍來自標題向量
            new = [w for s in ("down", "up") for w in y["shift"]["terms"][s] if w not in p["shift"]["terms"][s]]
            assert sorted(set(new)) == sorted(y["shift"]["abstract_terms"])
    assert [(e["from"], e["to"]) for e in out["eras"]] == [(e["from"], e["to"]) for e in plain["eras"]]
    assert all("abstract_terms" in e for e in out["eras"])
    assert list(tmp_path.glob(f"termtable_ta_category_{TA_CAT}_*.npz"))
    assert list(tmp_path.glob(f"terms_ta_category_{TA_CAT}_*.json"))
    assert len(list(tmp_path.glob(f"terms_category_{TA_CAT}_*.json"))) == 1   # 標題模式的檔案不受影響

    # 第二次：行程內快取清掉後讀磁碟，不重建
    svc._mem_cache.clear()
    terms.reset_cache()
    monkeypatch.setattr(terms, "build_field_table", lambda *a, **k: pytest.fail("rebuilt"))
    again = svc.timeline("category", TA_CAT, store=store, cache_dir=tmp_path, n_perm=100, text="title_abstract")
    assert again["years"] == out["years"] and again["eras"] == out["eras"]


def test_timeline_title_abstract_fallback_when_missing(store, tmp_path, monkeypatch):
    monkeypatch.setattr(terms, "ABSTRACT_LIVE_MAX", 0)
    plain = svc.timeline("category", TA_CAT, store=store, cache_dir=tmp_path, n_perm=100)
    out = svc.timeline("category", TA_CAT, store=store, cache_dir=tmp_path, n_perm=100, text="title_abstract")
    assert out["entity"]["text"] == "title" and out["entity"]["text_requested"] == "title_abstract"
    assert out["entity"]["abstract_status"] == "missing"
    assert out["years"] == plain["years"] and out["eras"] == plain["eras"]
    with pytest.raises(terms.AbstractTableMissing):
        svc.compare("category", TA_CAT, 2007, 2008, 2009, 2010, store=store, text="title_abstract",
                    cache_dir=tmp_path)


def test_compare_title_abstract(store, tmp_path):
    plain = svc.compare("category", TA_CAT, 2007, 2008, 2009, 2010, store=store)
    assert set(plain) == {"a", "b", "terms"}
    out = svc.compare("category", TA_CAT, 2007, 2008, 2009, 2010, store=store, text="title_abstract",
                      cache_dir=tmp_path)
    assert out["terms_title"] == plain["terms"] and out["text"] == "title_abstract"
    assert out["abstract_terms"] == terms._new_terms(out["terms"], plain["terms"])
    assert out["a"] == plain["a"] and out["b"] == plain["b"]


def test_build_abstract_terms_script(store, tmp_path):
    from app.backend.scripts import build_abstract_terms as script
    assert script.main(["--data", str(SMALL_DATA), "--cache", str(SMALL_CACHE), "--categories", TA_CAT,
                        "--out", str(tmp_path), "--workers", "1"]) == 0
    files = list(tmp_path.glob(f"termtable_ta_category_{TA_CAT}_*.npz"))
    assert len(files) == 1
    assert script.build_one(store, TA_CAT, tmp_path, workers=1) == "skip"       # 簽章相符就跳過
    # 服務直接讀腳本寫的檔，不現算
    import app.backend.services.terms as t
    orig = t.build_field_table
    try:
        t.build_field_table = lambda *a, **k: pytest.fail("rebuilt")
        out = svc.timeline("category", TA_CAT, store=store, cache_dir=tmp_path, n_perm=100, text="title_abstract")
    finally:
        t.build_field_table = orig
    assert out["entity"]["abstract_status"] == "ready"
