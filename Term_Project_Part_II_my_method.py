"""
Part II C：自己的 filtered search 方法（交件檔）。

執行：
    python Term_Project_Part_II_filtered_bench.py arxiv --queries 1000 --threads 8 \
        --plugin Term_Project_Part_II_my_method.py

介面（不可更改）：
    class YourMethod:
        name = "unique display name"
        def build(self, ctx): ...            # 不計時：建索引
        def search(self, query, conditions, k):
            # 計時：回傳最多 k 個 row id（好到差），每個 id 都必須符合 filter

只依賴標準函式庫、numpy、faiss；不讀寫任何檔案、不用網路。

方法：FilterRouter = 快速 filter 層 + 「每個 filter 值一段連續倒排表」的壓縮碼全掃描 + 原始向量精排

  filter 層（build 時建好；查詢時不建 N 長度的 mask）
    * keyword（labels、submitter …）：直接用 harness 建好的 posting list
      ctx.payload.inverted[field][value]（遞增 int32 row ids）。
    * 數值 range（update_date_ts）：build 時把有值的 rows 依數值穩定排序（perm：位置 -> row），
      查詢用兩次 searchsorted 得到位置區間 [lo, hi)，符合的 rows = perm[lo:hi]。
      gt 用 side="right"、gte 用 "left"、lt 用 "left"、lte 用 "right"，與 harness 的
      float64 比較完全一致（partc/check_filter.py 驗證）。
    * 其他形狀（多條件 AND、OR、NOT、match.any、未知欄位或運算子）一律退回
      ctx.payload.mask(cond) + ctx.exact_topk，正確性不打折。

  search 層（全部單執行緒）
    * 符合筆數 <= exact_below：直接拿原始向量算內積（recall = 1）。
    * 其餘：符合的向量在倒排表裡是「連續的幾個 list」，掃描它們的壓縮碼取前 rerank 名，
      再用原始 float32 向量精排取 top-k。
        - labels：每個類別一個 list（存 row id）。
        - update_date_ts：向量依時間排序後每 chunk 筆一個 list（存時間位置）；
          range = 連續的 lists，兩端不完整的 list 用 IDSelectorRange(lo, hi) 排除區間外的列。
      壓縮碼預設是 4-bit PQ fast-scan（pq_m=128：每筆 64 bytes，SIMD 查表，單執行緒每列約
      2–4 ns），也可選 SQ8（每筆 384 bytes，約 20 ns／列）。掃描的是「全部」符合的列，
      誤差只來自壓縮；在 20 萬筆子集上，精確 top-10 在 PQ 粗排中最深約第 350 名，
      所以取前 512 名精排後 recall 幾乎為 1。
    * exact_below 預設 1024：符合筆數不到 rerank 的兩倍時，直接精確算比「掃描 + 精排 512 列」便宜。
    * 為什麼不在單一 query 內平行：harness 每個 query 都先跑 Exact，OpenBLAS 的執行緒
      還在 spin，此時 OpenMP 平行掃描會慢 10–100 倍（開發紀錄 partc/NOTES.md 有量測）。
    * 為什麼不用 HNSW／k-means 分群剪枝：這份資料的 embedding 鄰居很不集中，
      HNSW efSearch=512 在 20 萬筆上 range recall 只有 0.988，分群探測 25% 也只有 0.988；
      全掃壓縮碼在相近時間下 recall ≈ 1（partc/analyze_range_paths.py）。

  記憶體（全量 2.1M x 384，pq_m=128：每筆 64 bytes 碼 + 8 bytes id）：
    labels 倒排表約 3.58M 筆 ≈ 0.26 GB；時間倒排表約 2.14M 筆 ≈ 0.15 GB；
    排序索引約 34 MB。合計約 0.45 GB（SQ8 則約 2.3 GB）。build 時另有約 1 GB 暫存。
"""

import time

import faiss
import numpy as np

AND_KEYS = ("and", "must")
OR_KEYS = ("or", "should")
NOT_KEYS = ("not", "must_not")
LOWER_OPS = {"gt": "right", "gte": "left"}      # 下界：第一個「符合」的位置
UPPER_OPS = {"lt": "left", "lte": "right"}      # 上界：第一個「不符合」的位置
EMPTY = np.empty(0, dtype=np.int64)


def _is_number(x):
    """與 harness 相同：int／float 但不含 bool。"""
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _single_leaf(cond):
    """把只含一個葉節點的 condition 拆成 (field, rule)；其他形狀回 None（走退回路線）。

    接受：{"and": [leaf]}、{"must": leaf}、{field: {op: body}}、{"key": field, op: body}。
    rule 只能有一個運算（match 或 range），多個運算或多個條件都交給退回路線。
    """
    if not isinstance(cond, dict) or not cond:
        return None
    if "key" in cond:                            # Qdrant 風格：harness 只看 key 以外的項目
        rule = {op: body for op, body in cond.items() if op != "key"}
        return (cond["key"], rule) if len(rule) == 1 else None
    if len(cond) != 1:
        return None
    (key, val), = cond.items()
    if key in AND_KEYS:
        items = val if isinstance(val, list) else [val]
        return _single_leaf(items[0]) if len(items) == 1 else None
    if key in OR_KEYS or key in NOT_KEYS:
        return None
    if not isinstance(val, dict) or len(val) != 1:
        return None
    return key, val


class FilterRouter:
    """依符合筆數選路線：小集合精確計算，其餘全掃連續倒排表的壓縮碼後精排。"""

    def __init__(self, codec="pq", pq_m=128, rerank=512, exact_below=1024, chunk=4096,
                 train_points=200_000, seed=1234,
                 ivf_fields=("labels",), range_fields=("update_date_ts",), name=None):
        self.codec = codec                      # "pq"：4-bit PQ fast-scan；"sq8"：8-bit 純量量化
        self.pq_m = pq_m                        # PQ 子空間數（d 要能整除；每筆碼 pq_m/2 bytes）
        self.rerank = rerank                    # 壓縮碼粗排取前幾名再用 float32 精排
        self.exact_below = exact_below          # 符合筆數 <= 此值：直接精確計算
        self.chunk = chunk                      # 時間倒排表每個 list 的筆數
        self.train_points, self.seed = train_points, seed
        self.gather_max = 65_536                # 沒建倒排表的 posting 超過此筆數就交給 harness 分塊算
        self.ivf_fields = tuple(ivf_fields)     # 每個值建一個 list 的 keyword 欄位
        self.range_fields = tuple(range_fields)  # 建排序索引與時間倒排表的數值欄位
        self.name = name or (f"FilterRouter({codec}{pq_m if codec == 'pq' else ''},"
                             f"R={rerank},ex<={exact_below})")

    # ------------------------------------------------------------------ build（不計時）
    def build(self, ctx):
        t0 = time.perf_counter()
        self.ctx = ctx
        self.X = ctx.X
        self.n, self.d = ctx.X.shape
        self.payload = ctx.payload
        self.fmetric = ctx.faiss_metric()
        self._keep = []                          # 保留 faiss 物件的 Python 參照，避免被回收

        # 壓縮碼的訓練樣本（PQ 的子空間 k-means 或 SQ8 的每維 min/max）
        rng = np.random.default_rng(self.seed)
        m = min(self.n, self.train_points)
        self.train_x = self.X[np.sort(rng.choice(self.n, m, replace=False))]

        self.kw_lists, self.kw_index = {}, {}
        self.ranges = {}
        self.degraded = False
        try:
            for field in self.ivf_fields:
                inv = self.payload.inverted.get(field)
                if inv:
                    self._build_keyword_ivf(field, inv)
            for field in self.range_fields:
                col = self.payload.numeric.get(field)
                if col is not None:
                    self._build_range(field, col)
        except Exception as e:                   # noqa: BLE001  建索引就失敗（faiss 版本缺功能、記憶體不足…）
            # 不讓整個 benchmark 中斷：丟掉 faiss 索引，只保留 filter 層，查詢改走精確路線
            print(f"  [{self.name}] index build failed: {type(e).__name__}: {e}", flush=True)
            self._keep, self.kw_index = [], {}
            self.build_filter_only(self.payload)
            self.degraded = True
        del self.train_x
        if not self.degraded:
            self._self_test()
        print(f"  [{self.name}] build {time.perf_counter() - t0:.1f}s"
              + ("  (faiss 功能不足，改用精確路線)" if self.degraded else ""), flush=True)

    def _self_test(self):
        """build 後用幾個查詢跑一次快速路線；若這版 faiss 缺功能而丟例外或回傳不合格的 id，
        就把 degraded 設為 True，之後的查詢改走「快速 filter + 精確計算」（慢但正確）。"""
        rng = np.random.default_rng(self.seed)
        conds = []
        for field, spans in self.kw_lists.items():
            v = max(spans, key=lambda x: len(self.payload.inverted[field][x]))
            conds.append({"and": [{field: {"match": {"value": v}}}]})
        for field, info in self.ranges.items():
            vals = info["vals"]
            a, b = np.sort(rng.integers(0, info["m"], 2))
            conds.append({"and": [{field: {"range": {"gte": float(vals[a]), "lt": float(vals[b])}}}]})
        try:
            for c in conds:
                ok = set(self.eligible_rows(c).tolist())
                for r in rng.integers(0, self.n, 2):
                    out = self.search(np.ascontiguousarray(self.X[r]), c, 10)
                    if len(out) != min(10, len(ok)) or not set(out) <= ok:
                        raise RuntimeError("self-test returned invalid ids")
        except Exception as e:                   # noqa: BLE001  任何失敗都退回精確路線
            print(f"  [{self.name}] self-test failed: {type(e).__name__}: {e}", flush=True)
            self.degraded = True

    def _build_ivf(self, nlist, batches):
        """建 IVF 並依 batches 產生的 (向量, ids, list 編號) 加入；lists 由我們指定，
        查詢一律用 search_preassigned（不使用 coarse quantizer）。"""
        quantizer = faiss.IndexFlat(self.d, self.fmetric)
        quantizer.add(np.zeros((nlist, self.d), dtype=np.float32))
        self._keep.append(quantizer)
        if self.codec == "sq8":
            index = faiss.IndexIVFScalarQuantizer(quantizer, self.d, nlist,
                                                  faiss.ScalarQuantizer.QT_8bit, self.fmetric, False)
        else:
            index = faiss.IndexIVFPQ(quantizer, self.d, nlist, self.pq_m, 4, self.fmetric)
            index.by_residual = False
        index.train(self.train_x)
        for vecs, ids, lists in batches:
            vecs = np.ascontiguousarray(vecs, dtype=np.float32)
            ids = np.ascontiguousarray(ids, dtype=np.int64)
            lists = np.ascontiguousarray(lists, dtype=np.int64)
            index.add_core(len(ids), faiss.swig_ptr(vecs), faiss.swig_ptr(ids), faiss.swig_ptr(lists))
        if self.codec != "sq8":
            # 轉成 fast-scan 版本（碼重新打包成 32 筆一塊，用 SIMD 查表）
            index = faiss.IndexIVFPQFastScan(index)
        index.parallel_mode = 0                  # 單一 query 單執行緒
        return index

    def _build_keyword_ivf(self, field, inv):
        values = [v for v, rows in inv.items() if len(rows) > self.exact_below]
        if not values:
            return
        spans = {v: i for i, v in enumerate(values)}       # 值 -> list 編號
        batches = ((self.X[inv[v]], inv[v], np.full(len(inv[v]), i)) for v, i in spans.items())
        self.kw_index[field] = self._build_ivf(len(values), batches)
        self.kw_lists[field] = spans

    @staticmethod
    def _sorted_index(col):
        """有值（非 NaN）的 rows 依數值穩定排序：回傳 perm（位置 -> row）與遞增的數值。"""
        valid = np.flatnonzero(~np.isnan(col))
        order = np.argsort(col[valid], kind="stable")
        perm = valid[order].astype(np.int64)
        return perm, np.ascontiguousarray(col[perm])

    def build_filter_only(self, payload):
        """只建 filter 層（不需要向量）；給 partc/check_filter.py 驗證用。"""
        self.payload = payload
        self.kw_lists, self.ranges = {}, {}
        for field in self.range_fields:
            col = payload.numeric.get(field)
            if col is not None:
                perm, vals = self._sorted_index(col)
                self.ranges[field] = {"perm": perm, "vals": vals, "m": len(perm)}

    def _build_range(self, field, col):
        perm, vals = self._sorted_index(col)
        m, ch = len(perm), self.chunk
        step = ch * max(1, 262_144 // ch)

        def batches():
            for s in range(0, m, step):
                pos = np.arange(s, min(s + step, m), dtype=np.int64)
                yield self.X[perm[pos]], pos, pos // ch

        index = self._build_ivf(max(1, (m + ch - 1) // ch), batches())
        self.ranges[field] = {"perm": perm, "vals": vals, "index": index, "m": m}


    # ------------------------------------------------------------------ filter 層
    def plan(self, cond):
        """把 condition 轉成搜尋計畫；None 代表形狀不認得，要走 mask 退回路線。

        回傳 ("rows", ids)、("kw", field, value, count)、("range", field, lo, hi) 之一。
        遇到奇怪的輸入（unhashable 欄位名、超出 float 範圍的界限…）也回 None，
        交給 harness 的參考實作處理，行為與 Exact 完全相同。
        """
        try:
            return self._plan(cond)
        except (TypeError, ValueError, OverflowError):
            return None

    def _plan(self, cond):
        leaf = _single_leaf(cond)
        if leaf is None:
            return None
        field, rule = leaf
        (op, body), = rule.items()
        if not isinstance(body, dict):
            return None
        if op == "match":
            if set(body) != {"value"}:
                return None
            inv = self.payload.inverted.get(field)
            if inv is None:
                # 欄位不存在或沒有可索引的值：與 harness 相同，沒有任何 row 符合
                return ("rows", EMPTY)
            value = body["value"]
            try:
                rows = inv.get(value)
            except TypeError:                    # unhashable 的值
                return ("rows", EMPTY)
            if rows is None:
                return ("rows", EMPTY)
            spans = self.kw_lists.get(field)
            if spans is not None and len(rows) > self.exact_below and value in spans:
                return ("kw", field, value, len(rows))
            return ("rows", rows)
        if op == "range":
            info = self.ranges.get(field)
            if info is None or not body or set(body) - set(LOWER_OPS) - set(UPPER_OPS):
                return None
            if not all(_is_number(b) for b in body.values()):
                return None
            vals = info["vals"]
            lo, hi = 0, info["m"]
            for name, bound in body.items():
                bound = float(bound)             # harness 也是用 float64 欄位和界限比較
                if bound != bound:               # NaN：任何比較都不成立
                    return ("rows", EMPTY)
                if name in LOWER_OPS:
                    lo = max(lo, int(np.searchsorted(vals, bound, side=LOWER_OPS[name])))
                else:
                    hi = min(hi, int(np.searchsorted(vals, bound, side=UPPER_OPS[name])))
            if lo >= hi:
                return ("rows", EMPTY)
            return ("range", field, lo, hi)
        return None

    def eligible_rows(self, cond):
        """快速 filter 的結果（遞增 int64 row ids）；給 partc/check_filter.py 驗證用。"""
        p = self.plan(cond)
        if p is None:
            return self.payload.eligible(cond)
        if p[0] == "rows":
            return np.sort(np.asarray(p[1], dtype=np.int64))
        if p[0] == "kw":
            return np.asarray(self.payload.inverted[p[1]][p[2]], dtype=np.int64)
        return np.sort(self.ranges[p[1]]["perm"][p[2]:p[3]])


    # ------------------------------------------------------------------ search 層（計時）
    def _exact_rows(self, rows, q, k):
        """在給定 rows 內精確取 top-k；分數高到低，同分時 row id 小的在前（同 harness）。"""
        if len(rows) == 0:
            return []
        s = self.ctx.scores_rows(rows, q)
        if len(rows) > k:
            keep = np.argpartition(-s, k - 1)[:k]
            rows, s = rows[keep], s[keep]
        return rows[np.lexsort((rows, -s))].tolist()

    def _scan(self, index, l0, l1, q, k, sel=None):
        """掃描 lists [l0, l1) 的壓縮碼，回傳粗排前 rerank 個 id（未精排）。"""
        nprobe = l1 - l0
        r = max(self.rerank, 2 * k + self.rerank // 2)   # k 很大時候選也要跟著加深
        lists = np.arange(l0, l1, dtype=np.int64)
        cdis = np.zeros(nprobe, dtype=np.float32)
        D = np.empty(r, dtype=np.float32)
        I = np.empty(r, dtype=np.int64)
        params = faiss.SearchParametersIVF(nprobe=nprobe, max_codes=0)
        if sel is not None:
            params.sel = sel
        index.search_preassigned_c(1, faiss.swig_ptr(q), r, faiss.swig_ptr(lists),
                                   faiss.swig_ptr(cdis), faiss.swig_ptr(D), faiss.swig_ptr(I),
                                   False, params)
        return I[I >= 0]

    def _search_range(self, field, lo, hi, q, k):
        info = self.ranges[field]
        if hi - lo <= self.exact_below:
            return self._exact_rows(info["perm"][lo:hi], q, k)
        ch = self.chunk
        l0, l1 = lo // ch, (hi - 1) // ch + 1
        sel = None
        if lo != l0 * ch or (hi != l1 * ch and hi != info["m"]):
            sel = faiss.IDSelectorRange(lo, hi, True)   # 兩端有不完整的 list：只收 [lo, hi)
        pos = self._scan(info["index"], l0, l1, q, k, sel)
        return self._exact_rows(info["perm"][pos], q, k)

    def search(self, query, conditions, k):
        if k <= 0:
            return []
        q = query
        if q.dtype != np.float32 or not q.flags.c_contiguous:
            q = np.ascontiguousarray(q, dtype=np.float32)
        p = self.plan(conditions)
        if p is None:                            # 不認得的形狀：harness 的 mask + 精確搜尋
            return self.ctx.exact_topk(self.payload.mask(conditions), q, k)
        if self.degraded and p[0] != "rows":     # faiss 功能不足：快速 filter + 分塊精確計算
            return self.ctx.exact_topk(self.eligible_rows(conditions), q, k)
        if p[0] == "rows":
            rows = p[1]
            if len(rows) > self.gather_max:      # 很大的 posting：交給 harness 分塊的 exact
                return self.ctx.exact_topk(rows, q, k)
            return self._exact_rows(rows, q, k)
        if p[0] == "kw":
            li = self.kw_lists[p[1]][p[2]]
            cand = self._scan(self.kw_index[p[1]], li, li + 1, q, k)
            return self._exact_rows(cand, q, k)
        return self._search_range(p[1], p[2], p[3], q, k)


METHODS = [
    FilterRouter(),
]
