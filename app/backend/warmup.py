"""Demo 前的暖機：讓後端先載入資料、算好時間軸快取，避免現場第一次點擊要等。

用法（後端已啟動後，在 repo 根目錄）：
    python -m app.backend.warmup                         # 預設 http://127.0.0.1:8000
    python -m app.backend.warmup --base http://127.0.0.1:8010 --top 6

做的事：
1. GET /api/health：觸發載入 2,138,591 筆向量與 payload（第一次最久）。
2. GET /api/timeline：demo 用的 cs.CL、cs.CV、cs.LG、stat.ML，加上首頁「論文最多的領域」前 --top 個。
   沒有磁碟快取（app/data_cache/timeline/）的類別會在這一步算排列檢定並寫入快取；之後重啟也直接讀檔。
3. GET /api/timeline/representatives：首頁建議卡片帶到的年份，讓向量搜尋也先跑過一次。
4. GET /api/search/status：載入標題索引、在背景建 filtered ANN（router）索引（全量約 3–20 秒）。
   標題索引不存在時這一步標為失敗，請先執行 `python -m app.backend.scripts.build_title_index`。

只發 GET，不會呼叫 LLM、不會產生費用。任何一步失敗都只印出來、繼續下一步，最後以非 0 結束碼回報。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request

DEMO_CATEGORIES = ["cs.CL", "cs.CV", "cs.LG", "stat.ML"]
# 與 app/frontend/src/lib/categories.js 的 FEATURED 年份一致
DEMO_YEARS = [("cs.CL", 2015), ("cs.CV", 2015), ("cs.LG", 2017), ("stat.ML", 2017)]


def get(base: str, path: str, params: dict | None = None, timeout: float = 900.0):
    url = base.rstrip("/") + "/api" + path + ("?" + urllib.parse.urlencode(params) if params else "")
    t0 = time.perf_counter()
    with urllib.request.urlopen(url, timeout=timeout) as r:
        body = json.loads(r.read().decode("utf-8"))
    return body, time.perf_counter() - t0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="http://127.0.0.1:8000", help="後端網址（不含 /api）")
    ap.add_argument("--top", type=int, default=6, help="再暖機首頁論文最多的前幾個類別（0 = 不做）")
    args = ap.parse_args(argv)
    failed = 0

    def step(label, fn):
        nonlocal failed
        try:
            msg, dt = fn()
            print(f"  ok   {label:<38} {dt:7.1f}s  {msg}", flush=True)
        except Exception as e:  # noqa: BLE001 — 暖機只回報，不中斷
            failed += 1
            print(f"  FAIL {label:<38} {type(e).__name__}: {e}", flush=True)

    print(f"warm-up {args.base}")

    def health():
        h, dt = get(args.base, "/health")
        return f"n={h.get('n')} offline={h.get('offline')}", dt
    step("health（載入資料）", health)

    cats = list(DEMO_CATEGORIES)
    if args.top > 0:
        try:
            allc, _ = get(args.base, "/categories", {"q": ""})
            cats += [c["label"] for c in allc[: args.top] if c["label"] not in cats]
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"  FAIL categories {type(e).__name__}: {e}", flush=True)

    for c in cats:
        def tl(c=c):
            d, dt = get(args.base, "/timeline", {"entity_type": "category", "entity_id": c})
            ent = d.get("entity", {})
            return f"{len(d.get('years', []))} 年・source={ent.get('source')}", dt
        step(f"timeline {c}", tl)

    for c, y in DEMO_YEARS:
        def reps(c=c, y=y):
            d, dt = get(args.base, "/timeline/representatives",
                        {"entity_type": "category", "entity_id": c, "year": y, "k": 5, "n_candidates": 20})
            return f"{len(d.get('results', []))} 篇代表論文", dt
        step(f"representatives {c} {y}", reps)

    def search_status():
        d, dt = get(args.base, "/search/status")
        title = d.get("title_index", {})
        if title.get("status") != "ready":
            raise RuntimeError(f"title index {title.get('status')}: {title.get('detail', '')}")
        return f"title index {title.get('vocab'):,} 詞・router {d.get('router', {}).get('status')}", dt
    step("search/status（文字搜尋索引）", search_status)

    print("done" if not failed else f"done，{failed} 個步驟失敗")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
