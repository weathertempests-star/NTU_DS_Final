"""帳號端點：/auth/*（註冊、登入、登出、重設密碼、帳號設定、登入中的裝置）。邏輯見 accounts/users.py。

- 登入狀態放在 HttpOnly、SameSite=Strict 的 cookie（`session`，路徑 /api），前端 JavaScript 讀不到。
- 會改資料的請求只接受同源（`guard`）：cookie 會自動帶上，不能讓別的網站代替使用者送出。
- 沒登入不是錯誤：GET /auth/me 回 `{"user": null}`，其他既有功能都不需要登入。
"""
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from app.backend.accounts import users
from app.backend.accounts.users import AccountError

COOKIE = "session"


def guard(request: Request, response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        same = site in ("same-origin", "none")
    else:                                   # 沒有 Sec-Fetch-Site：舊瀏覽器、以 http 連區網 IP，或非瀏覽器（沒有 Origin）
        origin = request.headers.get("origin")
        same = origin is None or urlsplit(origin).netloc == request.headers.get("host")
    if not same:
        raise AccountError(403, "cross_origin", "只接受從本站送出的請求。")


def set_cookie(request: Request, response: Response, token: str, max_age: int | None) -> None:
    response.set_cookie(COOKIE, token, max_age=max_age, path="/api", httponly=True, samesite="strict",
                        secure=request.url.scheme == "https")


def optional_user(request: Request, response: Response) -> dict | None:
    token = request.cookies.get(COOKIE)
    user = users.session_user(token)
    if user and user["renew"] and user["remember"]:
        set_cookie(request, response, token, users.REMEMBER_MS // 1000)
    return user


def require_user(user: dict | None = Depends(optional_user)) -> dict:
    if user is None:
        raise AccountError(401, "auth_required", "請先登入。")
    return user


def _client(request: Request) -> str:
    return request.client.host if request.client else "?"


router = APIRouter(prefix="/auth", dependencies=[Depends(guard)])

# 長度上限只是擋掉過大的輸入；使用者看得到的規則與訊息在 accounts/users.py
Text = Field("", max_length=1000)


class Register(BaseModel):
    username: str = Text
    password: str = Text
    display_name: str = Text
    remember: bool = False


class Login(BaseModel):
    username: str = Text
    password: str = Text
    remember: bool = False


class Recover(BaseModel):
    username: str = Text
    recovery_code: str = Text
    new_password: str = Text


class Profile(BaseModel):
    display_name: str = Text


class ChangePassword(BaseModel):
    current_password: str = Text
    new_password: str = Text


class Confirm(BaseModel):
    password: str = Text


def _sign_in(request: Request, response: Response, user: dict, remember: bool) -> dict:
    users.close_session(request.cookies.get(COOKIE))        # 換帳號登入時，舊的 session 不留著
    token, max_age = users.open_session(user["id"], remember, request.headers.get("user-agent"))
    set_cookie(request, response, token, max_age)
    return users.public(user)


@router.get("/me")
def me(user: dict | None = Depends(optional_user)) -> dict:
    return {"user": users.public(user) if user else None}


@router.post("/register", status_code=201)
def register(req: Register, request: Request, response: Response) -> dict:
    """建立帳號並登入。recovery_code 只回傳這一次。"""
    user, code = users.register(req.username, req.password, req.display_name)
    return {"user": _sign_in(request, response, user, req.remember), "recovery_code": code}


@router.post("/login")
def login(req: Login, request: Request, response: Response) -> dict:
    user = users.authenticate(req.username, req.password, _client(request))
    return {"user": _sign_in(request, response, user, req.remember)}


@router.post("/logout")
def logout(request: Request, response: Response) -> dict:
    users.close_session(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/api", httponly=True, samesite="strict")
    return {"ok": True}


@router.post("/recover")
def recover(req: Recover, request: Request, response: Response) -> dict:
    """用救援碼重設密碼並登入；回傳新的救援碼，舊的作廢。"""
    user, code = users.recover(req.username, req.recovery_code, req.new_password, _client(request))
    return {"user": _sign_in(request, response, user, False), "recovery_code": code}


@router.patch("/me")
def update_profile(req: Profile, user: dict = Depends(require_user)) -> dict:
    return {"user": users.public(users.rename(user["id"], req.display_name))}


@router.post("/password")
def change_password(req: ChangePassword, request: Request, user: dict = Depends(require_user)) -> dict:
    n = users.change_password(user["id"], user["session_id"], req.current_password, req.new_password, _client(request))
    return {"signed_out": n}


@router.post("/recovery-code")
def renew_recovery_code(req: Confirm, request: Request, user: dict = Depends(require_user)) -> dict:
    return {"recovery_code": users.renew_recovery_code(user["id"], req.password, _client(request))}


@router.get("/sessions")
def list_sessions(user: dict = Depends(require_user)) -> list[dict]:
    return users.sessions(user["id"], user["session_id"])


@router.delete("/sessions")
def revoke_others(user: dict = Depends(require_user)) -> dict:
    """登出其他裝置，目前這個保留。"""
    return {"signed_out": users.revoke_others(user["id"], user["session_id"])}


@router.delete("/sessions/{session_id}")
def revoke(session_id: int, user: dict = Depends(require_user)) -> dict:
    users.revoke(user["id"], session_id)
    return {"signed_out": 1}


@router.post("/delete")
def delete_account(req: Confirm, request: Request, response: Response, user: dict = Depends(require_user)) -> dict:
    """刪除帳號與全部收藏，無法復原。"""
    users.delete_user(user["id"], req.password, _client(request))
    response.delete_cookie(COOKIE, path="/api", httponly=True, samesite="strict")
    return {"ok": True}
