"""
主題轉向強度 (topic shift index)：用排列檢定 (permutation test) 校正樣本數造成的雜訊。
  實際漂移 obs  = 1 - cos(重心_{y-1}, 重心_y)
  雜訊基準 null = 把兩年的論文混在一起、隨機分成同樣大小兩組後的漂移平均
  強度 ratio    = obs / null；> 1 代表轉向超過抽樣雜訊
用法 (usage): python timeline_shift.py <arxiv 資料夾> <cache 資料夾>
"""
import json
import sys
from pathlib import Path

import numpy as np

from timeline_vectors import VectorFile, unit

N_PERM = 30


def centroid_gap(A, B):
    """兩組向量重心之間的 cosine 距離。"""
    return float(1 - unit(A.mean(axis=0)) @ unit(B.mean(axis=0)))


def permutation_shift(V, years, min_n, rng):
    """每對相鄰年份的實際漂移、雜訊基準與強度。"""
    ys = [int(y) for y in np.unique(years) if (years == y).sum() >= min_n]
    out = {}
    for y1, y2 in zip(ys, ys[1:]):
        A, B = V[years == y1], V[years == y2]
        pool, n1 = np.vstack([A, B]), len(A)
        null = np.mean([centroid_gap(*np.split(pool[rng.permutation(len(pool))], [n1]))
                        for _ in range(N_PERM)])
        obs = centroid_gap(A, B)
        out[y2] = {"obs": round(obs, 4), "null": round(float(null), 4), "ratio": round(obs / null, 2)}
    return out


def add_shift(X, cache, view_name, src_name, min_n, rng):
    """把 shift 結果寫回 views/<view_name>.json。"""
    src = json.loads((cache / src_name).read_text(encoding="utf-8"))
    rows, years = np.asarray(src["rows"]), np.asarray(src["ym"]) // 100
    shift = permutation_shift(X.rows(rows), years, min_n, rng)
    path = cache / "views" / f"{view_name}.json"
    view = json.loads(path.read_text(encoding="utf-8"))
    view["shift"] = shift
    path.write_text(json.dumps(view, ensure_ascii=False), encoding="utf-8")
    return shift


if __name__ == "__main__":
    folder, cache = Path(sys.argv[1]), Path(sys.argv[2])
    X, rng = VectorFile(folder / "vectors.npy"), np.random.default_rng(0)
    for view, src, n in [("author", "author.json", 5), ("category_cs.CL", "cat_cs.CL.json", 20)]:
        s = add_shift(X, cache, view, src, n, rng)
        print(view, {y: v["ratio"] for y, v in s.items()})
