"""Filter 求值：Qdrant 風格的條件 → 符合的 row ids（遞增）。

語法（與課程 harness 相同，所有條件 AND）：
    {"and": [
      {"labels": {"match": {"value": "cs.CL"}}},            # 也接受 {"any": [...]}（任一類別）
      {"v1_ts": {"range": {"gt": 1402426697, "lt": 1500000000}}},
      {"authors": {"match": {"value": "A5075009432"}}},     # OpenAlex 作者 ID；需先建作者索引
      {"rows": {"match": {"any": [1, 2, 3]}}},
      {"not": {"rows": {"match": {"any": [7, 8]}}}}         # 排除；not 裡面可以是單一條件或 {"and": [...]}
    ]}

支援欄位：labels（keyword，用 CSR posting list）、v1_ts／update_date_ts（數值，gt/gte/lt/lte，
用預先排序的 argsort + searchsorted）、authors（作者索引的 posting list）、rows（明列的 row 集合）。數值缺值（−1）不符合任何範圍，
所以「not 範圍」會包含缺值的列（與 Qdrant 的 must_not 相同）。
不認得的欄位或運算子一律 raise ValueError。

求值方式：每個條件先估計筆數（posting 長度、searchsorted 區間長度、rows 長度都是 O(log N) 以內），
只把最小的條件展開成 row 陣列，其他條件改成對這些 rows 做逐筆檢查（searchsorted 判斷成員、
直接比較數值），避免展開百萬筆的大區間。
"""
from __future__ import annotations

import math
from numbers import Integral, Real

import numpy as np

NUMERIC_FIELDS = ("v1_ts", "update_date_ts")
RANGE_OPS = ("gt", "gte", "lt", "lte")
I64_LO, I64_HI = -(2 ** 62), 2 ** 62          # 夾住上下界，避免 int64 溢位


def _is_number(x) -> bool:
    return isinstance(x, Real) and not isinstance(x, bool) and not (isinstance(x, float) and math.isnan(x))


def _member(sorted_arr: np.ndarray, rows: np.ndarray) -> np.ndarray:
    """rows 中每個值是否出現在遞增陣列 sorted_arr 中（布林遮罩）。"""
    if len(sorted_arr) == 0 or len(rows) == 0:
        return np.zeros(len(rows), dtype=bool)
    idx = np.searchsorted(sorted_arr, rows)
    idx[idx == len(sorted_arr)] = len(sorted_arr) - 1
    return sorted_arr[idx] == rows


class _SetCond:
    """以遞增 row 陣列表示的條件（labels、rows）。"""

    def __init__(self, rows: np.ndarray):
        self._rows = rows

    def count(self) -> int:
        return len(self._rows)

    def rows(self) -> np.ndarray:
        return self._rows.astype(np.int64, copy=False)

    def test(self, rows: np.ndarray) -> np.ndarray:
        return _member(self._rows, rows)


class _RangeCond:
    """數值範圍；上下界都換成整數閉區間 [lo, hi]（欄位值都是整數，所以等價）。"""

    def __init__(self, store, field: str, spec: dict):
        if not isinstance(spec, dict) or not spec:
            raise ValueError(f"{field}.range must be a non-empty object")
        lo, hi = 0, I64_HI                     # lo 從 0 起：缺值（−1）永遠不符合
        empty = False
        for op, val in spec.items():
            if op not in RANGE_OPS:
                raise ValueError(f"unknown range operator {op!r} on {field}")
            if not _is_number(val):
                raise ValueError(f"{field}.range.{op} must be a number, got {val!r}")
            if not isinstance(val, Integral) and math.isinf(val):   # 只對非整數判斷；超大整數交給下方夾住
                # 下界 +inf 或上界 −inf → 空集合；下界 −inf、上界 +inf → 沒有限制
                if (op in ("gt", "gte")) == (val > 0):
                    empty = True
                continue
            if op == "gt":
                lo = max(lo, math.floor(val) + 1)
            elif op == "gte":
                lo = max(lo, math.ceil(val))
            elif op == "lt":
                hi = min(hi, math.ceil(val) - 1)
            else:  # lte
                hi = min(hi, math.floor(val))
        self.lo = int(min(max(lo, I64_LO), I64_HI))
        self.hi = int(min(max(hi, I64_LO), I64_HI))
        if empty:
            self.lo, self.hi = 1, 0             # 空區間；test() 也會全部回 False
        self.values = store.numeric(field)
        self.order, self.sorted_values = store.sorted_index(field)
        if self.lo > self.hi:
            self.a = self.b = 0
        else:
            self.a = int(np.searchsorted(self.sorted_values, self.lo, side="left"))
            self.b = int(np.searchsorted(self.sorted_values, self.hi, side="right"))
            self.b = max(self.a, self.b)

    def count(self) -> int:
        return self.b - self.a

    def rows(self) -> np.ndarray:
        sel = self.order[self.a:self.b]
        n = len(self.values)
        if len(sel) * 16 < n:                  # 小區間直接排序；大區間用遮罩（O(N)）
            return np.sort(sel).astype(np.int64, copy=False)
        mask = np.zeros(n, dtype=bool)
        mask[sel] = True
        return np.flatnonzero(mask).astype(np.int64, copy=False)

    def test(self, rows: np.ndarray) -> np.ndarray:
        v = self.values[rows]
        return (v >= self.lo) & (v <= self.hi)


class _NotCond:
    """否定：排除同時符合 conds 全部條件的列。"""

    def __init__(self, store, conds: list):
        self.n, self.conds = store.n, conds

    def count(self) -> int:
        """單一條件時是確切筆數；多個條件時是下界（只用來決定先展開哪個條件，不影響結果）。"""
        return self.n - min(c.count() for c in self.conds)

    def rows(self) -> np.ndarray:
        if len(self.conds) == 1:
            keep = np.ones(self.n, dtype=bool)
            keep[self.conds[0].rows()] = False
            return np.flatnonzero(keep).astype(np.int64, copy=False)
        rows = np.arange(self.n, dtype=np.int64)
        return rows[self.test(rows)]

    def test(self, rows: np.ndarray) -> np.ndarray:
        hit = np.ones(len(rows), dtype=bool)
        for c in self.conds:
            hit &= c.test(rows)
        return ~hit


def _parse_condition(store, field: str, spec) -> list:
    if not isinstance(spec, dict) or len(spec) != 1:
        raise ValueError(f"condition on {field!r} must have exactly one of 'match' or 'range'")
    (kind, body), = spec.items()

    if field == "labels":
        if kind != "match":
            raise ValueError(f"labels supports only 'match', got {kind!r}")
        if not isinstance(body, dict) or len(body) != 1:
            raise ValueError("labels.match must have exactly one of 'value' or 'any'")
        (op, val), = body.items()
        if op == "value":
            if not isinstance(val, str):
                raise ValueError("labels.match.value must be a string")
            return [_SetCond(store.label_rows(val))]
        if op == "any":
            if not isinstance(val, (list, tuple)) or not all(isinstance(v, str) for v in val):
                raise ValueError("labels.match.any must be a list of strings")
            parts = [store.label_rows(v) for v in set(val)]
            rows = np.unique(np.concatenate(parts)) if parts else np.empty(0, dtype=np.int32)
            return [_SetCond(rows)]
        raise ValueError(f"unknown labels.match operator {op!r}")

    if field == "authors":
        if kind != "match" or not isinstance(body, dict) or set(body) != {"value"} or not isinstance(body["value"], str):
            raise ValueError("authors supports only match.value with an author id")
        from app.backend.data.authors import get_author_index
        return [_SetCond(get_author_index(store).rows_of(body["value"]))]

    if field in NUMERIC_FIELDS:
        if kind != "range":
            raise ValueError(f"{field} supports only 'range', got {kind!r}")
        return [_RangeCond(store, field, body)]

    if field == "rows":
        if kind != "match":
            raise ValueError(f"rows supports only 'match', got {kind!r}")
        if not isinstance(body, dict) or len(body) != 1:
            raise ValueError("rows.match must have exactly one of 'value' or 'any'")
        (op, val), = body.items()
        if op == "value":
            val = [val]
        elif op != "any":
            raise ValueError(f"unknown rows.match operator {op!r}")
        if not isinstance(val, (list, tuple)) or not all(
                isinstance(v, Integral) and not isinstance(v, bool) for v in val):
            raise ValueError("rows.match values must be integers")
        val = [int(v) for v in val if 0 <= v < store.n]  # 不存在的 row 不可能符合；先濾掉，超大整數才不會讓 int64 溢位
        arr = np.unique(np.asarray(val, dtype=np.int64)) if val else np.empty(0, dtype=np.int64)
        return [_SetCond(arr)]

    raise ValueError(f"unknown filter field {field!r}")


def parse_filter(store, flt) -> list:
    """把 filter 轉成條件物件清單；None／{}／{"and": []} 回空清單（代表全部）。"""
    if flt is None:
        return []
    if not isinstance(flt, dict):
        raise ValueError("filter must be an object")
    conds = []
    for key, val in flt.items():
        if key == "and":
            if not isinstance(val, (list, tuple)):
                raise ValueError("'and' must be a list of conditions")
            for item in val:
                if not isinstance(item, dict):
                    raise ValueError("each condition must be an object")
                conds.extend(parse_filter(store, item))
        elif key == "not":
            inner = parse_filter(store, val) if isinstance(val, dict) else []
            if not inner:
                raise ValueError("'not' must be an object with at least one condition")
            conds.append(_NotCond(store, inner))
        else:                                   # 單一條件也可直接放在最外層
            conds.extend(_parse_condition(store, key, val))
    return conds


def eligible_rows(store, flt) -> np.ndarray | None:
    """符合 filter 的 row ids（int64、遞增）；沒有任何條件時回 None（代表全部 N 筆）。"""
    conds = parse_filter(store, flt)
    if not conds:
        return None
    conds.sort(key=lambda c: c.count())
    rows = conds[0].rows()
    for c in conds[1:]:
        if len(rows) == 0:
            break
        rows = rows[c.test(rows)]
    return rows
