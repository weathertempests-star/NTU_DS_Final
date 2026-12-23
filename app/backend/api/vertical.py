"""縱向查詢端點：POST /vertical（WP4）。

body：`{"seed_row", "scope": "all|category|author", "scope_value": null, "k": 10, "candidates": 30}`，
另可給 `"engine"`（預設 "exact"）。回傳格式見 docs/contracts/part-d.md 與 services/vertical.py。
端點用一般 def，FastAPI 會放進 threadpool 執行。
"""
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.backend.data.authors import AuthorIndexMissing
from app.backend.services import vertical as svc

router = APIRouter()


class VerticalRequest(BaseModel):
    seed_row: int = Field(..., ge=0)
    scope: Literal["all", "category", "author"] = "all"
    scope_value: str | None = None
    k: int = Field(10, ge=1, le=100)
    candidates: int = Field(30, ge=1, le=svc.MAX_CANDIDATES)
    engine: str = "exact"


@router.post("/vertical")
def vertical(req: VerticalRequest) -> dict:
    """種子論文的前人研究與後續發展兩欄；row 超出範圍 404，參數不合法 422。"""
    try:
        return svc.vertical(req.seed_row, scope=req.scope, scope_value=req.scope_value,
                            k=req.k, candidates=req.candidates, engine=req.engine)
    except IndexError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AuthorIndexMissing as e:
        raise HTTPException(status_code=503, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
