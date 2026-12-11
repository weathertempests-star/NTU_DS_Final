"""OpenAlex 端點（batch2 C3）：/openalex/coverage、/openalex/enrich。

- `GET /openalex/coverage?labels=cs.CL,cs.CV`：各類別（any-label）的抓取覆蓋率；未知類別略過。
  不需要載入向量（直接讀 labels_* 與 openalex.sqlite 的快照，最多 30 秒更新一次）。
- `POST /openalex/enrich`：body `{"rows": [int], "seed_row": int | null}`。缺資料的 row 即時查免費 DOI 端點，
  寫入離線表後回 importance、evidence。rows 為空或超過 60 筆 422；row 超出範圍 404。
端點用一般 def，FastAPI 會放進 threadpool 執行（enrich 的網路階段最多約 12 秒）。
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.backend.data.store import get_store
from app.backend.openalex import live
from app.backend.openalex import store as oa_store

router = APIRouter()

MAX_LABELS = 200


class EnrichRequest(BaseModel):
    rows: list[int] = Field(..., min_length=1, max_length=live.MAX_ROWS)
    seed_row: int | None = None


@router.get("/openalex/coverage")
def coverage(labels: str = Query("", max_length=4000, description="逗號分隔的類別，例如 cs.CL,cs.CV")) -> dict:
    """`{"labels": {"cs.CL": {"total","fetched","ok","coverage"}}}`；fetched = ok + not_found。"""
    labs = list(dict.fromkeys(s.strip() for s in labels.split(",") if s.strip()))
    if len(labs) > MAX_LABELS:
        raise HTTPException(status_code=422, detail=f"at most {MAX_LABELS} labels")
    return {"labels": oa_store.label_coverage(labs)}


@router.post("/openalex/enrich")
def enrich(req: EnrichRequest, store=Depends(get_store)) -> dict:
    """`{"importance": {row: …}, "evidence": {row: …} | null, "fetched": int, "offline": bool}`。"""
    for r in [*req.rows, *([] if req.seed_row is None else [req.seed_row])]:
        if not 0 <= r < store.n:
            raise HTTPException(status_code=404, detail=f"row {r} out of range [0, {store.n})")
    return live.enrich(req.rows, req.seed_row, store.arxiv_id)
