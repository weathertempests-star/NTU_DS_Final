"""搜尋引擎介面與註冊表。

所有引擎實作 `SearchEngine.search(query, flt, k) -> SearchResult`。
`get_engine(name)` 依名稱回傳行程內共用的引擎實例：
- "exact"：filtered exact top-k（recall = 1，既有端點的預設）；
- "router"：filtered ANN（Part C 的 FilterRouter + selectivity-aware 路由，見 engine/router.py）。
其他引擎用 `register_engine(name, factory)` 加上即可，不必改這個檔案。
"""
from __future__ import annotations

import importlib
import threading
from dataclasses import dataclass
from typing import Callable, Protocol

import numpy as np


@dataclass
class SearchResult:
    rows: np.ndarray      # int64，依分數由高到低（同分時 row id 小的在前）
    scores: np.ndarray    # float32，cosine 相似度
    eligible: int         # 符合 filter 的筆數
    latency_ms: float     # 含計算 filter 的時間
    engine: str


class SearchEngine(Protocol):
    name: str

    def search(self, query: np.ndarray, flt: dict | None, k: int) -> SearchResult: ...


# 名稱 → 工廠；字串形式 "module:attr" 會在第一次用到時才 import（避免循環相依）
_FACTORIES: dict[str, Callable[[], SearchEngine] | str] = {
    "exact": "app.backend.engine.exact:ExactEngine",
    "router": "app.backend.engine.router:RouterEngine",
}
_INSTANCES: dict[str, SearchEngine] = {}
_LOCK = threading.Lock()


def register_engine(name: str, factory: Callable[[], SearchEngine] | str) -> None:
    """註冊（或取代）一個引擎；factory 是無參數的建構函式或 "module:attr" 字串。"""
    with _LOCK:
        _FACTORIES[name] = factory
        _INSTANCES.pop(name, None)


def available_engines() -> list[str]:
    return sorted(_FACTORIES)


def get_engine(name: str = "exact") -> SearchEngine:
    """依名稱取得引擎單例；未知名稱 raise ValueError。"""
    with _LOCK:
        if name in _INSTANCES:
            return _INSTANCES[name]
        factory = _FACTORIES.get(name)
        if factory is None:
            raise ValueError(f"unknown engine {name!r}; available: {sorted(_FACTORIES)}")
        if isinstance(factory, str):
            mod, _, attr = factory.partition(":")
            factory = getattr(importlib.import_module(mod), attr)
        engine = factory()
        _INSTANCES[name] = engine
        return engine
