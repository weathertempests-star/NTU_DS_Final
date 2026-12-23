"""Part II C 的可調變體：一次放多個設定進 METHODS，用 harness 同場比較。

用法：
    .venv/bin/python Term_Project_Part_II_filtered_bench.py Dataset/arxiv_small --queries 1000 \
        --threads 8 --plugin partc/variants.py --out partc/results/variants.csv
環境變數 PARTC_VARIANTS 可只挑某些變體（逗號分隔的名稱前綴），例：PARTC_VARIANTS=spacer,default,pq96
（挑選時建議保留 spacer，見下方說明）。
交件檔 Term_Project_Part_II_my_method.py 只放一個調好的實例；這裡的類別直接從交件檔載入。
"""
import importlib.util
import os
from pathlib import Path

_path = Path(__file__).resolve().parents[1] / "Term_Project_Part_II_my_method.py"
_spec = importlib.util.spec_from_file_location("partc_my_method", _path)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
FilterRouter = _mod.FilterRouter


def _all():
    # 第一組（主要）：壓縮碼大小 x 精排深度；全量資料上掃描是記憶體頻寬瓶頸，碼越小越快、但要精排越深
    # 第二組：門檻與 list 大小；第三組：參考用（SQ8 在全量 range 上預估 10 ms 以上）
    return [
        # 排第一個的方法緊接在 Exact／B 之後，OpenBLAS 執行緒還在 spin，時間會偏慢；
        # 放一個與 default 相同的「墊檔」吸收這個順序效應，比較時忽略它。
        FilterRouter(name="spacer(ignore)"),
        FilterRouter(name="default"),                              # = 交件檔：codec="auto"（依機器選 pq128 或 bin512）
        FilterRouter(name="pq96-R1024", codec="pq", pq_m=96, rerank=1024),
        FilterRouter(name="pq96-R512", codec="pq", pq_m=96, rerank=512),
        FilterRouter(name="pq128-R256", codec="pq", pq_m=128, rerank=256),
        FilterRouter(name="pq128-R1024", codec="pq", pq_m=128, rerank=1024),
        FilterRouter(name="pq192-R256", codec="pq", pq_m=192, rerank=256),
        FilterRouter(name="t-ex256", codec="pq", exact_below=256),
        FilterRouter(name="t-ex4k", codec="pq", exact_below=4096),
        FilterRouter(name="t-ch16k", codec="pq", chunk=16_384),
        FilterRouter(name="ref-sq8-R32", codec="sq8", rerank=32),
        # 二元碼（不需要 AVX2）：位元數 x 精排深度；faiss 沒有 SIMD 時 codec="auto" 會選這一組
        FilterRouter(name="bin256-R512", codec="bin", bin_bits=256, bin_rerank=512),
        FilterRouter(name="bin256-R1024", codec="bin", bin_bits=256, bin_rerank=1024),
        FilterRouter(name="bin256-R2048", codec="bin", bin_bits=256, bin_rerank=2048),
        FilterRouter(name="bin512-R256", codec="bin", bin_bits=512, bin_rerank=256),
        FilterRouter(name="bin512-R512", codec="bin", bin_bits=512, bin_rerank=512),
        FilterRouter(name="bin512-R1024", codec="bin", bin_bits=512, bin_rerank=1024),
        FilterRouter(name="bin512-R2048", codec="bin", bin_bits=512, bin_rerank=2048),
        FilterRouter(name="bin768-R1024", codec="bin", bin_bits=768, bin_rerank=1024),
    ]


_pick = [p for p in os.environ.get("PARTC_VARIANTS", "").split(",") if p]
METHODS = [m for m in _all() if not _pick or any(m.name.startswith(p) for p in _pick)]
