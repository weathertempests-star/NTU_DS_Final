"""
Part D 時間軸資料準備 (step 1)：掃描 payloads.jsonl 一次。
用法 (usage): python timeline_scan.py <arxiv 資料夾> <輸出資料夾>

輸出 (output)：
  line_offsets.npy    每筆 payload 的 byte offset，之後用 seek 直接讀單筆
  v1_ym.npy           每筆的 v1 投稿年月 YYYYMM (int32)，比 update_date_ts 更接近真實發表時間
  label_year.json     {label: {year: count}}，依 v1 年份統計
  cat_<label>.json    指定類別的 row ids、年月、標題
  author.json         指定作者的 row ids、年月、標題、labels、共同作者
  surname.json        同姓作者的名字分布 (用來說明同名問題)
  seeds.json          指定種子論文 (seed paper) 的 row id
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

MONTHS = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}
CATEGORIES = ["cs.CL", "cs.CR"]
AUTHOR = ("Bengio", "Yoshua")                    # (姓 last, 名 first)
SEED_TITLES = {"attention is all you need"}


def v1_ym(versions):
    """由 versions[0].created 取 v1 投稿年月，例：'Mon, 2 Apr 2007 ...' -> 200704。"""
    if not versions:
        return 0
    parts = versions[0]["created"].split()
    return int(parts[3]) * 100 + MONTHS[parts[2]]


def clean(text):
    """把標題中的換行與多餘空白合併為單一空白。"""
    return " ".join((text or "").split())


def is_author(parsed, last, first):
    """authors_parsed 是否包含此作者；名字可能縮寫為 'Y' 或 'Y.'。"""
    short = {first, first[0], first[0] + "."}
    return any(a[0] == last and a[1] in short for a in parsed)


def full_names(parsed):
    """authors_parsed -> ['First Last', ...]。"""
    return [" ".join(x for x in (a[1], a[0]) if x) for a in parsed]


def scan(path):
    """逐行讀 payload，回傳所有統計結果 (dict)。"""
    offsets, yms = [], []
    year_total, label_year = Counter(), defaultdict(Counter)
    cats = {c: {"rows": [], "ym": [], "title": []} for c in CATEGORIES}
    author = {"rows": [], "ym": [], "title": [], "labels": [], "coauthors": []}
    surname, seeds = Counter(), {}
    pos = 0
    with open(path, "rb") as f:
        for i, line in enumerate(f):
            offsets.append(pos)
            pos += len(line)
            p = json.loads(line)
            ym = v1_ym(p.get("versions"))
            yms.append(ym)
            year_total[ym // 100] += 1
            labels = p.get("labels") or []
            for lab in labels:
                label_year[lab][ym // 100] += 1
                if lab in cats:
                    cats[lab]["rows"].append(i)
                    cats[lab]["ym"].append(ym)
                    cats[lab]["title"].append(clean(p.get("title")))
            parsed = p.get("authors_parsed") or []
            surname.update(a[1] for a in parsed if a[0] == AUTHOR[0])
            if is_author(parsed, *AUTHOR):
                author["rows"].append(i)
                author["ym"].append(ym)
                author["title"].append(clean(p.get("title")))
                author["labels"].append(labels)
                author["coauthors"].append(full_names(parsed))
            if clean(p.get("title")).lower() in SEED_TITLES:
                seeds.setdefault(clean(p.get("title")), []).append(i)
    return dict(offsets=offsets, yms=yms, year_total=year_total, label_year=label_year,
                cats=cats, author=author, surname=surname, seeds=seeds)


def save(r, out):
    """把 scan() 的結果寫到輸出資料夾。"""
    out.mkdir(parents=True, exist_ok=True)
    np.save(out / "line_offsets.npy", np.asarray(r["offsets"], dtype=np.int64))
    np.save(out / "v1_ym.npy", np.asarray(r["yms"], dtype=np.int32))
    label_year = {k: dict(sorted(v.items())) for k, v in r["label_year"].items()}
    label_year["_all"] = dict(sorted(r["year_total"].items()))
    (out / "label_year.json").write_text(json.dumps(label_year), encoding="utf-8")
    for c, d in r["cats"].items():
        (out / f"cat_{c}.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    (out / "author.json").write_text(json.dumps(r["author"], ensure_ascii=False), encoding="utf-8")
    (out / "surname.json").write_text(json.dumps(r["surname"].most_common(), ensure_ascii=False), encoding="utf-8")
    (out / "seeds.json").write_text(json.dumps(r["seeds"], ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    save(scan(Path(sys.argv[1]) / "payloads.jsonl"), Path(sys.argv[2]))
    print("done")
