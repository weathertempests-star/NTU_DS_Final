"""密碼雜湊、token、救援碼與登入次數限制（只用標準函式庫）。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
import unicodedata
from collections import deque

# OWASP 對 scrypt 的建議組合之一（N=2^15、r=8、p=3）：每次約 32 MiB，在開發用的筆電上約 0.3 秒
SCRYPT = {"n": 2 ** 15, "r": 8, "p": 3}
_HASH_SLOTS = threading.BoundedSemaphore(4)        # 同時最多算 4 個，避免大量登入請求吃光記憶體

PASSWORD_MIN, PASSWORD_MAX = 8, 128
COMMON_PASSWORDS = frozenset("""
password password1 password12 password123 passw0rd p@ssw0rd p@ssword 12345678 123456789 1234567890 87654321
987654321 0987654321 0123456789 11223344 1q2w3e4r 1q2w3e4r5t 1qaz2wsx zaq12wsx qwertyui qwertyuiop qwerty12
qwerty123 asdfghjk asdfghjkl zxcvbnm1 abcd1234 abc12345 abc123456 a1234567 a12345678 a123456789 aa123456
iloveyou sunshine princess football baseball superman trustno1 letmein1 welcome1 welcome123 admin123 changeme
computer whatever
""".split())

# 救援碼：Crockford base32（沒有 I、L、O、U），16 碼 = 80 bits
_CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_CODE_FIX = str.maketrans({"O": "0", "I": "1", "L": "1"})


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    raw = unicodedata.normalize("NFKC", password).encode("utf-8")     # 全形、組合字元在不同輸入法下結果相同
    with _HASH_SLOTS:
        return hashlib.scrypt(raw, salt=salt, n=n, r=r, p=p, maxmem=256 * 1024 * 1024, dklen=32)


def hash_password(password: str) -> str:
    """`scrypt$n$r$p$salt$hash`；參數跟著存，日後調高成本時舊密碼仍可驗證。"""
    salt = secrets.token_bytes(16)
    h = _scrypt(password, salt, **SCRYPT)
    b64 = lambda b: base64.b64encode(b).decode("ascii")
    return "$".join(["scrypt", str(SCRYPT["n"]), str(SCRYPT["r"]), str(SCRYPT["p"]), b64(salt), b64(h)])


def verify_password(password: str, stored: str) -> bool:
    _, n, r, p, salt, want = stored.split("$")
    got = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(got, base64.b64decode(want))


_dummy: tuple[dict, str] | None = None


def burn(password: str) -> None:
    """帳號不存在時也算一次雜湊，回應時間才不會透露帳號是否存在。"""
    global _dummy
    if _dummy is None or _dummy[0] != SCRYPT:
        _dummy = (dict(SCRYPT), hash_password(secrets.token_hex(8)))
    verify_password(password, _dummy[1])


def password_problem(password: str, username: str) -> str | None:
    """不合規定時回傳原因；沒有大小寫、符號之類的組成規則（NIST SP 800-63B 不建議），只擋太短與太常見的。"""
    if len(password) < PASSWORD_MIN:
        return f"密碼至少 {PASSWORD_MIN} 個字元。"
    if len(password) > PASSWORD_MAX:
        return f"密碼最多 {PASSWORD_MAX} 個字元。"
    low = password.casefold()
    if low == username.casefold():
        return "密碼不可與帳號相同。"
    if low in COMMON_PASSWORDS or len(set(password)) == 1:
        return "這組密碼太常見，請換一組。"
    return None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    """token 是 256 bits 亂數，存 SHA-256 即可；資料庫外流時無法還原成可用的 cookie。"""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_recovery_code() -> str:
    c = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(16))
    return "-".join(c[i:i + 4] for i in range(0, 16, 4))


def recovery_hash(code: str) -> str:
    """大小寫、空白、連字號不計；O/I/L 當成 0/1（抄寫時容易混淆）。"""
    clean = "".join(ch for ch in code.upper() if ch.isalnum()).translate(_CODE_FIX)
    return hashlib.sha256(clean.encode("utf-8")).hexdigest()


class AttemptLimiter:
    """固定時間窗內的嘗試次數上限（行程內記憶體，重啟歸零）。

    先記一次再驗證（而不是失敗後才記），同時送出的大量請求也不會超過上限；成功時用 `release` 還回來。
    """

    def __init__(self, limit: int, window_s: float):
        self.limit, self.window_s = limit, window_s
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _live(self, key: str, now: float) -> deque[float]:
        q = self._hits.setdefault(key, deque())
        while q and now - q[0] >= self.window_s:
            q.popleft()
        return q

    def acquire(self, key: str) -> int:
        """0 = 可以試（已記一次）；大於 0 = 超過上限，數字是還要等幾秒。"""
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 10_000:               # 清掉過期的鍵，避免無限成長
                for k in [k for k, q in self._hits.items() if not q or now - q[-1] >= self.window_s]:
                    del self._hits[k]
            q = self._live(key, now)
            if len(q) >= self.limit:
                return max(1, int(self.window_s - (now - q[0])) + 1)
            q.append(now)
            return 0

    def release(self, key: str, all_hits: bool = False) -> None:
        with self._lock:
            q = self._hits.get(key)
            if not q:
                return
            if all_hits:
                q.clear()
            else:
                q.pop()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
