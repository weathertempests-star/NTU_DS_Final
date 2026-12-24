"""帳號：註冊、登入、session、救援碼、次數限制、同源檢查、刪除帳號。

資料庫放在 tmp_path；scrypt 參數調低，測試才不會每次雜湊等 0.3 秒。
執行：.venv/bin/python -m pytest app/backend/tests/test_accounts.py -q
"""
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.backend import config
from app.backend.accounts import db, security, users
from app.backend.api import auth as api_auth

PW = "correct horse 42"
CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "USER_DATA_DIR", tmp_path / "users")
    monkeypatch.setattr(security, "SCRYPT", {"n": 16, "r": 8, "p": 1})
    users.per_account.reset()
    users.per_client.reset()
    a = FastAPI()
    a.include_router(api_auth.router, prefix="/api")
    yield a
    users.per_account.reset()
    users.per_client.reset()


@pytest.fixture
def client(app):
    return TestClient(app, headers={"user-agent": CHROME})


def register(c, username="ada", password=PW, **kw):
    return c.post("/api/auth/register", json={"username": username, "password": password, **kw})


def login(c, username="ada", password=PW, **kw):
    return c.post("/api/auth/login", json={"username": username, "password": password, **kw})


def me(c):
    return c.get("/api/auth/me").json()["user"]


def err(r):
    d = r.json()["detail"]
    return r.status_code, d["code"], d["field"]


# ---------------------------------------------------------------- 訪客與註冊

def test_guest_is_not_an_error_and_creates_no_database(client):
    r = client.get("/api/auth/me")
    assert r.status_code == 200 and r.json() == {"user": None}
    assert r.headers["cache-control"] == "no-store"
    assert not db.db_path().exists()
    assert err(client.get("/api/auth/sessions")) == (401, "auth_required", None)


def test_register_signs_in_and_stores_no_secrets(client):
    r = register(client, display_name="  Ada\n Lovelace ")
    assert r.status_code == 201
    body = r.json()
    assert body["user"]["username"] == "ada" and body["user"]["display_name"] == "Ada Lovelace"
    assert set(body["user"]) == {"username", "display_name", "created_at"}
    assert re.fullmatch(r"([0-9A-HJKMNP-TV-Z]{4}-){3}[0-9A-HJKMNP-TV-Z]{4}", body["recovery_code"])
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "samesite=strict" in cookie.lower() and "Path=/api" in cookie
    assert "max-age" not in cookie.lower() and "secure" not in cookie.lower()
    assert me(client)["username"] == "ada"

    token = client.cookies["session"]
    raw = b"".join(p.read_bytes() for p in db.db_path().parent.iterdir())
    for secret in (PW, token, body["recovery_code"], body["recovery_code"].replace("-", ""), CHROME):
        assert secret.encode() not in raw


def test_remember_and_secure_cookie(app):
    c = TestClient(app, base_url="https://testserver")
    cookie = register(c, remember=True).headers["set-cookie"].lower()
    assert "max-age=2592000" in cookie and "secure" in cookie


@pytest.mark.parametrize("name", ["ada", "ADA", " Ada ", "ａｄａ"])
def test_username_is_unique_ignoring_case_and_width(client, name):
    assert register(client).status_code == 201
    assert err(register(client, name)) == (409, "username_taken", "username")


@pytest.mark.parametrize("name", ["", "ab", "a" * 31, "ada lovelace", "愛達", "_ada", "ada@example.com", "ada/..", "ada\x00"])
def test_bad_usernames(client, name):
    assert err(register(client, name)) == (422, "bad_username", "username")


@pytest.mark.parametrize("pw", ["", "short7!", "password123", "PassWord123", "aaaaaaaaaa", "x" * 129, "lovelace"])
def test_weak_passwords(client, pw):
    assert err(register(client, "lovelace", pw)) == (422, "weak_password", "password")
    assert me(client) is None


def test_display_name_defaults_to_username_and_is_limited(client):
    assert register(client).json()["user"]["display_name"] == "ada"
    assert client.patch("/api/auth/me", json={"display_name": "愛達"}).json()["user"]["display_name"] == "愛達"
    assert me(client)["display_name"] == "愛達"
    assert client.patch("/api/auth/me", json={"display_name": "   "}).json()["user"]["display_name"] == "ada"
    assert err(client.patch("/api/auth/me", json={"display_name": "x" * 41})) == (422, "bad_display_name", "display_name")


def test_rename_after_the_account_is_gone(client):
    """在別的裝置刪除帳號時，改名的請求可能已經通過登入檢查。"""
    with pytest.raises(users.AccountError) as e:
        users.rename(10 ** 6, "Ada")
    assert (e.value.status_code, e.value.code) == (401, "auth_required")


def test_simultaneous_registration_creates_one_account(app):
    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(lambda _: register(TestClient(app)).status_code, range(8)))
    assert sorted(codes) == [201] + [409] * 7


# ---------------------------------------------------------------- 登入與次數限制

def test_login_errors_do_not_reveal_whether_the_account_exists(app, client):
    register(client)
    c = TestClient(app)
    wrong, unknown = login(c, password="nope nope"), login(c, "nobody")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() and wrong.json()["detail"]["field"] is None
    assert "set-cookie" not in wrong.headers
    assert login(c, " ADA ").status_code == 200 and me(c)["username"] == "ada"


def test_fullwidth_password_is_the_same_password(app, client):
    register(client, password="ｐａｓｓ word 42")
    assert login(TestClient(app), password="pass word 42").status_code == 200


def test_login_is_paused_after_five_failures(app, client, monkeypatch):
    register(client)
    c = TestClient(app)
    for name in ("ada", "ADA", "ａｄａ", " ada", "ada"):          # 換寫法也算同一個帳號
        assert login(c, name, "wrong password").status_code == 401
    r = login(c)                                                  # 密碼正確也要等
    assert err(r) == (429, "too_many_attempts", None) and 0 < int(r.headers["retry-after"]) <= 901
    assert "15 分鐘" in r.json()["detail"]["message"]
    assert login(c, "someone-else").status_code == 401            # 其他帳號不受影響
    t = security.time.monotonic
    monkeypatch.setattr(security.time, "monotonic", lambda: t() + 15 * 60 + 1)
    assert login(c).status_code == 200


def test_success_clears_failures(app, client):
    register(client)
    c = TestClient(app)
    for _ in range(3):
        for _ in range(4):
            assert login(c, password="wrong password").status_code == 401
        assert login(c).status_code == 200


def test_parallel_guesses_cannot_exceed_the_limit(app, client):
    register(client)
    with ThreadPoolExecutor(12) as ex:
        codes = list(ex.map(lambda _: login(TestClient(app), password="wrong password").status_code, range(12)))
    assert codes.count(401) == 5 and codes.count(429) == 7


def test_one_client_cannot_try_many_accounts(app, monkeypatch):
    monkeypatch.setattr(users.per_client, "limit", 6)
    c = TestClient(app)
    codes = [login(c, f"user{i}").status_code for i in range(8)]
    assert codes == [401] * 6 + [429] * 2


# ---------------------------------------------------------------- session

def test_logout_invalidates_the_token_on_the_server(app, client):
    register(client)
    token = client.cookies["session"]
    r = client.post("/api/auth/logout")
    assert r.status_code == 200 and "session" not in client.cookies
    thief = TestClient(app, cookies={"session": token})
    assert me(thief) is None
    assert client.post("/api/auth/logout").status_code == 200     # 沒登入時登出也不出錯


def test_sessions_can_be_listed_and_revoked(app, client):
    register(client)
    phone, tablet = TestClient(app, headers={"user-agent": IPHONE}), TestClient(app, headers={"user-agent": "curl/8"})
    assert login(phone, remember=True).status_code == login(tablet).status_code == 200
    rows = client.get("/api/auth/sessions").json()
    assert [(r["device"], r["current"], r["remember"]) for r in rows] == [
        ("Chrome・Windows", True, False), ("未知裝置", False, False), ("Safari・iPhone", False, True)]
    assert client.delete(f"/api/auth/sessions/{rows[2]['id']}").status_code == 200
    assert me(phone) is None and me(tablet) and me(client)
    assert client.delete("/api/auth/sessions").json() == {"signed_out": 1}
    assert me(tablet) is None and me(client)
    assert err(client.delete(f"/api/auth/sessions/{rows[1]['id']}"))[:2] == (404, "unknown_session")


def test_cannot_revoke_someone_elses_session(app, client):
    register(client)
    sid = client.get("/api/auth/sessions").json()[0]["id"]
    eve = TestClient(app)
    register(eve, "eve")
    assert eve.delete(f"/api/auth/sessions/{sid}").status_code == 404
    assert me(client)


@pytest.mark.parametrize("remember,life", [(False, users.IDLE_MS), (True, users.REMEMBER_MS)])
def test_sessions_slide_and_expire(client, monkeypatch, remember, life):
    register(client, remember=remember)
    token, t0 = client.cookies["session"], db.now_ms()
    at = lambda ms: monkeypatch.setattr(users, "now_ms", lambda: t0 + ms)
    at(1000)
    assert "set-cookie" not in client.get("/api/auth/me").headers           # 剛用過，不必更新
    at(life - 60_000)
    r = client.get("/api/auth/me")
    assert r.json()["user"] and ("set-cookie" in r.headers) == remember      # 保持登入時，cookie 的期限也要順延
    assert client.cookies["session"] == token
    at(2 * life - 120_000)
    assert me(client)
    at(4 * life)
    assert me(client) is None


def test_signing_in_again_replaces_the_old_session(client):
    register(client)
    old = client.cookies["session"]
    login(client)
    assert client.cookies["session"] != old
    assert len(client.get("/api/auth/sessions").json()) == 1


def test_oldest_sessions_are_dropped(app, client, monkeypatch):
    monkeypatch.setattr(users, "MAX_SESSIONS", 3)
    register(client)
    others = [TestClient(app) for _ in range(3)]
    for c in others:
        login(c)
    assert me(client) is None and all(me(c) for c in others)


# ---------------------------------------------------------------- 改密碼、救援碼、刪除

def test_change_password_signs_out_other_devices(app, client):
    register(client)
    other = TestClient(app)
    login(other)
    url = "/api/auth/password"
    assert err(client.post(url, json={"current_password": "wrong password", "new_password": "another pass 9"})) == (403, "wrong_password", "current_password")
    assert err(client.post(url, json={"current_password": PW, "new_password": "short"})) == (422, "weak_password", "new_password")
    assert err(client.post(url, json={"current_password": PW, "new_password": PW})) == (422, "same_password", "new_password")
    assert me(other)
    assert client.post(url, json={"current_password": PW, "new_password": "another pass 9"}).json() == {"signed_out": 1}
    assert me(client) and me(other) is None
    assert login(other).status_code == 401 and login(other, password="another pass 9").status_code == 200


def test_password_check_while_signed_in_is_limited_too(client):
    register(client)
    codes = [client.post("/api/auth/delete", json={"password": f"guess number {i}"}).status_code for i in range(7)]
    assert codes == [403] * 5 + [429] * 2 and me(client)


def test_recovery_code_resets_the_password_once(app, client):
    code = register(client).json()["recovery_code"]
    c = TestClient(app)
    typed = code.lower().replace("-", " ").replace("0", "o").replace("1", "l")
    url = "/api/auth/recover"
    assert err(c.post(url, json={"username": "ada", "recovery_code": "0000-0000-0000-0000", "new_password": "brand new 77"})) == (401, "bad_recovery", None)
    assert err(c.post(url, json={"username": "nobody", "recovery_code": code, "new_password": "brand new 77"})) == (401, "bad_recovery", None)
    assert err(c.post(url, json={"username": "ada", "recovery_code": code, "new_password": "short"})) == (422, "weak_password", "new_password")
    r = c.post(url, json={"username": "Ada", "recovery_code": typed, "new_password": "brand new 77"})
    assert r.status_code == 200 and me(c)["username"] == "ada"
    assert r.json()["recovery_code"] != code
    assert me(client) is None                                                # 其他裝置都登出
    again = c.post(url, json={"username": "ada", "recovery_code": code, "new_password": "brand new 88"})
    assert again.status_code == 401                                          # 用過就作廢
    assert login(client).status_code == 401 and login(client, password="brand new 77").status_code == 200


def test_recovery_code_can_be_renewed(app, client):
    old = register(client).json()["recovery_code"]
    assert client.post("/api/auth/recovery-code", json={"password": "wrong password"}).status_code == 403
    new = client.post("/api/auth/recovery-code", json={"password": PW}).json()["recovery_code"]
    body = lambda c: {"username": "ada", "recovery_code": c, "new_password": "brand new 77"}
    assert TestClient(app).post("/api/auth/recover", json=body(old)).status_code == 401
    assert TestClient(app).post("/api/auth/recover", json=body(new)).status_code == 200


def test_delete_account_removes_everything(app, client):
    register(client)
    with db.connect(write=True) as conn:
        uid = conn.execute("SELECT id FROM users").fetchone()[0]
        iid = conn.execute("INSERT INTO items (user_id, kind, key, label, saved_at) VALUES (?, 'category', 'cs.CL', 'cs.CL', 1)", (uid,)).lastrowid
        lid = conn.execute("INSERT INTO lists (user_id, name, name_key, created_at) VALUES (?, 'x', 'x', 1)", (uid,)).lastrowid
        conn.execute("INSERT INTO list_items VALUES (?, ?)", (lid, iid))
    assert client.post("/api/auth/delete", json={"password": "wrong password"}).status_code == 403
    assert client.post("/api/auth/delete", json={"password": PW}).json() == {"ok": True}
    assert me(client) is None and login(client).status_code == 401
    with sqlite3.connect(db.db_path()) as conn:
        for table in ("users", "sessions", "items", "lists", "list_items"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert register(client).status_code == 201                               # 帳號名稱可以再註冊


# ---------------------------------------------------------------- 同源檢查

@pytest.mark.parametrize("headers,ok", [
    ({}, True), ({"sec-fetch-site": "same-origin"}, True), ({"sec-fetch-site": "none"}, True),
    ({"sec-fetch-site": "cross-site"}, False), ({"sec-fetch-site": "same-site"}, False),
    ({"origin": "http://testserver"}, True), ({"origin": "http://evil.example"}, False), ({"origin": "null"}, False),
    ({"origin": "http://localhost:5173", "sec-fetch-site": "same-origin"}, True)])
def test_only_same_origin_requests_can_change_anything(client, headers, ok):
    register(client)
    r = client.post("/api/auth/logout", headers=headers)
    assert r.status_code == (200 if ok else 403)
    assert (me(client) is None) == ok


def test_database_is_recreated_if_the_file_is_gone(client):
    register(client)
    for p in db.db_path().parent.iterdir():
        p.unlink()
    assert me(client) is None and register(client).status_code == 201
