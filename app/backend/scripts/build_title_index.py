"""建立標題詞索引（模糊搜尋用），輸出到 `<DATA_CACHE_DIR>/search/`。

用法（repo 根目錄）：
    python -m app.backend.scripts.build_title_index                       # 全量（約 1–3 分鐘）
    python -m app.backend.scripts.build_title_index --data Dataset/arxiv_small --cache app/data_cache_small

只讀 payloads.jsonl 與 prepare_data.py 的衍生資料，不載入向量。
"""
from __future__ import annotations

import argparse
import sys

from app.backend.data.store import DataStore
from app.backend.engine.lexical import build_title_index, index_dir_for


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default=None, help="資料夾（預設 config.ARXIV_DATA_DIR）")
    ap.add_argument("--cache", default=None, help="衍生資料夾（預設 config.DATA_CACHE_DIR）")
    ap.add_argument("--limit", type=int, default=None, help="只索引前幾篇（測試用）")
    args = ap.parse_args(argv)
    store = DataStore(data_dir=args.data, cache_dir=args.cache, load_vectors=False)
    try:
        out = index_dir_for(store)
        print(f"building title index for {store.n:,} rows → {out}", flush=True)
        build_title_index(store, out, limit=args.limit, log=lambda m: print(m, flush=True))
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
