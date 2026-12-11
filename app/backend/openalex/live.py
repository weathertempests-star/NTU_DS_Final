"""依需求即時補抓 OpenAlex（batch2 C3 的 `POST /openalex/enrich`）。

- 只查表裡「沒有紀錄或 status = error」的 row（含種子），沿用爬蟲的免費 DOI 端點、`parse_work`
  與花費檢查（`crawler.fetch_one`）。順序：種子優先，其餘依輸入順序（畫面上的順序）。
- 行程內所有請求共用一個限速器（LIVE_RPS 次／秒；背景爬蟲用 25 次／秒，免費 key 上限 30）。
  網路階段整體逾時 LIVE_TIMEOUT_S 秒，沒抓完的 row 略過（之後再補，或等背景爬蟲）。
  回應時間 ≈ 網路階段 + 寫入 + 讀 importance。第一次建百分位快照（全量約數秒）在網路階段同時進行；
  寫入等鎖最多 BUSY_TIMEOUT_S 秒（契約要求 ≥ 10 秒），背景爬蟲每次 commit 只持有寫入鎖幾毫秒，
  所以只有爬蟲異常長時間持有鎖時，整個請求才會超過 15 秒。
- 花費檢查：任一回應花費 > 0，或缺 `x-ratelimit-cost-usd` 的回應累計超過 MAX_MISSING_COST_HEADER 次：
  立刻在這個行程內停用即時查詢、記 log（ERROR），這批停止；同時進行的其他批次在下一次送出前也停止。
  缺標頭的次數是整個行程（含同時進行的批次）共用一個額度。已抓到的結果照常寫入。
- 不查的情況：`DEMO_OFFLINE=1`、已停用、或剛偵測到沒有網路（冷卻 NET_COOLDOWN_S 秒）→ 回 offline: true。
- 寫入：一個 `BEGIN IMMEDIATE` 交易，busy timeout BUSY_TIMEOUT_S 秒（背景爬蟲也在寫）。只寫 ok／not_found，
  而且只新增或覆蓋 status = error 的列，不會蓋掉爬蟲已寫入的 ok／not_found。寫入失敗只記 log，回應照常。
- key 不外漏：只記例外型別與統計，不記 URL（httpx logger 已在 crawler 壓到 WARNING）。
"""
import asyncio
import logging
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import httpx

from app.backend import config
from app.backend.openalex import common, crawler, store

MAX_ROWS = 60                   # 一次 enrich 的 rows 上限（不含種子）
LIVE_RPS = 4.0                  # 契約上限 5 次／秒
LIVE_CONCURRENCY = 4
LIVE_TIMEOUT_S = 12.0           # 網路階段整體逾時（契約 ≤ 15 秒，留給讀寫資料庫）
LIVE_MAX_RETRIES = 1
LIVE_BACKOFF_S = 0.5
HTTP_TIMEOUT = httpx.Timeout(8.0, connect=4.0)
BUSY_TIMEOUT_S = 10.0           # 契約 ≥ 10 秒
MAX_MISSING_COST_HEADER = 3     # 整個行程累計；超過就視為無法確認免費
NET_FAIL_ERRORS = 2             # 還沒收到任何回應就累積這麼多次連線錯誤 → 視為沒有網路
NET_COOLDOWN_S = 60.0

TRANSPORT: httpx.AsyncBaseTransport | None = None   # 測試注入 httpx.MockTransport；None 為真的網路

log = logging.getLogger(__name__)


class SharedLimiter:
    """跨執行緒共用的限速器（每個 enrich 請求在自己的執行緒跑自己的事件迴圈）。介面同 crawler.RateLimiter。"""

    def __init__(self, rps: float):
        self.interval = 1.0 / rps
        self._next = 0.0
        self._lock = threading.Lock()

    async def acquire(self) -> None:
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next)
            self._next = slot + self.interval
        if slot > now:
            await asyncio.sleep(slot - now)

    def pause(self, seconds: float) -> None:
        with self._lock:
            self._next = max(self._next, time.monotonic() + seconds)


class _Stopped(Exception):
    """本行程已停用即時查詢（可能是另一個同時進行的批次觸發的）：這批的工作者停手。"""


class _GuardedLimiter:
    """包住共用限速器：每次送出請求前（含重試）確認本行程還沒停用，停用了就丟 _Stopped。

    在拿到限速時段「之後」才檢查：兩批同時跑時，排隊等時段可能要好幾秒，等待期間另一批可能已觸發停用。
    """

    def __init__(self, inner: SharedLimiter):
        self.inner = inner

    async def acquire(self) -> None:
        await self.inner.acquire()
        with _state_lock:
            stopped = _state["disabled"] is not None
        if stopped:
            raise _Stopped

    def pause(self, seconds: float) -> None:
        self.inner.pause(seconds)


_state_lock = threading.Lock()
_state: dict = {}
_limiter = SharedLimiter(LIVE_RPS)


def reset() -> None:
    """回到初始狀態（測試用）：解除停用、清掉網路冷卻與累計統計。"""
    global _limiter
    with _state_lock:
        _state.clear()
        _state.update(disabled=None, net_down_until=0.0, inflight=set(), requests=0,
                      cost_header_missing=0, cost_usd=0.0)
        _limiter = SharedLimiter(LIVE_RPS)


reset()


def status() -> dict:
    """即時查詢的狀態：{"enabled", "disabled_reason", "offline", "requests", "cost_usd"}。"""
    with _state_lock:
        return {"enabled": _available(), "disabled_reason": _state["disabled"],
                "offline": bool(config.DEMO_OFFLINE), "requests": _state["requests"],
                "cost_usd": _state["cost_usd"]}


def _available() -> bool:
    """呼叫者須持有 _state_lock。"""
    return (not config.DEMO_OFFLINE and _state["disabled"] is None
            and time.monotonic() >= _state["net_down_until"])


def _disable(reason: str) -> None:
    with _state_lock:
        if _state["disabled"] is None:
            _state["disabled"] = reason
    log.error("[openalex-live] live lookups disabled for this process: %s", reason)


# ---- 網路 ----

async def _fetch_async(todo: list[tuple[int, str]], timeout: float) -> tuple[dict, dict]:
    """抓 todo 中的 (row, arxiv_id)；回傳 ({row: (status, fields)}, 統計)。CostError 在這裡處理掉。

    花費檢查跨批次生效：遇到 CostError 的工作者當場停用本行程，其他同時進行的批次在下一次送出前
    （_GuardedLimiter）就停手；缺費用標頭的次數每收到一個回應就併進行程累計，各批共用同一個額度。
    """
    with _state_lock:
        budget = max(0, MAX_MISSING_COST_HEADER - _state["cost_header_missing"])
    stats = crawler._new_stats(budget)
    stats.update(net_down=False, timed_out=False, cost_error=None)
    results: dict[int, tuple[str, dict | None]] = {}
    queue = list(reversed(todo))            # pop() 從尾端取 → 維持原順序
    got_response = False
    guard = _GuardedLimiter(_limiter)
    synced = 0                              # 這批已併進行程累計的缺費用標頭次數

    params = {"select": crawler.SELECT}
    if config.OPENALEX_API_KEY:
        params["api_key"] = config.OPENALEX_API_KEY
    if config.OPENALEX_MAILTO:
        params["mailto"] = config.OPENALEX_MAILTO

    def sync_missing() -> int:
        """把這批新增的缺費用標頭次數併進行程累計；回傳累計值。中間沒有 await，同批的工作者不會重複計。"""
        nonlocal synced
        delta, synced = stats["cost_header_missing"] - synced, stats["cost_header_missing"]
        with _state_lock:
            _state["cost_header_missing"] += delta
            return _state["cost_header_missing"]

    async def worker(client: httpx.AsyncClient) -> None:
        nonlocal got_response
        while queue:
            if stats["transport_errors"] >= NET_FAIL_ERRORS and not got_response:
                stats["net_down"] = True
                return
            row, aid = queue.pop()
            try:
                st, fields = await crawler.fetch_one(client, guard, aid, params, stats,
                                                     max_retries=LIVE_MAX_RETRIES, backoff_base=LIVE_BACKOFF_S)
                missing = sync_missing()
                if missing > MAX_MISSING_COST_HEADER:   # 同時進行的批次合計超過額度；這個回應不採用
                    raise crawler.CostError(f"{crawler.COST_HEADER} missing on {missing} responses in this "
                                            f"process (last arxiv {aid}); cannot verify cost is 0")
            except _Stopped:
                return
            except crawler.CostError as e:
                sync_missing()
                _disable(str(e))            # 當場停用，其他批次不必等這批結束
                raise
            if st in ("ok", "not_found"):
                got_response = True
            results[row] = (st, fields)

    limits = httpx.Limits(max_connections=LIVE_CONCURRENCY, max_keepalive_connections=LIVE_CONCURRENCY)
    async with httpx.AsyncClient(base_url=crawler.API_BASE, timeout=HTTP_TIMEOUT, limits=limits,
                                 transport=TRANSPORT, follow_redirects=True,
                                 headers={"User-Agent": "ntu-ds-final-openalex-live"}) as client:
        tasks = [asyncio.create_task(worker(client)) for _ in range(min(LIVE_CONCURRENCY, len(todo)))]
        done, pending = await asyncio.wait(tasks, timeout=timeout, return_when=asyncio.FIRST_EXCEPTION)
        for t in pending:
            t.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        stats["timed_out"] = bool(pending) and not any(t.exception() for t in done)
        for t in done:
            exc = t.exception()
            if isinstance(exc, crawler.CostError):
                stats["cost_error"] = str(exc)
            elif exc is not None:           # 不預期的錯誤：只記型別（訊息可能含 URL 與 key）
                stats["last_error"] = type(exc).__name__
    if stats["transport_errors"] >= NET_FAIL_ERRORS and not got_response:
        stats["net_down"] = True
    return results, stats


def fetch(todo: list[tuple[int, str]], timeout: float | None = None) -> tuple[dict, dict]:
    """同步包裝：在目前執行緒開一個事件迴圈抓 todo。更新行程內統計，處理停用與網路冷卻。"""
    if not todo:
        return {}, {}
    results, stats = asyncio.run(_fetch_async(todo, LIVE_TIMEOUT_S if timeout is None else timeout))
    with _state_lock:                       # cost_header_missing 已在工作者裡逐筆併入；停用也已在工作者裡做
        _state["requests"] += stats["requests"]
        _state["cost_usd"] += stats["cost_usd"]
        if stats["net_down"]:
            _state["net_down_until"] = time.monotonic() + NET_COOLDOWN_S
    if stats["net_down"]:
        log.warning("[openalex-live] no network (%s); skipping live lookups for %.0f s",
                    stats["last_error"], NET_COOLDOWN_S)
    return results, stats


# ---- 資料庫 ----

_COLS = ",".join(common.COLUMNS)
_UPSERT = (f"INSERT INTO works({_COLS}) VALUES ({','.join('?' * len(common.COLUMNS))}) "
           f"ON CONFLICT(row) DO UPDATE SET "
           + ", ".join(f"{c}=excluded.{c}" for c in common.COLUMNS[1:])
           + " WHERE works.status IS NULL OR works.status NOT IN ('ok', 'not_found')")


def _open_rw(path: Path) -> sqlite3.Connection:
    """可寫連線（autocommit，交易自己下 BEGIN IMMEDIATE）；新檔案才建表與設定 WAL。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=BUSY_TIMEOUT_S, isolation_level=None, check_same_thread=False)
    try:
        con.execute(f"PRAGMA busy_timeout={int(BUSY_TIMEOUT_S * 1000)}")
        has_table = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'works'").fetchone()
        if not has_table:
            con.execute("PRAGMA journal_mode=WAL")
            con.executescript(common.SCHEMA)
    except BaseException:
        con.close()
        raise
    return con


def write_results(results: dict[int, tuple[str, dict | None]], arxiv_ids: dict[int, str],
                  db: Path | None = None) -> int:
    """把 ok／not_found 的結果寫入 works（不覆蓋既有的 ok／not_found）；回傳實際寫入的筆數，失敗回 0。"""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    recs = []
    for row, (st, fields) in results.items():
        if st not in ("ok", "not_found"):
            continue
        fields = fields or {}
        recs.append((row, arxiv_ids.get(row, ""), st, *(fields.get(c) for c in common.COLUMNS[3:11]), now))
    if not recs:
        return 0
    db = db or common.default_db_path()
    try:
        con = _open_rw(db)
    except sqlite3.Error as e:
        log.warning("[openalex-live] cannot open %s for writing (%s)", db.name, type(e).__name__)
        return 0
    try:
        con.execute("BEGIN IMMEDIATE")      # 一開始就拿寫入鎖；拿不到時由 busy timeout 等待
        before = con.total_changes
        con.executemany(_UPSERT, recs)
        changed = con.total_changes - before
        con.execute("COMMIT")
    except sqlite3.Error as e:              # 例如背景爬蟲持有寫入鎖超過 busy timeout
        if con.in_transaction:
            try:
                con.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        log.warning("[openalex-live] write of %d rows failed (%s: %s)", len(recs), type(e).__name__, e)
        return 0
    finally:
        con.close()
    return changed


# ---- enrich ----

def enrich(rows: list[int], seed_row: int | None, arxiv_id_of: Callable[[int], str]) -> dict:
    """C3 `/openalex/enrich` 的回應：補抓缺資料的 row 後回傳 importance、evidence、fetched、offline。

    rows 與 seed_row 的範圍由呼叫者檢查。importance／evidence 的鍵是字串化的 row。
    """
    rows = [int(r) for r in rows]
    want = list(dict.fromkeys(([int(seed_row)] if seed_row is not None else []) + rows))
    fetched = 0
    with _state_lock:
        available = _available()
    if available:
        known = store.statuses(want)
        if known is None:
            log.warning("[openalex-live] cannot read openalex.sqlite; skipping live lookups")
        else:
            pending = [r for r in want if known.get(r) in (None, "error")]
            with _state_lock:
                pending = [r for r in pending if r not in _state["inflight"]]
                _state["inflight"].update(pending)
            warm = None
            try:
                ids = {r: arxiv_id_of(r) for r in pending}
                todo = [(r, ids[r]) for r in pending if ids[r]]
                if todo:    # 第一次建快照（全量約數秒）和網路階段重疊，不疊加在回應時間上
                    warm = threading.Thread(target=store.warm, name="openalex-warm", daemon=True)
                    warm.start()
                try:
                    results, stats = fetch(todo)
                except Exception as e:      # 補抓失敗不可讓端點變 500：回現有資料（只記型別，訊息可能含 URL）
                    log.warning("[openalex-live] lookup failed (%s)", type(e).__name__)
                    results, stats = {}, {}
                fetched = write_results(results, ids)
                if todo:
                    log.info("[openalex-live] %d rows: requests=%s ok=%d not_found=%d error=%d "
                             "written=%d timed_out=%s", len(todo), stats.get("requests"),
                             sum(st == "ok" for st, _ in results.values()),
                             sum(st == "not_found" for st, _ in results.values()),
                             sum(st == "error" for st, _ in results.values()), fetched,
                             stats.get("timed_out"))
            finally:
                with _state_lock:
                    _state["inflight"].difference_update(pending)
                if warm is not None:
                    warm.join()
    with _state_lock:
        offline = not _available()
    imp = store.importance(rows)
    ev = store.citation_evidence(seed_row, rows) if seed_row is not None else None
    return {"importance": {str(r): v for r, v in imp.items()},
            "evidence": None if ev is None else {str(r): v for r, v in ev.items()},
            "fetched": fetched, "offline": offline}
