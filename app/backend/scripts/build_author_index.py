"""從 OpenAlex SQLite 建立作者索引（作者時間軸、作者搜尋、同作者範圍都用它）。

用法（repo 根目錄；需先完成 OpenAlex 抓取）：
    python -m app.backend.scripts.build_author_index
只讀本機資料庫，不連網。輸出 `<DATA_CACHE_DIR>/authors/`，格式見 app/backend/data/authors.py。
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from array import array
from pathlib import Path

import numpy as np

from app.backend import config
from app.backend.data import authors as au
from app.backend.openalex import common


def collect(con: sqlite3.Connection, n_rows: int) -> tuple[np.ndarray, dict[int, str], int]:
    """讀 status = ok 的 works → ((作者 ID, row) 陣列, {ID: 姓名}, 有作者的論文數)。"""
    aid, rows, names, papers = array("q"), array("q"), {}, 0
    cur = con.execute("SELECT row, authors_json FROM works WHERE status='ok' AND authors_json IS NOT NULL")
    for row, js in cur:
        if not 0 <= row < n_rows:
            continue
        found = False
        for a in json.loads(js):
            v = au.parse_id(a.get("id"))
            if v is None:
                continue
            aid.append(v)
            rows.append(row)
            found = True
            if a.get("name"):
                names[v] = a["name"]
        papers += found
    return np.column_stack([np.frombuffer(aid, np.int64), np.frombuffer(rows, np.int64)]) if len(aid) \
        else np.empty((0, 2), np.int64), names, papers


def main() -> int:
    db = common.default_db_path()
    if not Path(db).exists():
        print(f"OpenAlex 資料庫不存在：{db}")
        return 1
    n = int(len(np.load(config.DATA_CACHE_DIR / "v1_ts.npy", mmap_mode="r")))
    t0 = time.perf_counter()
    con = common.open_ro(db)
    try:
        pairs, names, papers = collect(con, n)
    finally:
        con.close()
    print(f"讀完 {papers:,} 篇、{len(names):,} 位作者（{time.perf_counter() - t0:.0f}s）", flush=True)
    a = au.build_arrays(pairs, names)
    out = config.DATA_CACHE_DIR / "authors"
    au.save(out, a, n)
    cnt = np.diff(a["indptr"])
    print(f"索引 {len(a['ids']):,} 位作者（至少 {au.MIN_PAPERS} 篇）、至少 20 篇的 {int((cnt >= 20).sum()):,} 位、"
          f"{len(a['tokens']):,} 個姓名詞 → {out}（共 {time.perf_counter() - t0:.0f}s）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
