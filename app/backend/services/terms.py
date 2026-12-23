"""轉變詞與時期（batch2 WP-T，契約 C1）：用標題關鍵詞描述「從什麼轉到什麼」。

詞的計算（title_terms）：
  標題去 LaTeX（數學式保留內容、指令去掉）、去重音、轉小寫，依標點切成片語；X-based 視為 X。
  單字 = 非停用詞、不在 GENERIC_UNIGRAMS、不含數字、長度 ≥ 3；
  雙字詞 = 同一片語內相鄰、兩個都非停用詞且不含數字（泛用詞可以出現在雙字詞裡，例如 neural networks）。
  每篇標題同一個詞只算一次（文件頻率）。

兩組論文的比較（z_scores，Monroe et al., 2008：log-odds + informative Dirichlet prior）：
  α_w = α₀ · f_w / Σf，f = 該實體全部標題的詞頻，α₀ = ALPHA0
  δ_w = log((y2_w + α_w) / (n2 + α₀ − y2_w − α_w)) − log((y1_w + α_w) / (n1 + α₀ − y1_w − α_w))
  z_w = δ_w / sqrt(1/(y2_w + α_w) + 1/(y1_w + α_w))
  y = 詞在該組出現的篇數，n = 該組所有詞次的總和。z > 0 = 第二組（較新）較突出。
  兩組合計 < MIN_COUNT 次的詞不選；|z| < Z_MIN 的詞不選（所以每邊可能 0 個）。

選詞（select_terms）：依 |z| 由大到小，
  (a) 與已選詞共用單字（含單複數，例如 network／networks）的詞跳過，所以不會同時回傳單字和包含它的雙字詞；
  (b) 兩個入選單字合起來是同一邊 z > 0 的雙字詞時，改回傳該雙字詞（neural + networks → neural networks）；
      有給各詞篇數時，另要求雙字詞至少佔較少那個單字的 MERGE_SHARE；
  (c) 同分依詞的字母序，結果固定不變；(d) 不回傳含數字的詞。

時期（era_bounds、eras）：候選分界 = level 為 major 且不是 incomplete 的年份，依 ratio 取前 MAX_BOUNDS 個，
  依年份排序後丟掉會讓任一時期少於 MIN_ERA_YEARS 年的分界（保留較早的）。
  label = 該時期相對其他年份最突出的詞；vs_prev = 相對前一時期的 ↓／↑。

標題＋摘要模式（text = "title_abstract"，選用；預設仍是標題）：
  詞彙以標題為錨（標題裡合計 ≥ MIN_COUNT 次的詞才算），每篇論文的詞若在標題出現計 1，只在摘要出現計
  ABSTRACT_WEIGHT（0.5）；摘要另濾 ABSTRACT_STOPWORDS（show、baselines、accuracy…）。之後的 z 分數與選詞規則
  完全相同（加權後的 z 是排序用分數，不是嚴格的統計量）。只改「用詞」：轉向強度、程度與時期分界仍依標題向量。
  詞表 FieldTable 存在 `<cache>/timeline/termtable_ta_<type>_<id>_<hash>.npz`（scripts/build_abstract_terms.py
  預先建立；篇數 ≤ ABSTRACT_LIVE_MAX 的類別也可在請求中現算），結果存在 `terms_ta_*.json`。標題模式的參數、
  簽章與快取檔完全不變，/llm/shift 的離線快取不受影響。

快取：逐年轉變詞與時期另存 `<cache>/timeline/terms_<type>_<id>_<hash>.json`（鍵含資料簽章、參數、
  停用詞與 TERMS_VERSION），不動 timeline.py 的 CACHE_VERSION。詞頻表（讀標題最花時間）另有行程內 LRU，
  給 /timeline/compare 重複使用。
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import threading
import unicodedata
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np

TERMS_VERSION = 1          # 詞的計算或選詞規則改變時加一，舊快取自動失效
ALPHA0 = 10.0              # informative Dirichlet prior 的總量 α₀
MIN_COUNT = 8              # 兩組合計次數少於此值的詞不選
Z_MIN = 1.96               # |z| 小於此值的詞不選（約雙尾 5%）
MERGE_SHARE = 0.5          # 規則 (b)：雙字詞次數至少是兩個單字中較少者的這個比例才合併
YEAR_K = 3                 # 逐年 terms 每邊最多幾個
COMPARE_K = 5              # /timeline/compare 每邊最多幾個
ERA_LABEL_K = 2            # 時期 label 最多幾個
ERA_VS_K = 2               # 時期 vs_prev 每邊最多幾個
MAX_BOUNDS = 3             # 時期分界最多幾個（取 ratio 最大的）
MIN_ERA_YEARS = 2          # 每個時期至少幾年
COMPARE_MIN_PAPERS = 20    # 兩段比較時每段至少幾篇
# 作者一年只有幾篇到幾十篇，用類別的門檻幾乎選不出詞；門檻降低，但 |z| 的標準不變
AUTHOR_MIN_COUNT = 4       # 作者時間軸：兩組合計次數少於此值的詞不選
AUTHOR_COMPARE_MIN_PAPERS = 10
TABLE_CACHE_MAX = 6        # 行程內最多保留幾個實體的詞頻表

# 英文虛詞
_FUNCTION_WORDS = """
a about above across after again against all almost along also although among amongst an and another any
are around as at be because been before being below between beyond both but by can cannot could did do does
doing done down during each either else even ever every few for from further get gets given gives giving
had has have having her here hers him his how however if in into is it its itself just less like many may
might more most much must near neither no nor not of off on once only onto or other others otherwise our
ours out over own per rather same several shall she should since so some such than that the their theirs
them themselves then there therefore these they this those though through throughout thus to too under
unless until up upon us very via was we were what whatever when where whereas whether which while who whom
whose why will with within without would yet you your
one two three four five six seven eight nine ten first second third
""".split()

# 研究標題常用、不帶主題的詞（含契約列出的 approach、method、study、analysis、paper、using、based、via、
# towards、new、novel）；單複數與動詞變化一併列出。
_RESEARCH_WORDS = """
approach approaches method methods methodology study studies analysis analyses paper papers using use used
uses based towards toward new novel improved improving improve improves improvement improvements
efficient effective efficiently effectively better simple simpler general several various different
case cases note notes remarks remark comment comments review overview introduction tutorial survey
report results result problem problems issue issues aspects application applications applied technique
techniques framework frameworks scheme schemes perspective perspectives role investigation investigating
evaluating proposed proposal propose proposing revisited revisiting rethinking exploring explore
exploration enhanced enhancing enhance making make made insights insight lessons lesson
state-of-the-art preliminary experimental comparative comparison comparing recent effect effects
""".split()

STOPWORDS = frozenset(_FUNCTION_WORDS) | frozenset(_RESEARCH_WORDS)

# 只當單字時濾掉、仍可出現在雙字詞裡的泛用詞（全量 cs.CL／cs.CV／cs.LG／stat.ML 檢查後加入）：
# 單獨出現時說不出主題（network、model、fast…），但 neural networks、language models、fast gradient 有意義。
# 語言名稱單獨出現多半是當年某個資料集或工作坊造成的起伏（計畫 §1 發現 5 的 arabic、polish）。
GENERIC_UNIGRAMS = frozenset("""
model models modeling modelling network networks net nets learning learned learn data dataset datasets
algorithm algorithms system systems task tasks time word words image images information processing
representation representations feature features prediction predictions performance level structure
structures space function functions process processes training trained solution solutions
diverse scalable joint fast faster unknown big exact noisy robust iterative personalized accurate optimal
unified automatic automated large small visual detecting identifying identification variation people
text texts means challenge challenges digital
english chinese arabic polish german french spanish hindi bengali urdu persian japanese vietnamese
indonesian turkish russian italian portuguese dutch korean czech swedish greek hebrew tamil telugu
""".split())

# ---------------------------------------------------------------- 標題＋摘要模式（text = "title_abstract"）
# 詞彙仍以標題為錨（標題裡合計 ≥ MIN_COUNT 次的詞），摘要只替這些詞「加票」：
# 一篇論文的詞若只出現在摘要、不在標題，以 ABSTRACT_WEIGHT 計入。不錨定時摘要的套話（achieves、baselines…）
# 會大量進榜；權重 1.0 時 accuracy、experiments 之類仍會冒出，所以另有只對摘要生效的停用詞。
TEXT_MODES = ("title", "title_abstract")
ABSTRACT_TERMS_VERSION = 1   # 摘要詞的計算規則改變時加一（只影響 _ta_ 快取，不動標題模式）
ABSTRACT_WEIGHT = 0.5        # 只出現在摘要的詞的權重（標題 = 1）
ABSTRACT_LIVE_MAX = 20_000   # 沒有預先建好的詞表時，篇數 ≤ 此值的類別在請求中現算（約 30 秒）

ABSTRACT_STOPWORDS = frozenset("""
show shows shown showing present presents presented presenting work works existing experiment experiments
demonstrate demonstrates demonstrated demonstrating achieve achieves achieved achieving outperform outperforms
outperformed outperforming benchmark benchmarks baseline baselines accuracy following combination obtain
obtained obtains obtaining provide provides provided providing consider considered considering find finds
found finding investigate investigates investigated particular example examples well known able due order
number terms significant significantly extensive previous prior current furthermore moreover propose
proposes allow allows allowed allowing achieve leads lead leading various wide widely compared standard
code available publicly apply applying
""".split())

# ---------------------------------------------------------------- 斷詞

_ACCENT = re.compile(r"\\[\"'`^~=.]\s*(?:\{\s*([A-Za-z])\s*\}|([A-Za-z]))")   # \"o、\'{e}
_COMMAND = re.compile(r"\\[A-Za-z]+\*?")                                        # \emph、\mathcal
_PHRASE_SPLIT = re.compile(r"[:;,.!?()\[\]\"/|<>+=*&#@%]+|\s[-‐‑‒–—]+\s|[‒–—]|--+")
_TOKEN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_DIGIT = re.compile(r"\d")


def clean_title(title: str) -> str:
    """去 LaTeX 與重音、轉小寫：數學式保留內容（$k$-means → k-means），指令與大括號去掉。"""
    s = _ACCENT.sub(lambda m: m.group(1) or m.group(2), str(title or ""))
    s = _COMMAND.sub(" ", s)
    s = s.replace("$", "").replace("{", "").replace("}", "")
    s = re.sub(r"[\\_^~]", " ", s)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower()
    s = re.sub(r"['’]s\b", "", s)              # 所有格：zipf's law → zipf law
    return " ".join(s.split())


def _is_content(tok: str, min_len: int) -> bool:
    return len(tok) >= min_len and tok not in STOPWORDS and not _DIGIT.search(tok)


def _norm_token(tok: str) -> str:
    """X-based → X（based 是停用詞，transformer-based 與 transformer 視為同一個詞）。"""
    return tok[:-6] if tok.endswith("-based") and len(tok) > 6 else tok


def title_terms(title: str) -> set[str]:
    """一篇標題的詞集合（單字＋雙字詞，各只算一次）。"""
    out: set[str] = set()
    for phrase in _PHRASE_SPLIT.split(clean_title(title)):
        toks = [_norm_token(t) for t in _TOKEN.findall(phrase)]
        for i, t in enumerate(toks):
            if _is_content(t, 3) and t not in GENERIC_UNIGRAMS:
                out.add(t)
            if i + 1 < len(toks) and _is_content(t, 2) and _is_content(toks[i + 1], 2):
                out.add(f"{t} {toks[i + 1]}")
    return out


def text_terms(title: str, abstract: str | None) -> tuple[set[str], set[str]]:
    """(標題詞, 只出現在摘要的詞)。摘要用與標題相同的斷詞；含 ABSTRACT_STOPWORDS 任一字的詞丟掉。"""
    t = title_terms(title)
    if not abstract:
        return t, set()
    a = {w for w in title_terms(abstract) - t if not (set(w.split()) & ABSTRACT_STOPWORDS)}
    return t, a


def _norm_word(w: str) -> str:
    """只給「共用單字」判斷用的簡單單複數正規化（不改顯示的詞）。"""
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def _words(term: str) -> set[str]:
    return {_norm_word(w) for w in term.split()}


# ---------------------------------------------------------------- 選詞

def min_count_of(entity_type: str) -> int:
    return AUTHOR_MIN_COUNT if entity_type == "author" else MIN_COUNT


def compare_min_papers(entity_type: str) -> int:
    return AUTHOR_COMPARE_MIN_PAPERS if entity_type == "author" else COMPARE_MIN_PAPERS


def select_terms(z: Mapping[str, float], k: int, side: int = 1, z_min: float = Z_MIN,
                 counts: Mapping[str, float] | None = None) -> list[str]:
    """依 side·z 由大到小選最多 k 個詞（side = +1 選 z > 0 的「↑」，−1 選 z < 0 的「↓」）。

    規則見模組說明 (a)–(d)；z 只需包含合格（次數夠）的詞，雙字詞合併時也查這個 mapping。
    counts（該邊的出現篇數）有給時，(b) 另外要求雙字詞次數 ≥ MERGE_SHARE × 兩個單字中較少的次數，
    避免把只偶爾相鄰的兩個詞合成怪詞（adversarial + deep → adversarial deep）。
    """
    cands = sorted(((side * float(v), w) for w, v in z.items()
                    if v is not None and not math.isnan(v) and side * v >= z_min and not _DIGIT.search(w)),
                   key=lambda t: (-t[0], t[1]))
    out: list[str] = []
    for _, w in cands:
        if len(out) >= k:
            break
        ws = _words(w)
        if any(ws & _words(o) for o in out):
            continue                                            # (a)
        if " " not in w:
            best = None                                         # (b) 與已選單字合成同一邊的雙字詞
            for j, o in enumerate(out):
                if " " in o:
                    continue
                for bg in (f"{o} {w}", f"{w} {o}"):
                    v = z.get(bg)
                    if v is None or math.isnan(v) or side * v <= 0:
                        continue
                    if counts is not None and (counts.get(bg, 0) <
                                               MERGE_SHARE * min(counts.get(o, 0), counts.get(w, 0))):
                        continue
                    if best is None or (-side * v, bg) < (-side * best[1], best[2]):
                        best = (j, v, bg)
            if best is not None:
                out[best[0]] = best[2]
                continue
        out.append(w)
    return out


# ---------------------------------------------------------------- 詞頻表與 z 分數

@dataclass
class TermTable:
    """一個實體的逐年詞頻（只保留全部合計 ≥ MIN_COUNT 次的詞；總詞次用全部詞算）。"""
    years: np.ndarray        # (Y,) 有論文的年份，遞增
    papers: np.ndarray       # (Y,) 每年篇數
    vocab: list[str]         # (V,)
    counts: np.ndarray       # (Y, V) int32：詞在該年出現的篇數
    totals: np.ndarray       # (Y,) int64：該年所有詞（含被剪掉的）的詞次總和
    prior: np.ndarray        # (V,) float64：α₀ · f_w / Σf
    min_count: int = MIN_COUNT   # 選詞時兩組合計的次數門檻

    def year_mask(self, lo: int, hi: int) -> np.ndarray:
        return (self.years >= lo) & (self.years <= hi)


def build_table(titles_by_year: Mapping[int, list[str]], min_count: int = MIN_COUNT,
                alpha0: float = ALPHA0) -> TermTable:
    """{年份: [標題]} → TermTable。"""
    index: dict[str, int] = {}
    years = sorted(titles_by_year)
    per_year: list[np.ndarray] = []
    for y in years:
        ids: list[int] = []
        for t in titles_by_year[y]:
            for term in title_terms(t):
                i = index.get(term)
                if i is None:
                    i = index[term] = len(index)
                ids.append(i)
        per_year.append(np.asarray(ids, dtype=np.int64))
    V = len(index)
    full = np.vstack([np.bincount(ids, minlength=V) for ids in per_year]) if years else np.zeros((0, V), np.int64)
    totals = full.sum(axis=1).astype(np.int64)
    bg = full.sum(axis=0)
    keep = np.flatnonzero(bg >= min_count)
    names = list(index)
    vocab = [names[i] for i in keep]
    bg_total = float(totals.sum()) or 1.0
    return TermTable(years=np.asarray(years, dtype=np.int64),
                     papers=np.asarray([len(titles_by_year[y]) for y in years], dtype=np.int64),
                     vocab=vocab, counts=full[:, keep].astype(np.int32), totals=totals,
                     prior=alpha0 * bg[keep].astype(np.float64) / bg_total, min_count=min_count)


@dataclass
class FieldTable(TermTable):
    """標題＋摘要的逐年詞頻：counts = counts_title + weight · counts_abs（vocab 與標題詞頻表相同）。

    counts_abs = 該年「詞只在摘要、不在標題」的篇數；totals_abs = 這類命中（限 vocab 內的詞）的總次數。
    加權後的 z 是排序用的分數，不是嚴格的 z 統計量。
    """
    counts_title: np.ndarray = None   # (Y, V) int32
    counts_abs: np.ndarray = None     # (Y, V) int32
    totals_title: np.ndarray = None   # (Y,) int64
    totals_abs: np.ndarray = None     # (Y,) int64
    weight: float = ABSTRACT_WEIGHT

    def title_view(self) -> TermTable:
        """只用標題的詞頻表（與 build_table 的結果相同）。"""
        bg_total = float(self.totals_title.sum()) or 1.0
        return TermTable(years=self.years, papers=self.papers, vocab=self.vocab, counts=self.counts_title,
                         totals=self.totals_title,
                         prior=ALPHA0 * self.counts_title.sum(axis=0).astype(np.float64) / bg_total)


def _field_table(years, papers, vocab, counts_title, counts_abs, totals_title, totals_abs,
                 weight: float, alpha0: float = ALPHA0, min_count: int = MIN_COUNT) -> FieldTable:
    counts = counts_title.astype(np.float64) + weight * counts_abs.astype(np.float64)
    totals = totals_title.astype(np.float64) + weight * totals_abs.astype(np.float64)
    bg_total = float(totals.sum()) or 1.0
    return FieldTable(years=years, papers=papers, vocab=list(vocab), counts=counts, totals=totals,
                      prior=alpha0 * counts.sum(axis=0) / bg_total,
                      counts_title=counts_title, counts_abs=counts_abs, totals_title=totals_title,
                      totals_abs=totals_abs, weight=float(weight), min_count=min_count)


def _abs_ids(docs: list[tuple[str, str]], vindex: Mapping[str, int]) -> np.ndarray:
    """一批 (標題, 摘要) → 只出現在摘要、且在 vocab 內的詞的 index（每篇每詞一次）。"""
    ids: list[int] = []
    for title, abstract in docs:
        for term in text_terms(title, abstract)[1]:
            i = vindex.get(term)
            if i is not None:
                ids.append(i)
    return np.asarray(ids, dtype=np.int64)


def _abs_chunk(job: tuple[list[str], list[tuple[str, str]]]) -> np.ndarray:
    """worker 用（Windows spawn：必須是模組層級函式）。"""
    vocab, docs = job
    return _abs_ids(docs, {w: i for i, w in enumerate(vocab)})


def build_field_table(docs_by_year: Mapping[int, list[tuple[str, str]]], weight: float = ABSTRACT_WEIGHT,
                      pool=None, chunk: int = 2000, min_count: int = MIN_COUNT) -> FieldTable:
    """{年份: [(標題, 摘要)]} → FieldTable。pool（multiprocessing.Pool）有給時摘要斷詞分批平行處理；
    結果與單行程相同。"""
    base = build_table({y: [t for t, _ in docs] for y, docs in docs_by_year.items()}, min_count)
    V = len(base.vocab)
    years = [int(y) for y in base.years]
    jobs = [(yi, docs_by_year[y][i:i + chunk]) for yi, y in enumerate(years)
            for i in range(0, len(docs_by_year[y]), chunk)]
    if pool is not None:
        parts = pool.map(_abs_chunk, [(base.vocab, d) for _, d in jobs])
    else:
        vindex = {w: i for i, w in enumerate(base.vocab)}
        parts = [_abs_ids(d, vindex) for _, d in jobs]
    counts_abs = np.zeros((len(years), V), dtype=np.int64)
    for (yi, _), ids in zip(jobs, parts):
        counts_abs[yi] += np.bincount(ids, minlength=V)
    return _field_table(base.years, base.papers, base.vocab, base.counts, counts_abs.astype(np.int32),
                        base.totals, counts_abs.sum(axis=1).astype(np.int64), weight, min_count=min_count)


def save_field_table(path: Path, table: FieldTable, signature: str) -> None:
    """原子寫入 .npz（不用 pickle）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.stem + f".{os.getpid()}.{threading.get_ident()}.tmp.npz")
    np.savez_compressed(tmp, signature=np.asarray(signature), years=table.years, papers=table.papers,
                        vocab=np.asarray(table.vocab, dtype=str), counts_title=table.counts_title,
                        counts_abs=table.counts_abs, totals_title=table.totals_title,
                        totals_abs=table.totals_abs, weight=np.asarray(table.weight))
    os.replace(tmp, path)


def load_field_table(path: Path, signature: str | None = None, min_count: int = MIN_COUNT) -> FieldTable | None:
    """讀 .npz；檔案不在、壞掉或簽章不符時回 None。"""
    try:
        with np.load(Path(path), allow_pickle=False) as z:
            if signature is not None and str(z["signature"]) != signature:
                return None
            return _field_table(z["years"], z["papers"], z["vocab"].tolist(), z["counts_title"], z["counts_abs"],
                                z["totals_title"], z["totals_abs"], float(z["weight"]), min_count=min_count)
    except (OSError, ValueError, KeyError):
        return None


class AbstractTableMissing(RuntimeError):
    """類別太大、又沒有預先建好的標題＋摘要詞表（scripts/build_abstract_terms.py）。"""


def _contrast(table: TermTable, sel1: np.ndarray, sel2: np.ndarray, min_count: int | None = None,
              alpha0: float = ALPHA0) -> tuple[list[str], np.ndarray, np.ndarray, np.ndarray]:
    """(合格的詞, z, 第一組篇數, 第二組篇數)；合格 = 兩組合計 ≥ min_count 次（預設用詞頻表的門檻）。"""
    min_count = table.min_count if min_count is None else min_count
    c1 = table.counts[sel1].sum(axis=0, dtype=np.float64)
    c2 = table.counts[sel2].sum(axis=0, dtype=np.float64)
    n1 = float(table.totals[sel1].sum())
    n2 = float(table.totals[sel2].sum())
    a = table.prior
    ok = (c1 + c2) >= min_count
    c1, c2, a = c1[ok], c2[ok], a[ok]
    delta = (np.log((c2 + a) / (n2 + alpha0 - c2 - a)) - np.log((c1 + a) / (n1 + alpha0 - c1 - a)))
    z = delta / np.sqrt(1.0 / (c2 + a) + 1.0 / (c1 + a))
    return [table.vocab[i] for i in np.flatnonzero(ok)], z, c1, c2


def z_scores(table: TermTable, sel1: np.ndarray, sel2: np.ndarray, min_count: int | None = None,
             alpha0: float = ALPHA0) -> dict[str, float]:
    """第一組（sel1 年份）→ 第二組（sel2）的 z 分數；只回傳兩組合計 ≥ min_count 次的詞。"""
    names, z, _, _ = _contrast(table, sel1, sel2, min_count, alpha0)
    return dict(zip(names, z.tolist()))


def shift_terms(table: TermTable, sel1: np.ndarray, sel2: np.ndarray, k: int) -> dict:
    """{"down": 第一組較突出的詞, "up": 第二組較突出的詞}，每邊 ≤ k 個。"""
    names, z, c1, c2 = _contrast(table, sel1, sel2)
    zd = dict(zip(names, z.tolist()))
    return {"down": select_terms(zd, k, side=-1, counts=dict(zip(names, c1.tolist()))),
            "up": select_terms(zd, k, side=1, counts=dict(zip(names, c2.tolist())))}


def top_terms(table: TermTable, sel: np.ndarray, k: int) -> list[str]:
    """sel 年份相對其他年份最突出的詞（時期 label 用）；沒有其他年份時回空清單。"""
    rest = ~sel
    if not rest.any():
        return []
    names, z, _, c2 = _contrast(table, rest, sel)
    return select_terms(dict(zip(names, z.tolist())), k, side=1, counts=dict(zip(names, c2.tolist())))


# ---------------------------------------------------------------- 時期

def era_bounds(years: list[dict]) -> list[int]:
    """時間軸 years（含 shift.level、incomplete）→ 保留下來的分界年份（新時期從該年開始，遞增）。"""
    if not years:
        return []
    first, last = years[0]["year"], years[-1]["year"]
    cands = [y for y in years if y.get("shift") and y["shift"].get("level") == "major" and not y.get("incomplete")]
    top = sorted(cands, key=lambda y: (-(y["shift"].get("ratio") or 0.0), y["year"]))[:MAX_BOUNDS]
    kept, start = [], first
    for b in sorted(y["year"] for y in top):
        if b - start >= MIN_ERA_YEARS and last - b + 1 >= MIN_ERA_YEARS:
            kept.append(b)
            start = b
    return kept


def eras(table: TermTable, bounds: list[int]) -> list[dict]:
    """依分界切出的時期：[{"from","to","count","label","vs_prev"}]。"""
    if len(table.years) == 0:
        return []
    edges = [int(table.years[0])] + list(bounds) + [int(table.years[-1]) + 1]
    out, prev = [], None
    for lo, nxt in zip(edges, edges[1:]):
        m = table.year_mask(lo, nxt - 1)
        label = top_terms(table, m, ERA_LABEL_K)
        vs = shift_terms(table, prev, m, ERA_VS_K) if prev is not None else None
        out.append({"from": lo, "to": nxt - 1, "count": int(table.papers[m].sum()), "label": label, "vs_prev": vs})
        prev = m
    return out


# ---------------------------------------------------------------- 實體層級（讀標題、快取）

_table_cache: OrderedDict[tuple, TermTable] = OrderedDict()
_result_cache: dict[tuple, dict] = {}
_key_locks: dict[tuple, threading.Lock] = {}
_guard = threading.Lock()


def _key_lock(key: tuple) -> threading.Lock:
    with _guard:
        return _key_locks.setdefault(key, threading.Lock())


def _check_text(text: str) -> str:
    if text not in TEXT_MODES:
        raise ValueError(f"text must be one of {TEXT_MODES}")
    return text


def _params(text: str = "title", entity_type: str = "category") -> dict:
    """詞參數。標題模式的內容不可改（快取簽章與 /llm/shift 的離線快取都靠它）。"""
    words = " ".join(sorted(STOPWORDS)) + "|" + " ".join(sorted(GENERIC_UNIGRAMS))
    out = {"v": TERMS_VERSION, "alpha0": ALPHA0, "min_count": MIN_COUNT, "z_min": Z_MIN,
           "merge_share": MERGE_SHARE, "year_k": YEAR_K, "era_label_k": ERA_LABEL_K, "era_vs_k": ERA_VS_K,
           "max_bounds": MAX_BOUNDS, "min_era_years": MIN_ERA_YEARS,
           "stop": hashlib.sha1(words.encode()).hexdigest()[:12]}
    if entity_type == "author":
        out["min_count"] = AUTHOR_MIN_COUNT
    if _check_text(text) == "title_abstract":
        out.update(text=text, av=ABSTRACT_TERMS_VERSION, aw=ABSTRACT_WEIGHT,
                   astop=hashlib.sha1(" ".join(sorted(ABSTRACT_STOPWORDS)).encode()).hexdigest()[:12])
    return out


def data_signature(store, by_year: Mapping[int, np.ndarray], text: str = "title",
                   entity_type: str = "category") -> str:
    """資料與詞參數的簽章：rows、年份分組、停用詞或參數任何改變都會讓快取失效。"""
    h = hashlib.sha1()
    h.update(json.dumps({"n": int(store.n), **_params(text, entity_type)}, sort_keys=True).encode())
    for y in sorted(by_year):
        h.update(str(y).encode())
        h.update(np.ascontiguousarray(by_year[y], dtype=np.int64).tobytes())
    return h.hexdigest()


def _safe_name(entity_type: str, entity_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", entity_id)[:80]
    h = hashlib.sha1(entity_id.encode("utf-8")).hexdigest()[:8]
    return f"{entity_type}_{safe}_{h}"


def field_table_file(cache_dir, entity_type: str, entity_id: str) -> Path:
    """標題＋摘要詞頻表的檔案（scripts/build_abstract_terms.py 寫、服務讀）。"""
    return Path(cache_dir) / f"termtable_ta_{_safe_name(entity_type, entity_id)}.npz"


def read_docs(store, by_year: Mapping[int, np.ndarray]) -> dict[int, list[tuple[str, str]]]:
    """{年份: [(標題, 摘要)]}，每年內的順序同 by_year；實際讀檔依 row 全域遞增，讀檔較連續。"""
    allrows = sorted(int(r) for rows in by_year.values() for r in rows)
    text: dict[int, tuple[str, str]] = {}
    for r in allrows:
        p = store.payload(r)
        text[r] = (p.get("title") or "", p.get("abstract") or "")
    return {int(y): [text[int(r)] for r in rows] for y, rows in by_year.items()}


def entity_table(store, entity_type: str, entity_id: str, by_year: Mapping[int, np.ndarray],
                 sig: str | None = None, text: str = "title", cache_dir=None) -> TermTable:
    """實體的詞頻表（行程內 LRU 快取；第一次要讀所有標題）。

    text = "title_abstract"：LRU → cache_dir 下的 .npz → 篇數 ≤ ABSTRACT_LIVE_MAX 時現算並存檔 →
    否則 AbstractTableMissing。
    """
    sig = sig or data_signature(store, by_year, text, entity_type)
    key = ("table", text, entity_type, entity_id, sig)
    with _key_lock(key):
        with _guard:
            if key in _table_cache:
                _table_cache.move_to_end(key)
                return _table_cache[key]
        if _check_text(text) == "title":
            titles = {int(y): [store.payload(int(r)).get("title") or "" for r in rows]
                      for y, rows in by_year.items()}
            table = build_table(titles, min_count_of(entity_type))
        else:
            path = field_table_file(cache_dir, entity_type, entity_id) if cache_dir is not None else None
            table = load_field_table(path, sig, min_count_of(entity_type)) if path is not None else None
            if table is None:
                n = sum(len(r) for r in by_year.values())
                if n > ABSTRACT_LIVE_MAX:
                    raise AbstractTableMissing(
                        f"{entity_id}: {n} papers; run python -m app.backend.scripts.build_abstract_terms "
                        f"--categories {entity_id}")
                table = build_field_table(read_docs(store, by_year), min_count=min_count_of(entity_type))
                if path is not None:
                    try:
                        save_field_table(path, table, sig)
                    except OSError:
                        pass
        with _guard:
            _table_cache[key] = table
            while len(_table_cache) > TABLE_CACHE_MAX:
                _table_cache.popitem(last=False)
        return table


def _cache_file(cache_dir: Path, entity_type: str, entity_id: str, text: str = "title") -> Path:
    prefix = "terms_" if text == "title" else "terms_ta_"
    return Path(cache_dir) / f"{prefix}{_safe_name(entity_type, entity_id)}.json"


def _write_cache(path: Path, obj: dict) -> None:
    """原子寫入；寫不進去就算了，不影響回應。"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _new_terms(got: Mapping, base: Mapping) -> list[str]:
    """got 的 down/up 裡不在 base 同一邊的詞（「加入摘要後才出現」）。"""
    out: list[str] = []
    for side in ("down", "up"):
        for w in got.get(side) or []:
            if w not in (base.get(side) or []) and w not in out:
                out.append(w)
    return out


def _era_new_terms(era: Mapping, base: Mapping) -> list[str]:
    out = [w for w in era.get("label") or [] if w not in (base.get("label") or [])]
    if era.get("vs_prev"):
        out += [w for w in _new_terms(era["vs_prev"], base.get("vs_prev") or {}) if w not in out]
    return out


def _timeline_terms_one(store, entity_type: str, entity_id: str, by_year: Mapping[int, np.ndarray],
                        pairs: list, bounds: list[int], cache_dir, use_cache: bool, text: str) -> dict:
    dsig = data_signature(store, by_year, text, entity_type)
    h = hashlib.sha1(json.dumps({"data": dsig, "pairs": pairs, "bounds": bounds}).encode()).hexdigest()
    key = (str(cache_dir), text, entity_type, entity_id, h)
    with _key_lock(key):
        if use_cache:
            if key in _result_cache:
                return copy.deepcopy(_result_cache[key])
            path = _cache_file(cache_dir, entity_type, entity_id, text)
            try:
                cached = json.loads(path.read_text(encoding="utf-8"))
                if cached.get("signature") == h:
                    res = {"years": cached["years"], "eras": cached["eras"]}
                    _result_cache[key] = res
                    return copy.deepcopy(res)
            except (OSError, ValueError, KeyError):
                pass
        table = entity_table(store, entity_type, entity_id, by_year, dsig, text=text, cache_dir=cache_dir)
        yi = {int(y): i for i, y in enumerate(table.years)}
        out_years = {}
        for prev, y in pairs:
            s1 = np.zeros(len(table.years), bool)
            s2 = np.zeros(len(table.years), bool)
            s1[yi[prev]], s2[yi[y]] = True, True
            out_years[str(y)] = shift_terms(table, s1, s2, YEAR_K)
        res = {"years": out_years, "eras": eras(table, bounds)}
        if use_cache:
            _write_cache(_cache_file(cache_dir, entity_type, entity_id, text),
                         {"signature": h, "entity_type": entity_type, "entity_id": entity_id,
                          "params": _params(text, entity_type), "years": out_years, "eras": res["eras"]})
            _result_cache[key] = res
        return copy.deepcopy(res)


def timeline_terms(store, entity_type: str, entity_id: str, by_year: Mapping[int, np.ndarray],
                   years: list[dict], cache_dir, use_cache: bool = True, text: str = "title") -> dict:
    """時間軸用的轉變詞與時期：{"years": {"2019": {"down","up"}}, "eras": [...], "text", "abstract_status"}。

    years 是 timeline 的逐年結果（已含 shift.level）；只算有 shift 的年份（與 prev_year 比）。
    text = "title_abstract"：每年另有 terms_title（標題模式的結果，給 /llm/shift 用、讓快取鍵不變）與
    abstract_terms（加入摘要後才出現的詞），時期也有 abstract_terms。詞表不存在又太大時退回標題模式，
    text = "title"、abstract_status = "missing"。
    """
    _check_text(text)
    pairs = [(y["shift"]["prev_year"], y["year"]) for y in years if y.get("shift")]
    bounds = era_bounds(years)
    base = _timeline_terms_one(store, entity_type, entity_id, by_year, pairs, bounds, cache_dir, use_cache, "title")
    if text == "title":
        return {**base, "text": "title", "abstract_status": None}
    try:
        ta = _timeline_terms_one(store, entity_type, entity_id, by_year, pairs, bounds, cache_dir, use_cache, text)
    except AbstractTableMissing:
        return {**base, "text": "title", "abstract_status": "missing"}
    for y, t in ta["years"].items():
        b = base["years"].get(y) or {"down": [], "up": []}
        t["terms_title"] = b
        t["abstract_terms"] = _new_terms(t, b)
    for e, b in zip(ta["eras"], base["eras"]):
        e["abstract_terms"] = _era_new_terms(e, b)
    return {**ta, "text": text, "abstract_status": "ready"}


def compare(store, entity_type: str, entity_id: str, by_year: Mapping[int, np.ndarray],
            a_from: int, a_to: int, b_from: int, b_to: int, k: int = COMPARE_K,
            text: str = "title", cache_dir=None) -> dict:
    """兩段時間的轉變詞：a（較早）→ b（較晚）。參數不合法或某段少於 COMPARE_MIN_PAPERS 篇 → ValueError。

    text = "title_abstract" 另回 terms_title 與 abstract_terms；詞表不存在又太大 → AbstractTableMissing。
    """
    _check_text(text)
    a_from, a_to, b_from, b_to = int(a_from), int(a_to), int(b_from), int(b_to)
    if a_from > a_to or b_from > b_to:
        raise ValueError("each range needs from <= to")
    if a_to >= b_from:
        raise ValueError("a_to must be earlier than b_from")
    na = sum(len(r) for y, r in by_year.items() if a_from <= y <= a_to)
    nb = sum(len(r) for y, r in by_year.items() if b_from <= y <= b_to)
    need = compare_min_papers(entity_type)
    if min(na, nb) < need:
        raise ValueError(f"each range needs at least {need} papers (a={na}, b={nb})")
    table = entity_table(store, entity_type, entity_id, by_year)
    terms = shift_terms(table, table.year_mask(a_from, a_to), table.year_mask(b_from, b_to), k)
    out = {"a": {"from": a_from, "to": a_to, "count": na}, "b": {"from": b_from, "to": b_to, "count": nb},
           "terms": terms}
    if text == "title":
        return out
    ft = entity_table(store, entity_type, entity_id, by_year, text=text, cache_dir=cache_dir)
    ta = shift_terms(ft, ft.year_mask(a_from, a_to), ft.year_mask(b_from, b_to), k)
    return {**out, "terms": ta, "terms_title": terms, "abstract_terms": _new_terms(ta, terms), "text": text}


def reset_cache() -> None:
    """測試用：清掉行程內快取。"""
    with _guard:
        _table_cache.clear()
        _result_cache.clear()
