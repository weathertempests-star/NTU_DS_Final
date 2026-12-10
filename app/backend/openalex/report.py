"""OpenAlex 離線表的覆蓋率報告。

用法：
    python -m app.backend.openalex.report                     # 整張表
    python -m app.backend.openalex.report --label cs.CL       # 以 cs.CL 的 posting list 為母體
    python -m app.backend.openalex.report --rows-file rows.npy [--json]

輸出：狀態計數、覆蓋率（ok／母體）、ok 中 OpenAlex percentile 為空的比例、
自算 percentile 有值的比例、work 類型分布、DOI 比對方式（work 的主 DOI 是 arXiv DOI 或已發表版本）、
參考文獻為空的比例。
"""
import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path

import numpy as np

from app.backend.openalex import common, store


IMPORTANCE_CHUNK = 50_000


def summarize(rows: np.ndarray | None = None) -> dict:
    """計算報告數字（DATA_CACHE_DIR/openalex.sqlite）；rows 為 None 時以表內所有 row 為母體。
    表不存在時回計數為 0 的報告。

    逐列串流統計，不把整張表（尤其是 refs_json）載進記憶體；全量 2M 筆時 fetchall 會吃掉 GB 級 RAM。
    """
    db = common.default_db_path()
    want = None if rows is None else set(int(r) for r in np.asarray(rows).ravel())
    status, types, doi_kind = Counter(), Counter(), Counter()
    attempted = oa_null = refs_empty = 0
    ok_rows: list[int] = []
    con = common.open_ro(db)
    if con is not None:
        try:
            cur = con.execute("SELECT row, status, type, doi, oa_percentile, "
                              "(refs_json IS NULL OR refs_json = '[]') FROM works")
            for row, st, typ, doi, oap, no_refs in cur:
                if want is not None and row not in want:
                    continue
                attempted += 1
                status[st] += 1
                if st != "ok":
                    continue
                ok_rows.append(row)
                types[typ or "null"] += 1
                doi_kind["none" if not doi else
                         ("arxiv" if doi.lower().startswith("10.48550/arxiv.") else "published")] += 1
                oa_null += oap is None
                refs_empty += bool(no_refs)
        except sqlite3.Error:
            status, types, doi_kind = Counter(), Counter(), Counter()
            attempted = oa_null = refs_empty = 0
            ok_rows = []
        finally:
            con.close()
    population = len(want) if want is not None else attempted
    n_ok = len(ok_rows)
    own_pct = 0
    for a in range(0, n_ok, IMPORTANCE_CHUNK):   # 分塊呼叫，避免一次建出 2M 個 dict
        imp = store.importance(ok_rows[a:a + IMPORTANCE_CHUNK])
        own_pct += sum(1 for v in imp.values() if v["percentile"] is not None)

    def share(x: int, n: int) -> float | None:
        return round(x / n, 4) if n else None

    return {
        "db": str(db),
        "population": population,
        "attempted": attempted,
        "not_attempted": population - attempted,
        "status": dict(status),
        "coverage_ok": share(n_ok, population),
        "coverage_ok_among_attempted": share(n_ok, attempted),
        "ok_with_openalex_percentile_null": share(oa_null, n_ok),
        "ok_with_own_percentile": share(own_pct, n_ok),
        "ok_with_empty_refs": share(refs_empty, n_ok),
        "doi_kind": dict(doi_kind),
        "type": dict(types.most_common()),
    }


def _print(rep: dict, title: str) -> None:
    print(f"OpenAlex coverage report — {title}")
    print(f"  db: {rep['db']}")
    print(f"  population {rep['population']:,} | attempted {rep['attempted']:,} | "
          f"not attempted {rep['not_attempted']:,}")
    for k in ("ok", "not_found", "error"):
        print(f"  {k:<10} {rep['status'].get(k, 0):>9,}")
    print(f"  coverage (ok / population): {rep['coverage_ok']}")
    print(f"  coverage among attempted (ok / attempted): {rep['coverage_ok_among_attempted']}")
    print(f"  ok with OpenAlex percentile null: {rep['ok_with_openalex_percentile_null']}")
    print(f"  ok with own percentile (group >= {store.MIN_POPULATION}): {rep['ok_with_own_percentile']}")
    print(f"  ok with empty referenced_works: {rep['ok_with_empty_refs']}")
    print(f"  work DOI kind: {rep['doi_kind']}")
    print(f"  type: {rep['type']}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OpenAlex offline table coverage report.")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--label")
    src.add_argument("--rows-file", type=Path)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    rows, title = None, "all rows in table"
    if args.label:
        rows, title = common.load_label_rows(args.label), f"label {args.label}"
    elif args.rows_file:
        rows, title = common.load_rows_file(args.rows_file), f"rows file {args.rows_file}"
    rep = summarize(rows)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        _print(rep, title)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
