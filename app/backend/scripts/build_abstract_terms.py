"""預先建立「標題＋摘要」轉變詞的詞頻表，輸出到 `<DATA_CACHE_DIR>/timeline/termtable_ta_*.npz`。

時間軸切到「用詞依據：標題＋摘要」時要讀該類別所有論文的摘要；篇數超過 terms.ABSTRACT_LIVE_MAX（2 萬）
的類別不在請求中現算，要先跑這個腳本（沒跑時前端顯示「尚未建立摘要詞表」並維持標題模式）。

用法（repo 根目錄）：
    python -m app.backend.scripts.build_abstract_terms                         # demo 4 類 + 論文最多的前 6 類
    python -m app.backend.scripts.build_abstract_terms --categories hep-ph --workers 8
    python -m app.backend.scripts.build_abstract_terms --data Dataset/arxiv_small --cache app/data_cache_small \
        --categories hep-ph

只讀 payloads.jsonl 與 prepare_data.py 的衍生資料，不載入向量。簽章已相符的類別跳過（--force 重建）。
"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import sys
import time
from pathlib import Path

from app.backend.data.store import DataStore
from app.backend.services import terms
from app.backend.services import timeline as tl

DEMO_CATEGORIES = ["cs.CL", "cs.CV", "cs.LG", "stat.ML"]


def build_one(store, cat: str, out_dir: Path, workers: int, force: bool = False) -> str:
    """建一個類別的詞表；回傳 "skip" 或 "built"。"""
    rows, _ = tl.entity_rows(store, "category", cat)
    by_year = tl._rows_by_year(store, rows)
    sig = terms.data_signature(store, by_year, "title_abstract")
    path = terms.field_table_file(out_dir, "category", cat)
    if not force and terms.load_field_table(path, sig) is not None:
        return "skip"
    docs = terms.read_docs(store, by_year)
    if workers > 1:
        with mp.Pool(workers) as pool:
            table = terms.build_field_table(docs, pool=pool)
    else:
        table = terms.build_field_table(docs)
    terms.save_field_table(path, table, sig)
    return "built"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default=None, help="資料夾（預設 config.ARXIV_DATA_DIR）")
    ap.add_argument("--cache", default=None, help="衍生資料夾（預設 config.DATA_CACHE_DIR）")
    ap.add_argument("--categories", nargs="*", default=None, help="類別（預設 demo 4 類 + 前 --top 類）")
    ap.add_argument("--top", type=int, default=6, help="沒給 --categories 時，另加論文最多的前幾類")
    ap.add_argument("--workers", type=int, default=max(1, min(8, (mp.cpu_count() or 2) - 1)))
    ap.add_argument("--out", default=None, help="輸出資料夾（預設 <cache>/timeline，服務讀的位置）")
    ap.add_argument("--force", action="store_true", help="簽章相符也重建")
    args = ap.parse_args(argv)
    store = DataStore(data_dir=args.data, cache_dir=args.cache, load_vectors=False)
    try:
        cats = args.categories
        if not cats:
            top = [c["label"] for c in tl.categories(store=store, limit=args.top)]
            cats = list(dict.fromkeys(DEMO_CATEGORIES + top))
        out_dir = Path(args.out) if args.out else tl._cache_dir(store, None)
        for cat in cats:
            t0 = time.perf_counter()
            try:
                status = build_one(store, cat, out_dir, args.workers, args.force)
            except tl.EntityNotFound:
                print(f"[abstract-terms] {cat}: unknown category, skipped", flush=True)
                continue
            n = len(store.label_rows(cat))
            print(f"[abstract-terms] {cat}: {status} ({n:,} papers, {time.perf_counter() - t0:.1f}s)", flush=True)
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
