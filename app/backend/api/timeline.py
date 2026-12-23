"""時間軸端點（WP3；batch2 加 /timeline/compare）：/categories、/timeline、/timeline/compare、/timeline/representatives。

計算都在 app/backend/services/timeline.py；這裡只做參數檢查與錯誤碼轉換：
entity_type = category（entity_id 是類別名稱）或 author（entity_id 是 OpenAlex 作者 ID）；作者索引不存在 → 503。
未知 entity_type 或參數不合法 → 400；未知類別、作者或該年沒有論文 → 404；
text=title_abstract 但類別太大、又沒有預先建好的標題＋摘要詞表（只有 /timeline/compare）→ 409。
端點用一般 def，FastAPI 放進 threadpool 執行（第一次算排列檢定約數秒，不會卡住事件迴圈）。
"""
from fastapi import APIRouter, HTTPException, Query

from app.backend.data.authors import AuthorIndexMissing
from app.backend.services import terms as terms_svc
from app.backend.services import timeline as svc

router = APIRouter()


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except terms_svc.AbstractTableMissing as e:
        raise HTTPException(status_code=409, detail="abstract_terms_missing") from e
    except AuthorIndexMissing as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except svc.EntityNotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/categories")
def categories(q: str | None = Query(None, description="類別名稱子字串（不分大小寫）"),
               limit: int | None = Query(None, ge=1, le=1000)) -> list[dict]:
    """[{"label","count"}]，依篇數降冪。"""
    return _call(svc.categories, q, limit=limit)


@router.get("/timeline")
def timeline(entity_type: str = Query("category"), entity_id: str = Query(..., min_length=1),
             text: str = Query("title", pattern="^(title|title_abstract)$",
                               description="轉變詞的用詞依據：標題，或標題＋摘要")) -> dict:
    """逐年篇數、主題轉向強度（排列檢定 1,000 次）、轉向程度與轉變詞、時期、不完整年份標記。"""
    return _call(svc.timeline, entity_type, entity_id, text=text)


@router.get("/timeline/compare")
def compare(entity_type: str = Query("category"), entity_id: str = Query(..., min_length=1),
            a_from: int = Query(..., ge=1900, le=2100), a_to: int = Query(..., ge=1900, le=2100),
            b_from: int = Query(..., ge=1900, le=2100), b_to: int = Query(..., ge=1900, le=2100),
            text: str = Query("title", pattern="^(title|title_abstract)$")) -> dict:
    """兩段時間（a 較早、b 較晚）的轉變詞，每邊最多 5 個；a_to ≥ b_from 或某段少於 20 篇（作者 10 篇）→ 400。"""
    return _call(svc.compare, entity_type, entity_id, a_from, a_to, b_from, b_to, text=text)


@router.get("/timeline/representatives")
def representatives(entity_type: str = Query("category"), entity_id: str = Query(..., min_length=1),
                    year: int = Query(..., ge=1900, le=2100), k: int = Query(5, ge=1, le=50),
                    n_candidates: int = Query(20, ge=1, le=500), engine: str = Query("exact"),
                    rank_by: str = Query("importance", pattern="^(importance|similarity)$"),
                    abstract: bool = Query(False)) -> dict:
    """某年代表論文：重心查詢 → 前 n_candidates 筆 → 依重要程度重排 → 前 k 筆。"""
    return _call(svc.representatives, entity_type, entity_id, year, k=k, n_candidates=n_candidates,
                 engine=engine, rank_by=rank_by, abstract=abstract)
