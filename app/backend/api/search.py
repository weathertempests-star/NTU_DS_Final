"""文字搜尋端點：POST /search（模糊標題比對 + filtered ANN，見 services/search.py）。

body：`{"text", "category": null, "year_from": null, "year_to": null, "k": 20, "engine": null}`；
engine 省略時用 "router"（filtered ANN，見 engine/router.py）。參數不合法 422；標題索引還沒建 503
`search_index_missing`（執行 `python -m app.backend.scripts.build_title_index`）。

GET /search/status：標題索引、router 索引與編碼器的狀態；也會觸發 router 在背景建索引（warmup 用）。
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.backend.engine.lexical import SearchIndexMissing
from app.backend.services import search as svc

router = APIRouter()


class SearchRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=svc.MAX_TEXT)
    category: str | None = None
    year_from: int | None = Field(None, ge=1900, le=2100)
    year_to: int | None = Field(None, ge=1900, le=2100)
    k: int = Field(20, ge=1, le=svc.MAX_K)
    engine: str | None = None


@router.post("/search")
def search(req: SearchRequest) -> dict:
    try:
        return svc.search(req.text, category=req.category or None, year_from=req.year_from,
                          year_to=req.year_to, k=req.k, engine=req.engine)
    except SearchIndexMissing:
        raise HTTPException(status_code=503, detail="search_index_missing")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/search/status")
def status() -> dict:
    from app.backend.engine.base import get_engine
    from app.backend.services import embed
    from app.backend.data.store import get_store
    from app.backend.engine.lexical import get_title_index
    try:
        title = {"status": "ready", **get_title_index(get_store()).meta}
    except SearchIndexMissing as e:
        title = {"status": "missing", "detail": str(e)}
    eng = get_engine(svc.default_engine())
    eng.ensure_started()
    return {"engine": eng.name, "title_index": title, "router": eng.info(), "encoder": embed.status()}
