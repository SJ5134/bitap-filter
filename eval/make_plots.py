#!/usr/bin/env python3
"""The figures of results.md, from the committed tables in eval/ (nothing is re-measured here).

    python eval/make_plots.py          # -> eval/plots/*.png

  throughput.png       pairs/s at 100 MHz in XSI, per n: bring-up kernel, four-lane kernel with each
                       lane, against the target         (eval/timing_sim.md, README section 6.3)
  lanes.png            the two lanes: LUTs and registers per lane in the kernel, fmax alone
                       (eval/kernel_ooc.md, eval/lane_ooc.md, eval/lane_compare.md when it exists)
  kernel_luts.png      post-route LUTs per task, both kernels                  (eval/kernel_ooc.md)
  baseline.png         FPGA kernel against the CPU baselines, if eval/baseline/*.json exist; with the
                       kernel's KV260 measurement when eval/evidence/board/bitap_kernel/bitap_results.json
                       exists
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / "eval"
OUT = EVAL / "plots"

# Validated categorical slots (light surface), assigned by entity, never by rank.
RTL, HLS, BRINGUP, CPU = "#257de0", "#f47230", "#00b894", "#6a4ce2"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({"font.size": 10, "text.color": INK, "axes.labelcolor": INK2, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.edgecolor": "#bdbdbd", "font.family": "DejaVu Sans"})


def num(s: str) -> float:
    return float(re.sub(r"[^\d.]", "", s.split("(")[0].split("–")[0]))


def rows(text: str, first: str) -> list[list[str]]:
    return [[c.strip() for c in l.split("|")[1:-1]] for l in text.splitlines() if l.startswith(f"| {first}")]


def style(ax, ylabel: str | None = None) -> None:
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    if ylabel:
        ax.set_ylabel(ylabel)


def label_bars(ax, bars, fmt="{:,.2f}", pad=0.01) -> None:
    top = ax.get_ylim()[1]
    for b in bars:
        h = b.get_height()
        ax.text(b.get_x() + b.get_width() / 2, h + pad * top, fmt.format(h), ha="center", va="bottom", fontsize=9,
                color=INK)


def throughput() -> None:
    t = (EVAL / "timing_sim.md").read_text()
    mp, cyc = {}, {}
    for v in ("hls_L4", "rtl_L4"):
        for r in rows(t, v):
            mp.setdefault((v, int(r[1])), []).append(num(r[6]))
            cyc.setdefault(int(r[1]), []).append(num(r[4]))
    ns = [64, 128]
    series = [("Bring-up kernel (one task)", BRINGUP, [100 / (n + 24) for n in ns]),
              ("4 lanes, HLS lane", HLS, [sum(mp[("hls_L4", n)]) / len(mp[("hls_L4", n)]) for n in ns]),
              ("4 lanes, RTL lane", RTL, [sum(mp[("rtl_L4", n)]) / len(mp[("rtl_L4", n)]) for n in ns])]
    fig, ax = plt.subplots(figsize=(7.2, 4.0), dpi=150)
    w = 0.26
    for k, (name, col, ys) in enumerate(series):
        bars = ax.bar([i + (k - 1) * w for i in range(len(ns))], ys, w, color=col, edgecolor="white",
                      linewidth=2, label=name)
        ax.set_ylim(0, 7.6)
        if k == 0:
            label_bars(ax, bars)
    for i, n in enumerate(ns):
        tgt = 100 / max(n / 4, 16)
        ax.plot([i - 1.6 * w, i + 1.6 * w], [tgt, tgt], color=INK, linestyle=(0, (4, 3)), linewidth=1.2)
        ax.text(i + 1.62 * w, tgt, f"target {tgt:.2f}", va="center", ha="left", fontsize=8.5, color=INK2)
        got = series[2][2][i]
        c = sum(cyc[n]) / len(cyc[n])
        ax.text(i + 0.5 * w, max(tgt, got) + 0.18, f"{got:.2f} M/s, {c:.1f} cycles/pair\n(either lane)",
                ha="center", va="bottom", fontsize=8.5, color=INK)
    ax.set_xticks(range(len(ns)), [f"n = {n}  (m = n, K = 0 and 7)" for n in ns])
    ax.set_xlim(-0.6, len(ns) - 0.15)
    style(ax, "M pairs/s at 100 MHz (XSI)")
    ax.set_title("Kernel throughput in simulation", loc="left", fontsize=11, color=INK)
    ax.legend(frameon=False, loc="upper right", fontsize=9)
    fig.text(0.01, 0.01, "Source: eval/timing_sim.md (XSI, bj:perf_small, 2,000 pairs per batch); bring-up: n + 24 "
             "cycles per pair (README 6.3)", fontsize=7.5, color=INK2)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(OUT / "throughput.png")
    plt.close(fig)


def lanes() -> None:
    k = (EVAL / "kernel_ooc.md").read_text()
    lane = {v: next(r for r in rows(k, v) if len(r) == 7) for v in ("hls_L4", "rtl_L4")}
    lut = {v: num(re.search(r"\(([\d,]+)\)", lane[v][6]).group(1)) for v in lane}
    ff = {v: num(lane[v][4]) for v in lane}
    rtl_fmax = max(num(r[6]) for r in rows((EVAL / "lane_ooc.md").read_text(), "") if len(r) >= 10 and r[0].isdigit())
    hls_fmax = None
    lc = EVAL / "lane_compare.md"
    if lc.exists():
        vals = [num(r[8]) for r in rows(lc.read_text(), "") if len(r) >= 12 and r[1] == "(a) HLS" and r[8] not in ("", "–")]
        hls_fmax = max(vals) if vals else None
    panels = [("LUTs per lane\n(in the kernel, with its input FIFO)", lut["hls_L4"], lut["rtl_L4"], "{:,.0f}"),
              ("Registers per lane\n(in the kernel)", ff["hls_L4"], ff["rtl_L4"], "{:,.0f}"),
              ("Lane alone: fmax (MHz)\n(out of context, best run)", hls_fmax, rtl_fmax, "{:,.1f}")]
    fig, axs = plt.subplots(1, 3, figsize=(9.6, 3.6), dpi=150)
    for ax, (title, h, r, fmt) in zip(axs, panels):
        xs, ys, cs = [], [], []
        for x, (y, c) in enumerate(((h, HLS), (r, RTL))):
            if y is not None:
                xs.append(x); ys.append(y); cs.append(c)
        bars = ax.bar(xs, ys, 0.6, color=cs, edgecolor="white", linewidth=2)
        ax.set_ylim(0, max(ys) * 1.22)
        label_bars(ax, bars, fmt)
        if h is None:
            ax.text(0, max(ys) * 0.06, "pending:\neval/ooc/\nhls_lane_ooc.py", ha="center", va="bottom", fontsize=8,
                    color=INK2)
        ax.set_xticks([0, 1], ["(a) HLS\none-cycle", "(c) RTL\nsystolic"])
        ax.set_xlim(-0.6, 1.6)
        style(ax)
        ax.set_title(title, fontsize=9.5, color=INK)
    fig.suptitle("The two lanes on the K26 (post-route)", x=0.01, ha="left", fontsize=11, color=INK)
    fig.text(0.01, 0.01, "Sources: eval/kernel_ooc.md (100 MHz, 4-lane kernels), eval/lane_ooc.md (RTL lane alone), "
             "eval/lane_compare.md (HLS lane alone)", fontsize=7.5, color=INK2)
    fig.tight_layout(rect=(0, 0.04, 1, 0.95))
    fig.savefig(OUT / "lanes.png")
    plt.close(fig)


def kernel_luts() -> None:
    k = (EVAL / "kernel_ooc.md").read_text()
    sec = k[k.index("## Where the logic goes"):k.index("## One lane inside the kernel")]
    data = []
    for l in sec.splitlines():
        c = [x.strip() for x in l.split("|")[1:-1]]
        if len(c) == 5 and "→" in c[1] and c[0] != "Task":
            data.append((c[0].replace("`", ""), num(c[1].split("→")[1]), num(c[3].split("→")[1])))
    data = data[::-1]
    fig, ax = plt.subplots(figsize=(8.4, 5.2), dpi=150)
    h = 0.38
    ys = range(len(data))
    b1 = ax.barh([y + h / 2 for y in ys], [d[1] for d in data], h, color=HLS, edgecolor="white", linewidth=2,
                 label="4 lanes, HLS lane (hls_L4)")
    b2 = ax.barh([y - h / 2 for y in ys], [d[2] for d in data], h, color=RTL, edgecolor="white", linewidth=2,
                 label="4 lanes, RTL lane (rtl_L4)")
    xmax = max(max(d[1], d[2]) for d in data)
    for bars in (b1, b2):
        for b in bars:
            ax.text(b.get_width() + xmax * 0.01, b.get_y() + b.get_height() / 2, f"{b.get_width():,.0f}",
                    va="center", fontsize=7.5, color=INK)
    ax.set_yticks(list(ys), [d[0] for d in data], fontsize=8.5)
    ax.set_xlim(0, xmax * 1.15)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.set_xlabel("CLB LUTs, post-route out of context at 100 MHz")
    ax.set_title("Where the kernel's LUTs go", loc="left", fontsize=11, color=INK)
    ax.legend(frameon=False, loc="lower right", fontsize=9)
    fig.text(0.01, 0.01, "Source: eval/kernel_ooc.md, \"Where the logic goes\" (Vivado moves some lane logic into "
             "the FIFOs of the HLS-lane kernel)", fontsize=7.5, color=INK2)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT / "kernel_luts.png")
    plt.close(fig)


def baseline() -> bool:
    files = sorted((EVAL / "baseline").glob("*.json"))
    if not files:
        return False
    t = (EVAL / "timing_sim.md").read_text()
    fpga = {}
    for r in rows(t, "rtl_L4"):
        fpga[(int(r[1]), int(r[2]))] = num(r[6]) * 1e6
    pts = [(64, 0), (64, 7), (128, 0), (128, 7)]
    # (label, colour, values, hatch): the simulated kernel hatched, measured bars solid
    series = [("FPGA kernel, 4 RTL lanes, 100 MHz (XSI)", RTL, [fpga.get(p) for p in pts], "///")]
    board = EVAL / "evidence" / "board" / "bitap_kernel" / "bitap_results.json"
    if board.exists():
        meas = {(r["n"], r["K"]): r["pairs_per_s"] for r in json.loads(board.read_text())["sets"].get("perf", [])}
        series.append(("FPGA kernel on the KV260, measured", RTL, [meas.get(p) for p in pts], None))
    cpu_names = {"0xd03": "Arm Cortex-A53 (KV260)"}       # /proc/cpuinfo gives the A53 as a part number
    cols = {"x86_64": CPU}                                  # each machine keeps its colour across versions
    for f in files:
        d = json.loads(f.read_text())
        col = cols.get(d["machine"], BRINGUP)
        by = {(p["n"], p["K"]): p.get("c_pairs_per_s") for p in d["points"]}
        name = cpu_names.get(d.get("cpu_model"), d.get("cpu_model") or d["machine"])
        series.append((f"CPU, C, 1 core: {name}", col, [by.get(p) for p in pts], None))
    fig, ax = plt.subplots(figsize=(8.4, 4.2), dpi=150)
    w = 0.8 / len(series)
    for k, (name, col, ys, hatch) in enumerate(series):
        xs = [i + (k - (len(series) - 1) / 2) * w for i in range(len(pts))]
        bars = ax.bar([x for x, y in zip(xs, ys) if y], [y / 1e6 for y in ys if y], w,
                      color="white" if hatch else col, edgecolor=col if hatch else "white", hatch=hatch,
                      linewidth=1.2 if hatch else 2, label=name)
        label_bars(ax, bars, "{:,.2f}", pad=0.005)
    ax.set_xticks(range(len(pts)), [f"n = {n}, K = {k}" for n, k in pts])
    style(ax, "M pairs/s")
    ax.set_title("FPGA kernel against the software baseline", loc="left", fontsize=11, color=INK)
    ax.legend(frameon=False, fontsize=8.5)
    fig.text(0.01, 0.01, "Sources: eval/timing_sim.md; eval/evidence/board/bitap_kernel/bitap_results.json; "
             "eval/baseline/*.json (eval/baseline/bitap_baseline.py)", fontsize=7.5, color=INK2)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(OUT / "baseline.png")
    plt.close(fig)
    return True


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    throughput()
    lanes()
    kernel_luts()
    made = ["throughput.png", "lanes.png", "kernel_luts.png"] + (["baseline.png"] if baseline() else [])
    print("eval/plots/: " + ", ".join(made))


if __name__ == "__main__":
    main()
