"""由原始資料產生 D 用的衍生資料（掃描 payloads.jsonl 一次）。

用法：python -m app.backend.scripts.prepare_data <dataset_dir> <out_dir>
輸出見 docs/contracts/part-d.md「衍生資料」。
"""
import json
import re
import sys
from email.utils import parsedate_to_datetime
from pathlib import Path

import numpy as np

ID_RE = re.compile(rb'"id":\s*("(?:[^"\\]|\\.)*"|[0-9.]+)')


def normalize_arxiv_id(raw: str) -> str:
    """還原 arXiv id：補回開頭與結尾的 0，移除跳脫斜線（規則見 wiki/01）。"""
    v = raw.strip('"').replace("\\/", "/")
    if "/" in v:
        return v
    left, _, right = v.partition(".")
    left = left.zfill(4)
    width = 5 if int(left) >= 1501 else 4
    return f"{left}.{right.ljust(width, '0')}"


def v1_timestamp(versions) -> int:
    """v1 投稿時間（UTC 秒）；找不到或解析失敗回 -1。"""
    if not versions:
        return -1
    v = next((x for x in versions if x.get("version") == "v1"), versions[0])
    try:
        return int(parsedate_to_datetime(v["created"]).timestamp())
    except Exception:
        return -1


def main(dataset: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    offsets, v1, upd, ids, first_label = [], [], [], [], []
    postings: dict[str, list[int]] = {}
    pos = 0
    with open(dataset / "payloads.jsonl", "rb") as f:
        for row, line in enumerate(f):
            offsets.append(pos)
            pos += len(line)
            m = ID_RE.search(line)
            ids.append(normalize_arxiv_id(m.group(1).decode()) if m else "")
            p = json.loads(line)
            v1.append(v1_timestamp(p.get("versions")))
            upd.append(int(p.get("update_date_ts") or -1))
            labels = p.get("labels") or []
            first_label.append(labels[0] if labels else "")
            for lab in labels:
                postings.setdefault(lab, []).append(row)
            if (row + 1) % 500_000 == 0:
                print(f"  {row + 1:,} rows", flush=True)
    n = len(offsets)
    np.save(out / "line_offsets.npy", np.asarray(offsets, dtype=np.int64))
    np.save(out / "v1_ts.npy", np.asarray(v1, dtype=np.int64))
    np.save(out / "update_date_ts.npy", np.asarray(upd, dtype=np.int64))
    (out / "arxiv_ids.txt").write_text("\n".join(ids) + "\n", encoding="utf-8", newline="\n")
    vocab = sorted(postings)
    indptr = np.zeros(len(vocab) + 1, dtype=np.int64)
    for i, lab in enumerate(vocab):
        indptr[i + 1] = indptr[i] + len(postings[lab])
    rows = np.concatenate([np.asarray(postings[lab], dtype=np.int32) for lab in vocab])
    np.save(out / "labels_indptr.npy", indptr)
    np.save(out / "labels_rows.npy", rows)
    (out / "labels_vocab.json").write_text(json.dumps(vocab), encoding="utf-8")
    index = {lab: i for i, lab in enumerate(vocab)}
    np.save(out / "first_label.npy", np.asarray([index.get(x, -1) for x in first_label], dtype=np.int16))
    (out / "meta.json").write_text(json.dumps(
        {"n": n, "v1_missing": int(sum(t < 0 for t in v1)), "labels": len(vocab)}), encoding="utf-8")
    print(f"done: {n:,} rows, {len(vocab)} labels, v1 missing {sum(t < 0 for t in v1)}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
