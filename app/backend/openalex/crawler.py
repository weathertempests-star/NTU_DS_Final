"""OpenAlex 離線表抓取程式（只用免費的單筆 DOI 查詢）。

用法（從 repo 根目錄）：
    python -m app.backend.openalex.crawler --label cs.CL [--limit 300]
    python -m app.backend.openalex.crawler --rows-file rows.npy   # 或 .txt（空白分隔的 row ids）
    python -m app.backend.openalex.crawler --all

規則（docs/contracts/part-d.md）：
- 只打 `GET /works/doi:10.48550/arXiv.<id>?select=...`；不要用 `/works/arxiv:<id>`（會扣額度）。
- 每個回應都檢查 `x-ratelimit-cost-usd`，只要有一次大於 0 就立刻中止（結束碼 2）。
- 可續抓：status 為 ok／not_found 的 row 會跳過；error 的會重抓。
- 所有 worker 共用一個限速器：有 key 每秒 20 次，沒有 key 每秒 8 次。429／5xx 指數退避。
- api_key 只放在請求參數裡；任何輸出都不含 URL 或 key。
"""
import argparse
import asyncio
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np

from app.backend import config
from app.backend.openalex import common

API_BASE = "https://api.openalex.org"
SELECT = ("id,doi,publication_year,type,cited_by_count,citation_normalized_percentile,"
          "authorships,referenced_works")
RPS_WITH_KEY = 20.0
RPS_NO_KEY = 8.0
COST_HEADER = "x-ratelimit-cost-usd"

# httpx 在 INFO 等級會記錄完整 URL（含 api_key）；這裡壓到 WARNING 以免外漏。
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


class CostError(RuntimeError):
    """回應標頭顯示請求有花費（或無法確認花費）；必須立刻停止。"""


class RateLimiter:
    """所有 worker 共用的限速器：把請求平均分散在時間軸上，最多 rps 次／秒。"""

    def __init__(self, rps: float):
        self.interval = 1.0 / rps
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        loop = asyncio.get_running_loop()
        async with self._lock:
            now = loop.time()
            if self._next > now:
                await asyncio.sleep(self._next - now)
                now = loop.time()
            self._next = max(now, self._next) + self.interval

    def pause(self, seconds: float) -> None:
        """遇到 429 時讓所有 worker 一起暫停，而不是各自繼續打。"""
        loop = asyncio.get_running_loop()
        self._next = max(self._next, loop.time() + seconds)


def _strip(url: str | None, prefix: str) -> str | None:
    if not url:
        return None
    return url[len(prefix):] if url.startswith(prefix) else url


def parse_work(data: dict) -> dict:
    """OpenAlex work JSON → 資料表欄位（不含 row、arxiv_id、status、fetched_at）。"""
    pct = data.get("citation_normalized_percentile") or {}
    authors = []
    for a in data.get("authorships") or []:
        au = a.get("author") or {}
        authors.append({"id": _strip(au.get("id"), "https://openalex.org/"),
                        "name": au.get("display_name")})
    refs = [_strip(w, "https://openalex.org/") for w in data.get("referenced_works") or []]
    return {
        "openalex_id": _strip(data.get("id"), "https://openalex.org/"),
        "doi": _strip(data.get("doi"), "https://doi.org/"),
        "pub_year": data.get("publication_year"),
        "type": data.get("type"),
        "cited_by_count": data.get("cited_by_count"),
        "oa_percentile": pct.get("value") if isinstance(pct, dict) else None,
        "authors_json": json.dumps(authors, ensure_ascii=False),
        "refs_json": json.dumps(refs),
    }


def _check_cost(resp: httpx.Response, arxiv_id: str, stats: dict) -> None:
    """依回應標頭確認這次請求免費；大於 0 就丟 CostError。"""
    raw = resp.headers.get(COST_HEADER)
    if raw is None:
        stats["cost_header_missing"] += 1
        if stats["cost_header_missing"] > stats["max_missing_cost_header"]:
            raise CostError(f"{COST_HEADER} missing on {stats['cost_header_missing']} responses "
                            f"(last arxiv {arxiv_id}); cannot verify cost is 0")
        return
    try:
        cost = float(raw)
    except ValueError:
        raise CostError(f"unparsable {COST_HEADER}={raw!r} (arxiv {arxiv_id})") from None
    stats["cost_usd"] += cost
    if cost > 0:
        raise CostError(f"request cost {cost} USD (arxiv {arxiv_id}); aborting")
    remaining = resp.headers.get("x-ratelimit-remaining-usd")
    if remaining is not None:
        stats["remaining_usd"] = remaining


async def fetch_one(client: httpx.AsyncClient, limiter: RateLimiter, arxiv_id: str,
                    params: dict, stats: dict, *, max_retries: int,
                    backoff_base: float) -> tuple[str, dict | None]:
    """抓一筆；回傳 (status, 欄位)。status ∈ ok／not_found／error。"""
    path = f"/works/doi:10.48550/arXiv.{arxiv_id}"
    for attempt in range(max_retries + 1):
        await limiter.acquire()
        stats["requests"] += 1
        try:
            resp = await client.get(path, params=params)
        except httpx.RequestError as e:     # 含 TransportError、DecodingError、TooManyRedirects；
            # 只記型別名稱：例外訊息可能含 URL（與 key）。單筆失敗不可讓整個長時間抓取中止。
            stats["transport_errors"] += 1
            stats["last_error"] = type(e).__name__
            if attempt < max_retries:
                await asyncio.sleep(backoff_base * 2 ** attempt)
            continue
        if resp.status_code == 200:
            _check_cost(resp, arxiv_id, stats)
            try:
                return "ok", parse_work(resp.json())
            except (ValueError, AttributeError, TypeError):
                stats["last_error"] = "bad_json"
                return "error", None
        if resp.status_code == 404:
            _check_cost(resp, arxiv_id, stats)
            return "not_found", None
        if resp.status_code == 429 or resp.status_code >= 500:
            stats["retries"] += 1
            stats["last_error"] = f"http_{resp.status_code}"
            if attempt < max_retries:
                wait = backoff_base * 2 ** attempt
                ra = resp.headers.get("retry-after")
                if ra and ra.replace(".", "", 1).isdigit():
                    wait = max(wait, min(float(ra), 60.0))
                if resp.status_code == 429:
                    limiter.pause(wait)
                await asyncio.sleep(wait)
            continue
        # 其他 4xx：重試沒有意義，記成 error，下次執行會再試。
        stats["last_error"] = f"http_{resp.status_code}"
        return "error", None
    return "error", None


def _pending_rows(con, rows: np.ndarray) -> np.ndarray:
    """去重（保留順序）並排除已經 ok／not_found 的 row。"""
    _, first = np.unique(rows, return_index=True)
    rows = rows[np.sort(first)]
    done = np.fromiter((r for (r,) in con.execute(
        "SELECT row FROM works WHERE status IN ('ok','not_found')")), dtype=np.int64)
    return rows[~np.isin(rows, done)] if done.size else rows


def _flush(con, buf: list[tuple]) -> None:
    if not buf:
        return
    cols = ",".join(common.COLUMNS)
    con.executemany(f"INSERT OR REPLACE INTO works({cols}) VALUES ({','.join('?' * len(common.COLUMNS))})",
                    buf)
    con.commit()
    buf.clear()


def _new_stats(max_missing_cost_header: int) -> dict:
    return {"requests": 0, "retries": 0, "transport_errors": 0, "cost_usd": 0.0,
            "cost_header_missing": 0, "max_missing_cost_header": max_missing_cost_header,
            "remaining_usd": None, "last_error": None,
            "ok": 0, "not_found": 0, "error": 0, "done": 0, "pending": 0, "skipped": 0}


async def crawl(rows, *, db_path: Path, arxiv_ids: list[str], api_key: str | None = None,
                mailto: str | None = None, rps: float | None = None, concurrency: int | None = None,
                batch_size: int = 500, limit: int | None = None, progress_every: int = 1000,
                max_retries: int = 5, backoff_base: float = 1.0, max_missing_cost_header: int = 20,
                transport: httpx.AsyncBaseTransport | None = None, log=None) -> dict:
    """抓取 rows 中尚未完成的 row，結果寫入 db_path 的 works 表；回傳統計。

    發生 CostError 時，已抓到的結果會先寫入再往外丟。
    """
    log = log or (lambda msg: print(msg, flush=True))
    rps = rps or (RPS_WITH_KEY if api_key else RPS_NO_KEY)
    concurrency = concurrency or max(1, int(rps * 2))
    stats = _new_stats(max_missing_cost_header)
    con = common.open_rw(Path(db_path))
    try:
        rows = np.asarray(rows, dtype=np.int64).ravel()
        todo = _pending_rows(con, rows)
        stats["skipped"] = int(len(np.unique(rows)) - len(todo))
        if limit is not None:
            todo = todo[:max(0, limit)]     # 負數視為 0（否則 [:-1] 會變成「除了最後一筆全抓」）
        stats["pending"] = int(len(todo))
        log(f"[openalex] {len(rows):,} rows requested, {stats['skipped']:,} already done, "
            f"{len(todo):,} to fetch (rps={rps:g}, concurrency={concurrency}, "
            f"key={'yes' if api_key else 'no'})")
        if not len(todo):
            return stats

        params = {"select": SELECT}
        if api_key:
            params["api_key"] = api_key
        if mailto:
            params["mailto"] = mailto
        limiter = RateLimiter(rps)
        queue: asyncio.Queue = asyncio.Queue()
        for r in todo.tolist():
            queue.put_nowait(r)
        buf: list[tuple] = []
        t0 = time.monotonic()

        async def worker(client: httpx.AsyncClient) -> None:
            while True:
                try:
                    row = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                aid = arxiv_ids[row] if 0 <= row < len(arxiv_ids) else ""
                if aid:
                    status, fields = await fetch_one(client, limiter, aid, params, stats,
                                                     max_retries=max_retries, backoff_base=backoff_base)
                else:
                    status, fields = "error", None
                    stats["last_error"] = "no_arxiv_id"
                fields = fields or {}
                buf.append((row, aid, status, *(fields.get(c) for c in common.COLUMNS[3:11]),
                            datetime.now(timezone.utc).isoformat(timespec="seconds")))
                stats[status] += 1
                stats["done"] += 1
                if len(buf) >= batch_size:
                    _flush(con, buf)
                if stats["done"] % progress_every == 0 or stats["done"] == stats["pending"]:
                    el = time.monotonic() - t0
                    rate = stats["done"] / el if el > 0 else 0.0
                    eta = (stats["pending"] - stats["done"]) / rate if rate > 0 else 0.0
                    log(f"[openalex] {stats['done']:,}/{stats['pending']:,} ok={stats['ok']:,} "
                        f"not_found={stats['not_found']:,} error={stats['error']:,} "
                        f"{rate:.1f}/s retries={stats['retries']} cost_usd={stats['cost_usd']:g} "
                        f"remaining_usd={stats['remaining_usd']} eta={eta / 60:.1f}min")

        timeout = httpx.Timeout(30.0, connect=15.0)
        limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
        async with httpx.AsyncClient(base_url=API_BASE, timeout=timeout, limits=limits,
                                     transport=transport, follow_redirects=True,
                                     headers={"User-Agent": "ntu-ds-final-openalex-crawler"}) as client:
            tasks = [asyncio.create_task(worker(client)) for _ in range(concurrency)]
            try:
                await asyncio.gather(*tasks)
            except BaseException:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise
            finally:
                _flush(con, buf)
        stats["elapsed_s"] = round(time.monotonic() - t0, 1)
        return stats
    finally:
        con.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fetch OpenAlex works for arXiv rows (free DOI lookups only).")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--rows-file", type=Path, help=".npy or whitespace-separated .txt of row ids")
    src.add_argument("--label", help="category label, e.g. cs.CL (uses labels_* posting list)")
    src.add_argument("--all", action="store_true", help="all rows in arxiv_ids.txt")
    ap.add_argument("--limit", type=int, default=None, help="fetch at most N pending rows")
    ap.add_argument("--db", type=Path, default=None, help="default: DATA_CACHE_DIR/openalex.sqlite")
    ap.add_argument("--rps", type=float, default=None, help="default 20 with key, 8 without")
    ap.add_argument("--concurrency", type=int, default=None)
    ap.add_argument("--batch-size", type=int, default=500)
    ap.add_argument("--no-key", action="store_true", help="do not send OPENALEX_API_KEY")
    args = ap.parse_args(argv)

    cdir = common.cache_dir()
    arxiv_ids = common.load_arxiv_ids(cdir)
    if args.rows_file:
        rows = common.load_rows_file(args.rows_file)
    elif args.label:
        rows = common.load_label_rows(args.label, cdir)
    else:
        rows = np.arange(len(arxiv_ids), dtype=np.int64)
    api_key = None if args.no_key else config.OPENALEX_API_KEY
    db = args.db or common.default_db_path()
    try:
        stats = asyncio.run(crawl(rows, db_path=db, arxiv_ids=arxiv_ids, api_key=api_key,
                                  mailto=config.OPENALEX_MAILTO, rps=args.rps,
                                  concurrency=args.concurrency, batch_size=args.batch_size,
                                  limit=args.limit))
    except CostError as e:
        print("\n" + "!" * 72, file=sys.stderr)
        print(f"[openalex] ABORTED: {e}", file=sys.stderr)
        print("[openalex] results fetched before the abort were saved; do NOT rerun until the "
              "query is fixed.", file=sys.stderr)
        print("!" * 72, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("[openalex] interrupted; finished rows were saved, rerun to resume.", file=sys.stderr)
        return 130
    stats.pop("max_missing_cost_header", None)
    print("[openalex] summary " + json.dumps(stats), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
