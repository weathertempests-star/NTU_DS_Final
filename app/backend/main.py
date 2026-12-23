"""FastAPI 入口。自動掛上 app/backend/api/ 內每個定義了 `router` 的模組。

啟動：.venv/bin/uvicorn app.backend.main:app --port 8000

啟動後在背景預熱（APP_PREWARM=0 可關閉）：載入資料、標題索引、OpenAlex 快照，並開始建 router 引擎的
壓縮向量。不預熱時這些都落在第一個請求上（全量冷啟動可達數十秒）。預熱失敗不影響服務，請求時會再試。
"""
import importlib
import logging
import os
import pkgutil
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.backend import api as api_pkg

log = logging.getLogger("uvicorn.error")


def prewarm() -> None:
    import time
    t0 = time.perf_counter()
    steps = []
    try:
        from app.backend.data.store import get_store
        store = get_store()
        steps.append("data")
        try:
            from app.backend.engine.lexical import SearchIndexMissing, get_title_index
            get_title_index(store)
            steps.append("title index")
        except SearchIndexMissing:
            log.warning("prewarm: 標題索引不存在，文字搜尋會回 503；請執行 python -m app.backend.scripts.build_title_index")
        from app.backend.engine.base import get_engine
        eng = get_engine("router")
        if hasattr(eng, "ensure_started"):
            eng.ensure_started()
            steps.append("router (background)")
        from app.backend.openalex import store as oa
        oa.warm()
        steps.append("openalex snapshot")
        try:
            from app.backend.data.authors import AuthorIndexMissing, get_author_index
            get_author_index(store)
            steps.append("author index")
        except AuthorIndexMissing:
            log.warning("prewarm: 作者索引不存在，作者搜尋與作者時間軸會回 503；"
                        "請執行 python -m app.backend.scripts.build_author_index")
    except Exception as e:      # 預熱只是加速，失敗時請求會照常載入
        log.warning("prewarm failed after %s: %r", steps, e)
        return
    log.info("prewarm done in %.1fs: %s", time.perf_counter() - t0, ", ".join(steps))


@asynccontextmanager
async def lifespan(_app):
    if os.environ.get("APP_PREWARM", "1") != "0":
        threading.Thread(target=prewarm, name="prewarm", daemon=True).start()
    yield


app = FastAPI(title="Research Timeline Explorer", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

for mod in pkgutil.iter_modules(api_pkg.__path__):
    module = importlib.import_module(f"{api_pkg.__name__}.{mod.name}")
    if hasattr(module, "router"):
        app.include_router(module.router, prefix="/api")
