"""收藏用的查詢端點，不需要登入：訪客的收藏存在瀏覽器，內容與推薦照樣向這裡查。

POST /saved/resolve：(kind, key) → 顯示用的內容（見 accounts/library.py）。
POST /saved/recommend：以收藏的論文找相近的論文（見 services/recommend.py）。
"""
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.backend.accounts import library
from app.backend.services import recommend as svc

router = APIRouter(prefix="/saved")


class Ref(BaseModel):
    kind: Literal["paper", "author", "category", "search"]
    key: str = Field(..., min_length=1, max_length=1000)
    row: int | None = None


class ResolveRequest(BaseModel):
    items: list[Ref] = Field(..., max_length=200)


class RecommendRequest(BaseModel):
    seeds: list[int] = Field(..., min_length=1, max_length=svc.MAX_SEEDS)
    exclude: list[int] = Field(default_factory=list, max_length=svc.MAX_EXCLUDE)
    category: str | None = None
    year_from: int | None = Field(None, ge=1900, le=2100)
    year_to: int | None = Field(None, ge=1900, le=2100)
    k: int = Field(20, ge=1, le=svc.MAX_K)
    engine: str | None = None


@router.post("/resolve")
def resolve(req: ResolveRequest) -> dict:
    """{"items": [內容 | null]}，順序與輸入相同。"""
    return {"items": library.resolve([it.model_dump() for it in req.items])}


@router.post("/recommend")
def recommend(req: RecommendRequest) -> dict:
    try:
        return svc.recommend(req.seeds, exclude=req.exclude, category=req.category or None, year_from=req.year_from,
                             year_to=req.year_to, k=req.k, engine=req.engine)
    except IndexError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
