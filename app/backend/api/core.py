"""基本端點：/health、/papers/{row}（WP2）。

端點用一般 def（非 async），FastAPI 會放進 threadpool 執行，第一次呼叫載入資料時不會卡住事件迴圈。
"""
from fastapi import APIRouter, HTTPException

from app.backend import config
from app.backend.data.store import get_store

router = APIRouter()


@router.get("/health")
def health() -> dict:
    """載入狀態與資料筆數；第一次呼叫會觸發載入資料。engine 是既有端點的預設引擎，engines 是可選的引擎。"""
    store = get_store()
    from app.backend.engine.base import available_engines
    return {"status": "ok", "n": store.n, "engine": "exact", "engines": available_engines(),
            "offline": bool(config.DEMO_OFFLINE)}


@router.get("/papers/{row}")
def paper(row: int) -> dict:
    """單篇論文（含摘要與 importance）。"""
    store = get_store()
    if not 0 <= row < store.n:
        raise HTTPException(status_code=404, detail=f"row {row} out of range [0, {store.n})")
    return store.paper(row, abstract=True)
