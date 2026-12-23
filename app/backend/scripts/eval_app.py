"""D（Web 應用）的評估：E1 篩選違規、E2 recall@k、E3 查詢時間（定義見 wiki/07-metrics-evaluation.md）。

用法（repo 根目錄；不連網、不呼叫 LLM）：
    python -m app.backend.scripts.eval_app                          # 全量，200 個種子，約數分鐘
    python -m app.backend.scripts.eval_app --seeds 20 --data Dataset/arxiv_small --cache app/data_cache_small

- 種子：固定亂數種子抽出、有 v1 時間、兩側都有論文的 row。範圍有三種：全 arXiv、同類別（第一個類別）、
  同作者（種子作者中論文最多、且在索引裡的那位；沒有就略過）。
- E1：對縱向查詢實際回傳的每一筆，用**原始 payload**（versions[0].created、categories）與 OpenAlex 作者清單
  重新檢查條件，不使用索引裡預先算好的陣列。
- E2：正解由本檔自己算（全資料內積 → 用條件遮罩 → 取前 k），不呼叫任何引擎。
  分數與第 k 名的差在 1e-6 以內也算對（同分的論文順序不唯一）。
- E3：縱向查詢（含去重、引用證據、補論文資料）與類別／作者時間軸的時間。先各跑一次暖機，不計入。
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from app.backend.data.store import DataStore, set_store
from app.backend.engine.exact import ExactEngine
from app.backend.engine.router import RouterEngine
from app.backend.services import authors as author_svc
from app.backend.services import timeline as timeline_svc
from app.backend.services.vertical import build_filter, vertical

TIE_EPS = 1e-6
TIMELINE_CATS = ("cs.CL", "cs.CV", "cs.LG", "stat.ML")


def raw_v1_ts(store, row: int) -> int:
    """直接從 payload 的版本清單算首次上傳時間（與索引陣列無關的第二份來源）。"""
    created = store.payload(row)["versions"][0]["created"]
    return int(datetime.strptime(created, "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=timezone.utc).timestamp())


def raw_labels(store, row: int) -> list[str]:
    cats = store.payload(row)["categories"]
    return cats.split() if isinstance(cats, str) else [c for s in cats for c in s.split()]


def pick_author(store, row: int) -> str | None:
    try:
        cand = [a for a in author_svc.of_paper(row, store) if a["id"]]
    except Exception:  # 作者索引沒有建立
        return None
    return max(cand, key=lambda a: (a["count"], a["id"]))["id"] if cand else None


def violations(store, seed: int, scope: str, value: str | None, out: dict) -> tuple[int, int]:
    """(違規筆數, 檢查筆數)"""
    t0 = raw_v1_ts(store, seed)
    bad = n = 0
    for direction in ("before", "after"):
        for p in out[direction]["results"]:
            n += 1
            ts = raw_v1_ts(store, p["row"])
            ok = ts < t0 if direction == "before" else ts > t0
            if scope == "category":
                ok = ok and value in raw_labels(store, p["row"])
            elif scope == "author":
                ok = ok and value in [a["id"] for a in author_svc.of_paper(p["row"], store)]
            bad += not ok
    return bad, n


def recall(truth: np.ndarray, truth_scores: np.ndarray, res, store, q: np.ndarray) -> float:
    if not len(truth):
        return 1.0 if len(res.rows) == 0 else 0.0
    kth = truth_scores[-1]
    s = store.X[res.rows].astype(np.float64) @ q
    hit = np.isin(res.rows, truth) | (s >= kth - TIE_EPS)
    return float(min(hit.sum(), len(truth)) / len(truth))


def pct(a, q) -> float:
    return round(float(np.percentile(a, q)), 1) if len(a) else float("nan")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default=None)
    ap.add_argument("--cache", default=None)
    ap.add_argument("--seeds", type=int, default=200)
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--rng", type=int, default=20261223)
    ap.add_argument("--json", default=None, help="另存每個種子的明細")
    args = ap.parse_args(argv)

    store = DataStore(data_dir=args.data, cache_dir=args.cache)
    set_store(store)
    engines = {"exact": ExactEngine(store), "router": RouterEngine(store, background=False)}
    engines["router"].build()
    print(f"資料 {store.n:,} 篇；{platform.platform()}；numpy {np.__version__}；k={args.k}；亂數種子 {args.rng}")

    ts = np.asarray(store.v1_ts)
    valid = np.flatnonzero((ts > ts[ts >= 0].min()) & (ts < ts.max()))
    seeds = np.random.default_rng(args.rng).choice(valid, min(args.seeds, len(valid)), replace=False)

    rows, bad, checked = [], 0, 0
    for name in engines:  # 暖機
        vertical(int(seeds[0]), engine=engines[name], store=store)
    for n_done, seed in enumerate(int(s) for s in seeds):
        q = np.asarray(store.X[seed], dtype=np.float64)
        q /= np.linalg.norm(q)
        sims = store.X @ q.astype(np.float32)                     # 正解用的全資料內積
        label = store.paper(seed, abstract=False)["labels"][0]
        author = pick_author(store, seed)
        in_label = np.zeros(store.n, bool)
        in_label[np.asarray(store.label_rows(label))] = True
        scopes = [("all", None, None), ("category", label, in_label)]
        if author:
            m = np.zeros(store.n, bool)
            m[author_svc.get_author_index(store).rows_of(author)] = True
            scopes.append(("author", author, m))
        for scope, value, mask in scopes:
            rec = {"seed": seed, "scope": scope, "value": value}
            for direction in ("before", "after"):
                ok = (ts >= 0) & (ts < ts[seed]) if direction == "before" else ts > ts[seed]
                if mask is not None:
                    ok &= mask
                el = np.flatnonzero(ok)
                # 先用 float32 取寬一點的候選，再以 float64 重算排序，避免捨入造成的邊界誤差
                m = min(len(el), args.k + 64)
                cand = el[np.argpartition(-sims[el], m - 1)[:m]] if m else el
                exact_s = store.X[cand].astype(np.float64) @ q
                o = np.lexsort((cand, -exact_s))[:args.k]
                truth, truth_s = cand[o], exact_s[o]
                flt = build_filter(direction, int(ts[seed]), value if scope == "category" else None,
                                   value if scope == "author" else None)
                rec[f"{direction}_eligible"] = int(len(el))
                for name, eng in engines.items():
                    res = eng.search(store.X[seed], flt, args.k)
                    assert res.eligible == len(el), (seed, scope, direction, res.eligible, len(el))
                    rec[f"{direction}_{name}_recall"] = recall(truth, truth_s, res, store, q)
                    rec[f"{direction}_{name}_ms"] = float(res.latency_ms)
            for name, eng in engines.items():
                t = time.perf_counter()
                out = vertical(seed, scope=scope, scope_value=value, k=args.k, engine=eng, store=store)
                rec[f"vertical_{name}_ms"] = (time.perf_counter() - t) * 1000
                b, c = violations(store, seed, scope, value, out)
                bad, checked = bad + b, checked + c
            rows.append(rec)
        if (n_done + 1) % 50 == 0:
            print(f"  {n_done + 1}/{len(seeds)} 個種子", flush=True)

    names = {"all": "全 arXiv", "category": "同類別", "author": "同作者"}
    print(f"\n## E1 篩選違規\n\n縱向查詢回傳 {checked:,} 筆，違反條件 {bad} 筆。")
    print(f"\n## E2 recall@{args.k} 與單次查詢時間（每個種子前、後各一次）\n")
    print("| 範圍 | 引擎 | 查詢數 | 符合筆數中位數 | 平均 recall | 最低 | recall=1 的比例 | p50 ms | p95 ms |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for scope, label in names.items():
        rs = [r for r in rows if r["scope"] == scope]
        if not rs:
            continue
        el = [r[f"{d}_eligible"] for r in rs for d in ("before", "after")]
        for name in engines:
            rc = np.array([r[f"{d}_{name}_recall"] for r in rs for d in ("before", "after")])
            ms = [r[f"{d}_{name}_ms"] for r in rs for d in ("before", "after")]
            print(f"| {label} | {name} | {len(rc)} | {int(np.median(el)):,} | {rc.mean():.4f} | {rc.min():.2f} | "
                  f"{(rc == 1).mean():.1%} | {pct(ms, 50)} | {pct(ms, 95)} |")
    print("\n## E3 端到端時間（ms）\n\n| 操作 | 次數 | p50 | p95 |\n|---|---:|---:|---:|")
    for scope, label in names.items():
        for name in engines:
            ms = [r[f"vertical_{name}_ms"] for r in rows if r["scope"] == scope]
            if ms:
                print(f"| 縱向查詢（{label}，{name}） | {len(ms)} | {pct(ms, 50)} | {pct(ms, 95)} |")
    tl = []
    for c in TIMELINE_CATS:
        if c in store.label_index:
            timeline_svc.timeline("category", c, store=store)      # 第一次可能要算排列檢定並寫快取
            t = time.perf_counter()
            timeline_svc.timeline("category", c, store=store)
            tl.append((time.perf_counter() - t) * 1000)
    if tl:
        print(f"| 類別時間軸（已有快取） | {len(tl)} | {pct(tl, 50)} | {pct(tl, 95)} |")
    cold = []
    for a in list(dict.fromkeys(r["value"] for r in rows if r["scope"] == "author"))[:30]:
        t = time.perf_counter()
        timeline_svc.timeline("author", a, store=store, use_cache=False)
        cold.append((time.perf_counter() - t) * 1000)
    if cold:
        print(f"| 作者時間軸（即時計算，1,000 次排列檢定） | {len(cold)} | {pct(cold, 50)} | {pct(cold, 95)} |")
    if args.json:
        Path(args.json).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
