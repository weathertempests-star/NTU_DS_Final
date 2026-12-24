"""帳號、登入與 session。

- 不收 email：只要帳號與密碼。沒有寄信功能，所以註冊時給一組救援碼，忘記密碼時用它重設（用過即換新）。
- 密碼或救援碼連續試錯會暫停：同一帳號＋同一來源 15 分鐘 5 次、同一來源 15 分鐘 50 次。
- session：勾選「保持登入」為 30 天，否則 12 小時沒有動作就失效；兩者都在使用時順延。
- 改密碼、重設密碼會登出其他裝置。
錯誤一律 raise AccountError（HTTPException），detail = {"code", "message", "field"}，message 直接顯示給使用者。
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata

from fastapi import HTTPException

from app.backend.accounts import security as sec
from app.backend.accounts.db import connect, now_ms

USERNAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{2,29}")
DISPLAY_MAX = 40
MAX_SESSIONS = 20

REMEMBER_MS = 30 * 24 * 3600 * 1000
IDLE_MS = 12 * 3600 * 1000
TOUCH_MS = 5 * 60 * 1000            # 最多每 5 分鐘更新一次「上次使用」，不必每個請求都寫資料庫

per_account = sec.AttemptLimiter(limit=5, window_s=15 * 60)
per_client = sec.AttemptLimiter(limit=50, window_s=15 * 60)


class AccountError(HTTPException):
    def __init__(self, status: int, code: str, message: str, field: str | None = None, headers: dict | None = None):
        super().__init__(status_code=status, detail={"code": code, "message": message, "field": field}, headers=headers)
        self.code = code


# ---------------------------------------------------------------- 檢查輸入

def _clean(username) -> str:
    return unicodedata.normalize("NFKC", str(username or "")).strip()


def _key(username) -> str:
    """比對帳號用：全形轉半形、不分大小寫。查帳號與計算嘗試次數必須用同一個鍵，否則換個寫法就能繞過上限。"""
    return _clean(username).casefold()


def _username(value: str) -> str:
    v = _clean(value)
    if not USERNAME_RE.fullmatch(v):
        raise AccountError(422, "bad_username", "帳號要 3–30 個字元，只能用英文字母、數字、底線、連字號與句點，且以字母或數字開頭。", "username")
    return v


def _display_name(value: str | None, fallback: str) -> str:
    v = " ".join("".join(c if unicodedata.category(c)[0] != "C" else " " for c in str(value or "")).split())
    if len(v) > DISPLAY_MAX:
        raise AccountError(422, "bad_display_name", f"顯示名稱最多 {DISPLAY_MAX} 個字。", "display_name")
    return v or fallback


def _new_password(value: str, username: str, field: str = "password") -> str:
    problem = sec.password_problem(str(value or ""), username)
    if problem:
        raise AccountError(422, "weak_password", problem, field)
    return value


def public(user) -> dict:
    return {"username": user["username"], "display_name": user["display_name"], "created_at": user["created_at"]}


def device_label(user_agent: str | None) -> str:
    """User-Agent → 「Chrome・Windows」；只存這個，不存原始字串。"""
    ua = user_agent or ""
    browser = next((name for mark, name in (("Edg", "Edge"), ("OPR", "Opera"), ("Firefox", "Firefox"), ("FxiOS", "Firefox"),
                                            ("CriOS", "Chrome"), ("Chrome", "Chrome"), ("Safari", "Safari")) if mark in ua), "")
    system = next((name for mark, name in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"),
                                           ("Mac OS", "macOS"), ("Linux", "Linux")) if mark in ua), "")
    return "・".join(x for x in (browser, system) if x) or "未知裝置"


# ---------------------------------------------------------------- 嘗試次數

class _Attempt:
    """一次密碼或救援碼驗證。失敗的次數留著，成功時清掉這個帳號的紀錄。"""

    def __init__(self, username: str, client: str):
        self.keys = (f"{_key(username)}|{client}", client)

    def __enter__(self):
        wait = per_client.acquire(self.keys[1])
        if not wait:
            wait = per_account.acquire(self.keys[0])
            if wait:
                per_client.release(self.keys[1])
        if wait:
            raise AccountError(429, "too_many_attempts", f"嘗試次數過多，請 {-(-wait // 60)} 分鐘後再試。",
                               headers={"Retry-After": str(wait)})
        return self

    def succeed(self) -> None:
        per_account.release(self.keys[0], all_hits=True)
        per_client.release(self.keys[1])

    def __exit__(self, *exc):
        return False


def _find(conn, username: str):
    return conn.execute("SELECT * FROM users WHERE username_key = ?", (_key(username),)).fetchone()


def _check_password(user_id: int, password: str, client: str, field: str = "password"):
    """已登入時再確認一次密碼（改密碼、刪除帳號等）；同樣受次數限制。"""
    with connect() as conn:
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        raise AccountError(401, "auth_required", "請先登入。")
    with _Attempt(user["username"], client) as attempt:
        if not sec.verify_password(str(password or ""), user["pw_hash"]):
            raise AccountError(403, "wrong_password", "密碼不正確。", field)
        attempt.succeed()
    return user


# ---------------------------------------------------------------- 註冊、登入、重設

def register(username: str, password: str, display_name: str | None = None) -> tuple[dict, str]:
    """建立帳號 → (user, 救援碼)。救援碼只在這時出現一次，資料庫只存雜湊。"""
    username = _username(username)
    name = _display_name(display_name, username)
    _new_password(password, username)
    code, now = sec.new_recovery_code(), now_ms()
    with connect() as conn:                         # 先查一次，帳號重複時不必白算雜湊
        if _find(conn, username):
            raise AccountError(409, "username_taken", "這個帳號已經有人使用。", "username")
    pw_hash = sec.hash_password(password)
    try:
        with connect(write=True) as conn:
            uid = conn.execute(
                "INSERT INTO users (username, username_key, display_name, pw_hash, recovery_hash, created_at, pw_changed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (username, _key(username), name, pw_hash, sec.recovery_hash(code), now, now)).lastrowid
            user = dict(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())
    except sqlite3.IntegrityError:                  # 兩個請求同時註冊同一個帳號
        raise AccountError(409, "username_taken", "這個帳號已經有人使用。", "username") from None
    return user, code


def authenticate(username: str, password: str, client: str) -> dict:
    """帳號密碼正確回傳 user；錯誤時不透露是帳號還是密碼不對。"""
    with _Attempt(username, client) as attempt:
        with connect() as conn:
            user = _find(conn, username)
        if user is None:
            sec.burn(str(password or ""))
            ok = False
        else:
            ok = sec.verify_password(str(password or ""), user["pw_hash"])
        if not ok:
            raise AccountError(401, "bad_credentials", "帳號或密碼不正確。")
        attempt.succeed()
    return dict(user)


def recover(username: str, recovery_code: str, new_password: str, client: str) -> tuple[dict, str]:
    """用救援碼重設密碼 → (user, 新的救援碼)；舊救援碼作廢，所有裝置登出。"""
    with _Attempt(username, client) as attempt:
        with connect() as conn:
            user = _find(conn, username)
        if user is None or not sec.hmac.compare_digest(sec.recovery_hash(str(recovery_code or "")), user["recovery_hash"]):
            raise AccountError(401, "bad_recovery", "帳號或救援碼不正確。")
        attempt.succeed()
    _new_password(new_password, user["username"], "new_password")
    code, pw_hash = sec.new_recovery_code(), sec.hash_password(new_password)
    with connect(write=True) as conn:
        done = conn.execute("UPDATE users SET pw_hash = ?, recovery_hash = ?, pw_changed_at = ? WHERE id = ? AND recovery_hash = ?",
                            (pw_hash, sec.recovery_hash(code), now_ms(), user["id"], user["recovery_hash"])).rowcount
        if not done:                                # 同一組救援碼被同時用了兩次
            raise AccountError(401, "bad_recovery", "帳號或救援碼不正確。")
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
    return dict(user), code


# ---------------------------------------------------------------- session

def open_session(user_id: int, remember: bool, user_agent: str | None) -> tuple[str, int | None]:
    """建立 session → (token, cookie 的 max_age 秒數；None = 關閉瀏覽器即失效)。"""
    token, now = sec.new_token(), now_ms()
    life = REMEMBER_MS if remember else IDLE_MS
    with connect(write=True) as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        conn.execute("INSERT INTO sessions (user_id, token_hash, device, remember, created_at, last_seen_at, expires_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (user_id, sec.token_hash(token), device_label(user_agent), int(remember), now, now, now + life))
        conn.execute("DELETE FROM sessions WHERE user_id = ? AND id NOT IN "
                     "(SELECT id FROM sessions WHERE user_id = ? ORDER BY last_seen_at DESC, id DESC LIMIT ?)",
                     (user_id, user_id, MAX_SESSIONS))
    return token, (REMEMBER_MS // 1000 if remember else None)


def session_user(token: str | None) -> dict | None:
    """cookie 的 token → user（另附 session_id、renew）；無效或過期回 None。

    renew：這次有順延期限，呼叫端要重送 cookie（保持登入的 30 天才會跟著順延）。
    """
    if not token:
        return None
    now, h = now_ms(), sec.token_hash(token)
    with connect() as conn:
        row = conn.execute("SELECT u.*, s.id AS session_id, s.remember, s.last_seen_at, s.expires_at "
                           "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?", (h,)).fetchone()
    if row is None or row["expires_at"] <= now:
        return None
    user = dict(row)
    user["renew"] = now - row["last_seen_at"] >= TOUCH_MS
    if user["renew"]:
        life = REMEMBER_MS if row["remember"] else IDLE_MS
        with connect(write=True) as conn:
            conn.execute("UPDATE sessions SET last_seen_at = ?, expires_at = ? WHERE id = ?", (now, now + life, row["session_id"]))
    return user


def close_session(token: str | None) -> None:
    if token:
        with connect(write=True) as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (sec.token_hash(token),))


def sessions(user_id: int, current: int) -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT id, device, remember, created_at, last_seen_at FROM sessions "
                            "WHERE user_id = ? AND expires_at > ? ORDER BY id = ? DESC, last_seen_at DESC, id DESC",
                            (user_id, now_ms(), current)).fetchall()
    return [{"id": r["id"], "device": r["device"], "remember": bool(r["remember"]), "created_at": r["created_at"],
             "last_seen_at": r["last_seen_at"], "current": r["id"] == current} for r in rows]


def revoke(user_id: int, session_id: int) -> None:
    with connect(write=True) as conn:
        if not conn.execute("DELETE FROM sessions WHERE id = ? AND user_id = ?", (session_id, user_id)).rowcount:
            raise AccountError(404, "unknown_session", "這個裝置已經登出。")


def revoke_others(user_id: int, current: int) -> int:
    with connect(write=True) as conn:
        return conn.execute("DELETE FROM sessions WHERE user_id = ? AND id <> ?", (user_id, current)).rowcount


# ---------------------------------------------------------------- 管理

def rename(user_id: int, display_name: str) -> dict:
    with connect(write=True) as conn:
        user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:                            # 剛在別的裝置刪除帳號
            raise AccountError(401, "auth_required", "請先登入。")
        name = _display_name(display_name, user["username"])
        conn.execute("UPDATE users SET display_name = ? WHERE id = ?", (name, user_id))
    return {**dict(user), "display_name": name}


def change_password(user_id: int, session_id: int, current: str, new: str, client: str) -> int:
    """改密碼並登出其他裝置，回傳登出的數量。"""
    user = _check_password(user_id, current, client, "current_password")
    _new_password(new, user["username"], "new_password")
    if new == current:
        raise AccountError(422, "same_password", "新密碼與目前的密碼相同。", "new_password")
    pw_hash = sec.hash_password(new)
    with connect(write=True) as conn:
        conn.execute("UPDATE users SET pw_hash = ?, pw_changed_at = ? WHERE id = ?", (pw_hash, now_ms(), user_id))
        return conn.execute("DELETE FROM sessions WHERE user_id = ? AND id <> ?", (user_id, session_id)).rowcount


def renew_recovery_code(user_id: int, password: str, client: str) -> str:
    _check_password(user_id, password, client)
    code = sec.new_recovery_code()
    with connect(write=True) as conn:
        conn.execute("UPDATE users SET recovery_hash = ? WHERE id = ?", (sec.recovery_hash(code), user_id))
    return code


def delete_user(user_id: int, password: str, client: str) -> None:
    """刪除帳號與它的 session、收藏、清單（外鍵 ON DELETE CASCADE）。"""
    _check_password(user_id, password, client)
    with connect(write=True) as conn:
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
