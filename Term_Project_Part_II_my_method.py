"""
Template for your own filtered search method (Part II, item C).

Run:
    python filtered_bench.py laion --queries 1000 --plugin my_method.py

Interface (do not change):
    class YourMethod:
        name = "unique display name"
        def build(self, ctx): ...
            # Called once before timing. Build/load any index here.
            # ctx.X          float32 (N, d) vectors (already L2-normalised for --metric cosine)
            # ctx.payload    filter engine: ctx.payload.mask(cond) -> bool[N]
            #                               ctx.payload.eligible(cond) -> row ids
            # ctx.metric     "cosine" | "ip" | "l2"
            # ctx.exact_topk(mask, q, k)          exact top-k inside a mask
            # ctx.get_hnsw(M, ef_construction)    shared FAISS HNSW, cached on disk
            # ctx.cache_dir  folder for your own cached files
        def search(self, query, conditions, k):
            # TIMED. query: float32 (d,), already normalised for cosine.
            # conditions: the raw dict from tests.jsonl.
            # Return up to k row ids (ints), best first. Every id must satisfy the filter.

Put every method you want benchmarked in METHODS at the bottom.

The example below is only a starting point: exact scan when the filter is small,
otherwise FAISS HNSW restricted to the eligible ids with a bitmap selector.
"""

import faiss
import numpy as np


class PlannerHNSW:
    def __init__(self, exact_below=20_000, ef_search=128, max_ef=2048, M=32, ef_construction=80):
        self.exact_below = exact_below      # filter keeps <= this many rows -> exact scan
        self.ef_search = ef_search          # base efSearch, scaled up for selective filters
        self.max_ef = max_ef
        self.M, self.efc = M, ef_construction
        self.name = f"Planner+HNSW (exact<={exact_below})"

    def build(self, ctx):
        self.ctx = ctx
        self.index = ctx.get_hnsw(self.M, self.efc)

    def search(self, query, conditions, k):
        mask = self.ctx.payload.mask(conditions)
        n_ok = int(mask.sum())
        if n_ok <= max(self.exact_below, k):
            return self.ctx.exact_topk(mask, query, k)

        # Fewer eligible rows -> the graph walk must look further to find k of them.
        selectivity = n_ok / len(mask)
        ef = int(min(self.max_ef, max(self.ef_search, k, self.ef_search / selectivity)))

        bits = np.packbits(mask, bitorder="little")          # bit i of the bitmap = row i
        selector = faiss.IDSelectorBitmap(len(bits), faiss.swig_ptr(bits))
        params = faiss.SearchParametersHNSW(efSearch=ef, sel=selector)
        _, I = self.index.search(query.reshape(1, -1), k, params=params)
        ids = I[0][I[0] >= 0]
        if len(ids) < k:                                     # graph walk came up short -> safety net
            return self.ctx.exact_topk(mask, query, k)
        return ids.tolist()


METHODS = [
    PlannerHNSW(exact_below=20_000),
    # PlannerHNSW(exact_below=5_000),   # add variants to compare them in one run
]
