"""收藏端點：/library/*，都需要登入（未登入 401 auth_required；訪客的收藏由前端存在瀏覽器）。

邏輯與資料格式見 accounts/library.py；顯示用的標題、作者等內容用 POST /saved/resolve 取得。
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.backend.accounts import library as lib
from app.backend.api.auth import guard, require_user
from app.backend.api.saved import Ref
from app.backend.data.authors import AuthorIndexMissing

router = APIRouter(prefix="/library", dependencies=[Depends(guard)])

IMPORT_MAX = 2000


class Item(Ref):
    note: str | None = Field(None, max_length=10_000)
    lists: list[int] | None = Field(None, max_length=lib.MAX_LISTS)
    saved_at: int | None = Field(None, ge=0)
    create: bool = True


class Refs(BaseModel):
    items: list[Ref] = Field(..., min_length=1, max_length=lib.MAX_ITEMS)


class ListName(BaseModel):
    name: str = Field("", max_length=1000)


class Assign(Refs):
    add: bool = True


class ImportItem(Ref):
    note: str | None = Field(None, max_length=10_000)
    lists: list[str] = Field(default_factory=list, max_length=lib.MAX_LISTS)
    saved_at: int | None = Field(None, ge=0)


class Import(BaseModel):
    items: list[ImportItem] = Field(..., max_length=IMPORT_MAX)
    lists: list[str] = Field(default_factory=list, max_length=lib.MAX_LISTS)


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except AuthorIndexMissing as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


@router.get("")
def load(user: dict = Depends(require_user)) -> dict:
    """{"items": [{"kind","key","row","label","note","saved_at","lists"}], "lists": [{"id","name","created_at"}]}"""
    return lib.load(user["id"])


@router.put("/items")
def put(req: Item, user: dict = Depends(require_user)) -> dict:
    """新增或更新一筆收藏；沒給的欄位（note、lists）維持原值。create = false 時只更新已收藏的，不在就回 409 item_removed。"""
    return _call(lib.put, user["id"], req.kind, req.key, row=req.row, note=req.note, lists=req.lists, saved_at=req.saved_at,
                 create=req.create)


@router.post("/items/remove")
def remove(req: Refs, user: dict = Depends(require_user)) -> dict:
    return {"removed": lib.remove(user["id"], [(it.kind, it.key) for it in req.items])}


@router.post("/lists", status_code=201)
def create_list(req: ListName, user: dict = Depends(require_user)) -> dict:
    return lib.create_list(user["id"], req.name)


@router.patch("/lists/{list_id}")
def rename_list(list_id: int, req: ListName, user: dict = Depends(require_user)) -> dict:
    return lib.rename_list(user["id"], list_id, req.name)


@router.delete("/lists/{list_id}")
def delete_list(list_id: int, user: dict = Depends(require_user)) -> dict:
    lib.delete_list(user["id"], list_id)
    return {"ok": True}


@router.post("/lists/{list_id}/items")
def assign(list_id: int, req: Assign, user: dict = Depends(require_user)) -> dict:
    return {"changed": lib.assign(user["id"], list_id, [(it.kind, it.key) for it in req.items], req.add)}


@router.post("/import")
def import_items(req: Import, user: dict = Depends(require_user)) -> dict:
    """併入訪客收藏或匯入檔案；回傳 {"added","updated","skipped"}，併入後的內容用 GET /library 取得。"""
    return _call(lib.merge, user["id"], [it.model_dump() for it in req.items], req.lists)
