"""作者端點：/authors（姓名搜尋）、/authors/{id}、/papers/{row}/authors。

作者索引尚未建立時一律 503（前端據此隱藏作者功能）；索引由
`python -m app.backend.scripts.build_author_index` 建立。
"""
from fastapi import APIRouter, HTTPException, Query

from app.backend.data.authors import AuthorIndexMissing
from app.backend.services import authors as svc

router = APIRouter()


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except AuthorIndexMissing as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except IndexError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/authors")
def authors(q: str = Query(..., min_length=1, max_length=100, description="作者姓名，每個詞可只打前幾個字母"),
            limit: int = Query(8, ge=1, le=svc.MAX_LIMIT)) -> list[dict]:
    """[{"id","name","count","first_year","last_year","labels"}]，姓名相符程度優先，其次依篇數。"""
    return _call(svc.search, q, limit)


@router.get("/authors/{author_id}")
def author(author_id: str) -> dict:
    out = _call(svc.describe, None, author_id)
    if out is None:
        raise HTTPException(status_code=404, detail=f"unknown author {author_id!r}")
    return out


@router.get("/papers/{row}/authors")
def paper_authors(row: int) -> list[dict]:
    """論文的作者 [{"id" | null, "name", "count"}]；沒有作者資料時為空清單。"""
    return _call(svc.of_paper, row)
