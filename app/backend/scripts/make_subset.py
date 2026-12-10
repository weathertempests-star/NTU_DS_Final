"""建立小型資料集（前 N 筆），給單元測試與 Part C 開發用。

用法：python -m app.backend.scripts.make_subset <dataset_dir> <out_dir> [n=200000]
tests.jsonl 只保留前 2000 題；closest_ids 是全量算的，子集上請看 harness 的 `vs exact` 欄。
"""
import sys
from itertools import islice
from pathlib import Path

import numpy as np


def main(src: Path, dst: Path, n: int) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    X = np.load(src / "vectors.npy", mmap_mode="r")
    np.save(dst / "vectors.npy", np.ascontiguousarray(X[:n]))
    for name, limit in (("payloads.jsonl", n), ("tests.jsonl", 2000)):
        with open(src / name, "rb") as f, open(dst / name, "wb") as g:
            g.writelines(islice(f, limit))
    print(f"subset written to {dst} ({n:,} rows)")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 200_000)
