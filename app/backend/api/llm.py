"""LLM 端點（WP6）：/llm/relations、/llm/shift、/llm/parse-query、/llm/related-work。

- 沒有 key 或離線（DEMO_OFFLINE=1）且快取未命中：HTTP 503 `{"detail": "llm_unavailable"}`，前端應隱藏 LLM 區塊。
- 其他失敗：拒答 502 `llm_refused`、輸出被截斷 502 `llm_truncated`、驗證兩次都失敗 502 `llm_invalid_output`、
  上游錯誤 502 `llm_api_error`、限流 503 `llm_rate_limited`、連線失敗 503 `llm_connection`。
- 每個回應都帶 `model` 與 `source`（"live" 或 "cache"）。
- row 超出範圍 404；參數不合法（篇數超過上限、空清單、語言不支援、轉變詞超過上限）422。
端點用一般 def，FastAPI 會放進 threadpool 執行。
"""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.backend.data.store import get_store
from app.backend.llm import tasks
from app.backend.llm.service import LLMError, LLMService, LLMUnavailable, get_service

router = APIRouter()

Lang = Literal["zh-TW", "en"]


class RelationsRequest(BaseModel):
    seed_row: int = Field(..., ge=0)
    rows: list[int] = Field(..., min_length=1, max_length=tasks.MAX_RELATION_ROWS)
    lang: Lang = "zh-TW"          # 理由的語言


Term = Annotated[str, Field(max_length=tasks.MAX_TERM_LEN)]


class ShiftTerms(BaseModel):
    """/timeline 回傳的 shift.terms：down = 前一年較突出的詞，up = 當年較突出的詞。只當 prompt 提示。"""
    down: list[Term] = Field(default_factory=list, max_length=tasks.MAX_TERMS)
    up: list[Term] = Field(default_factory=list, max_length=tasks.MAX_TERMS)


class ShiftRequest(BaseModel):
    entity_type: Literal["category", "author"] = "category"
    entity_id: str = Field(..., min_length=1, max_length=64)
    year: int
    prev_rows: list[int] = Field(..., min_length=1, max_length=tasks.MAX_SHIFT_ROWS)
    rows: list[int] = Field(..., min_length=1, max_length=tasks.MAX_SHIFT_ROWS)
    prev_year: int | None = None  # 省略時取 prev_rows 最常見的 v1 年份
    lang: Lang = "zh-TW"
    terms: ShiftTerms | None = None


class ParseQueryRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)


class RelatedWorkRequest(BaseModel):
    seed_row: int = Field(..., ge=0)
    rows: list[int] = Field(..., min_length=1, max_length=tasks.MAX_RW_ROWS)
    lang: Lang = "en"


def _check_rows(store, rows) -> None:
    for r in rows:
        if not 0 <= int(r) < store.n:
            raise HTTPException(status_code=404, detail=f"row {r} out of range [0, {store.n})")


def _author(store, author_id: str) -> dict | None:
    from app.backend.data.authors import AuthorIndexMissing
    from app.backend.services.authors import describe
    try:
        return describe(store, author_id)
    except AuthorIndexMissing as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


def _run(fn, *args, **kwargs) -> dict:
    """呼叫任務並把服務層的例外轉成 HTTP 錯誤。"""
    try:
        return fn(*args, **kwargs)
    except LLMUnavailable:
        raise HTTPException(status_code=503, detail="llm_unavailable")
    except LLMError as e:
        raise HTTPException(status_code=e.status, detail=f"llm_{e.kind}")


@router.post("/llm/relations")
def llm_relations(req: RelationsRequest, store=Depends(get_store),
                  service: LLMService = Depends(get_service)) -> dict:
    """候選與種子的關係標籤：`{"results":[{"row","relation","reason"}],"model","source"}`。"""
    _check_rows(store, [req.seed_row, *req.rows])
    if not tasks.unique_rows(req.rows, exclude=req.seed_row):
        raise HTTPException(status_code=422, detail="rows must contain at least one row other than seed_row")
    return _run(tasks.relations, service, store, req.seed_row, req.rows, req.lang)


@router.post("/llm/shift")
def llm_shift(req: ShiftRequest, store=Depends(get_store),
              service: LLMService = Depends(get_service)) -> dict:
    """轉向點解說（轉變卡）：`{"headline","before","after","continuing","cited_rows","summary","prev_year","year",
    "model","source"}`。各點為 `{"point","cites"}`，cites 與 summary 內的 [k] 都指 cited_rows 第 k 筆（1 起算）。"""
    _check_rows(store, [*req.prev_rows, *req.rows])
    # rows 會扣掉與 prev_rows 重複的列；扣完是空的就沒有「後一年」可比（否則白呼叫兩次 API 又快取一份不合格的結果）
    if not set(req.rows) - set(req.prev_rows):
        raise HTTPException(status_code=422, detail="rows must contain at least one row not in prev_rows")
    author = None
    if req.entity_type == "author":
        info = _author(store, req.entity_id)
        if info is None:
            raise HTTPException(status_code=404, detail=f"unknown author {req.entity_id!r}")
        author = info["name"]
    return _run(tasks.shift, service, store, req.entity_id, req.year, req.prev_rows, req.rows,
                req.prev_year, req.lang, req.terms.model_dump() if req.terms else None, author)


@router.post("/llm/parse-query")
def llm_parse_query(req: ParseQueryRequest, store=Depends(get_store),
                    service: LLMService = Depends(get_service)) -> dict:
    """自然語言 → `{"entity_type","entity_id","year_from","year_to","query_text","model","source"}`。"""
    if not req.text.strip():
        raise HTTPException(status_code=422, detail="text is empty")
    return _run(tasks.parse_query, service, store, req.text)


@router.post("/llm/related-work")
def llm_related_work(req: RelatedWorkRequest, store=Depends(get_store),
                     service: LLMService = Depends(get_service)) -> dict:
    """related-work 草稿：`{"paragraph","references":[{"n","row","citation"}],"groups":[{"name","cites"}],
    "model","source"}`；groups 的 cites 與 references[].n 同一套編號（2–4 組，模型沒給好時為空清單）。"""
    _check_rows(store, [req.seed_row, *req.rows])
    if not tasks.unique_rows(req.rows, exclude=req.seed_row):
        raise HTTPException(status_code=422, detail="rows must contain at least one row other than seed_row")
    return _run(tasks.related_work, service, store, req.seed_row, req.rows, req.lang)
