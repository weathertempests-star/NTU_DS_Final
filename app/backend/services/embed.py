"""文字 → 查詢向量。

資料集的向量是 all-MiniLM-L6-v2 對標題的 embedding。若環境裝了 `sentence-transformers`
（選用，不在 requirements 的必要清單），就用同一個模型直接編碼查詢文字；沒有裝或載入失敗時回 None，
搜尋服務改用「錨點質心」：標題詞索引的前幾名命中論文的向量加權平均（pseudo-relevance feedback），
這條路線只用到已載入的向量，不需要任何額外套件。
"""
from __future__ import annotations

import os
import threading

import numpy as np

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
_model = None
_state = "idle"              # idle | ready | unavailable
_lock = threading.Lock()


def _load():
    global _model, _state
    with _lock:
        if _state != "idle":
            return
        if os.environ.get("SEARCH_ENCODER", "1") == "0":
            _state = "unavailable"
            return
        try:
            from sentence_transformers import SentenceTransformer
            _model = SentenceTransformer(MODEL_NAME, device="cpu")
            _state = "ready"
        except Exception:                       # noqa: BLE001  未安裝、沒有快取、離線…都退回錨點質心
            _state = "unavailable"


def encode(text: str) -> np.ndarray | None:
    """L2 正規化的 float32 查詢向量；編碼器不可用時回 None。"""
    _load()
    if _model is None:
        return None
    v = np.asarray(_model.encode([text], normalize_embeddings=True)[0], dtype=np.float32)
    return v if np.all(np.isfinite(v)) else None


def status() -> str:
    return _state
