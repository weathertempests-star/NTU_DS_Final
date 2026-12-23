"""由 reports/evidence 的執行輸出產生報告用的圖（repo 根目錄執行；只讀檔，不重跑 benchmark）。

    python reports/evidence/make_figures.py

- part2_recall_latency.png：A、B、C 與 C 的壓縮參數變體（part2_variants_q0-999.csv，同一次執行）
- part2_by_selectivity.png：依符合筆數分組的 recall 與平均時間（part2_abc_q0-999.csv）
- *.png（同名於 txt）：把 benchmark 的文字輸出排成圖片，方便放進報告；內容與 txt 逐字相同
"""
import csv
import json
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
INK, MUTE, GRID = "#1b2430", "#5c6773", "#dfe4ea"
EXACT, BASE, OURS = "#52514e", "#2a6fc9", "#d2601a"
plt.rcParams.update({"font.family": ["Segoe UI", "DejaVu Sans"], "font.size": 10, "text.color": INK,
                     "axes.labelcolor": INK, "xtick.color": MUTE, "ytick.color": MUTE, "axes.edgecolor": MUTE,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
                     "axes.axisbelow": True, "savefig.dpi": 200, "savefig.bbox": "tight"})


def load(name):
    rows = defaultdict(list)
    with (HERE / name).open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows[r["method"]].append((int(r["eligible"]), float(r["latency_ms"]), float(r["recall"])))
    return rows


def mean(v):
    return sum(v) / len(v)


def recall_latency():
    rows = load("part2_variants_q0-999.csv")
    rows.pop("spacer(ignore)", None)
    fig, (a, b) = plt.subplots(1, 2, figsize=(9.6, 3.9), gridspec_kw={"width_ratios": [1, 1.35]})
    pts = {m: (mean([x[1] for x in v]), mean([x[2] for x in v])) for m, v in rows.items()}
    for m, (t, r) in pts.items():
        color = EXACT if m == "Exact" else BASE if m.startswith("HNSW") else OURS
        a.scatter(t, r, s=60, color=color, zorder=3)
    for m, dx, ha, text in (("Exact", -8, "right", "A  Exact"), ("HNSW post-filter (cand=100)", 9, "left", "B  HNSW post-filter"),
                            ("default", 0, "center", "C  FilterRouter")):
        t, r = pts[m]
        a.annotate(text, (t, r), (dx, -3 if m.startswith("HNSW") else -20), textcoords="offset points", ha=ha)
    a.set(xscale="log", xlim=(1, 300), ylim=(0.2, 1.04), xlabel="mean latency per query (ms, log scale)", ylabel="recall@10",
          title="A, B and C")
    for m, (t, r) in pts.items():
        if m == "Exact" or m.startswith("HNSW"):
            continue
        b.scatter(t, r, s=95 if m == "default" else 50, color=OURS, marker="D" if m == "default" else "o", zorder=3,
                  edgecolor="white")
        label = "bin512-R1024 (submitted)" if m == "default" else m
        b.annotate(label, (t, r), (9, -4), textcoords="offset points")
    b.set(xlim=(3.1, 7.2), ylim=(0.9895, 1.0005), xlabel="mean latency per query (ms)", title="C: code length and rerank depth")
    fig.tight_layout(w_pad=2.5)
    fig.savefig(HERE / "part2_recall_latency.png")
    plt.close(fig)


def by_selectivity():
    rows = load("part2_abc_q0-999.csv")
    edges = [(1, 1_000, "1–1k"), (1_001, 10_000, "1k–10k"), (10_001, 100_000, "10k–100k"), (100_001, 10**9, ">100k")]
    names = [("Exact", "A  Exact", EXACT)] + [(m, "B  HNSW post-filter", BASE) for m in rows if m.startswith("HNSW")] + \
            [(m, "C  FilterRouter", OURS) for m in rows if m.startswith("FilterRouter")]
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 3.6))
    for i, (m, label, color) in enumerate(names):
        g = [[x for x in rows[m] if lo <= x[0] <= hi] for lo, hi, _ in edges]
        xs = [k + (i - 1) * 0.26 for k in range(len(edges))]
        axes[0].bar(xs, [mean([x[2] for x in v]) for v in g], 0.23, color=color, label=label)
        ys = [mean([x[1] for x in v]) for v in g]
        axes[1].plot(range(len(edges)), ys, color=color, lw=2, marker="o", ms=8, mec="white", mew=1.5)
        for k in (0, len(edges) - 1):          # 對數軸不用長條（沒有零基線），只標兩端的值
            axes[1].annotate(f"{ys[k]:.3g}", (k, ys[k]), (-9 if k == 0 else 9, 0), textcoords="offset points",
                             ha="right" if k == 0 else "left", va="center", fontsize=9)
    for ax, t in zip(axes, ("recall@10", "mean latency per query (ms, log scale)")):
        ax.set_title(t)
        ax.set_xticks(range(len(edges)), [e[2] for e in edges])
        ax.set_xlabel("eligible rows")
        ax.grid(axis="x", visible=False)
    axes[1].set(yscale="log", xlim=(-0.5, len(edges) - 0.5))
    fig.legend(*axes[0].get_legend_handles_labels(), loc="upper center", ncols=3, frameon=False, bbox_to_anchor=(0.5, 1.06))
    fig.tight_layout(w_pad=2.5)
    fig.savefig(HERE / "part2_by_selectivity.png")
    plt.close(fig)


def part1_text():
    """Part I notebook 裡已執行 cell 的文字輸出（環境、建索引、正確性檢查、兩張結果表），逐字取出。"""
    nb = json.loads((HERE.parents[1] / "part1/Term_Project_Part_I_WANDS.ipynb").read_text(encoding="utf-8"))
    pick = ("faiss threads", "build seconds", "pairs: filters identical", "mean_ms    p95_ms  violations")
    lines = []
    for c in nb["cells"]:
        for o in c.get("outputs", []):
            t = "".join(o.get("text", [])) or "".join(o.get("data", {}).get("text/plain", []))
            if any(p in t for p in pick):
                lines += [f"Out [{c['execution_count']}]:"] + t.rstrip().splitlines() + [""]
    (HERE / "part1_execution.txt").write_text("\n".join(lines), encoding="utf-8")


def text_image(txt, keep=lambda line: True):
    lines = [x for x in (HERE / txt).read_text(encoding="utf-8").replace("\r", "").splitlines() if keep(x)]
    font = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 26)
    cw, lh, pad = font.getlength("M"), 36, 36
    im = Image.new("RGB", (int(cw * max(map(len, lines)) + 2 * pad), lh * len(lines) + 2 * pad), "#ffffff")
    d = ImageDraw.Draw(im)
    for i, x in enumerate(lines):
        d.text((pad, pad + i * lh), x, font=font, fill="#1b2430")
    im.save(HERE / (Path(txt).stem + ".png"))


if __name__ == "__main__":
    recall_latency()
    by_selectivity()
    progress = lambda x: "/1000 queries" not in x or x.strip().startswith("1000/")  # 只略過中間的進度列
    for t in ("part2_abc_q0-999.txt", "part2_abc_q1000-1999.txt"):
        text_image(t, progress)
    part1_text()
    for t in ("part1_execution.txt", "part2_survey.txt", "part2_check_filter.txt"):
        text_image(t)
