#!/usr/bin/env python3
"""Cycles per pair from XSI (step 3, Sunday morning): eval/timing_sim.md.

    python hls/bitap_build.py --lanes 4 --set corner --xsi-set bj:perf_small    # on the ecs server
    python hls/bitap_build.py --lane rtl --lanes 4 --set corner --xsi-set bj:perf_small
    python hls/timing_sim.py hls_L4 rtl_L4                                      # -> eval/timing_sim.md

bj:perf_small is board/bitap_jobs.py's throughput set at 2,000 pairs per batch: (n, K) = (64, 0),
(64, 7), (128, 0), (128, 7), m = n, queued back to back. board/bitap/mm_build.py records the cycle
each response's last word left the memory-mapped queue (the host model reads it as the A53 will);
cycles per pair for batch k is (cycle_k - cycle_{k-1}) / pairs, for k = 1 from cycle 0, so it
includes the batch's share of the pipeline's fill. The target is the README's section 4: max(n/L, 16)
cycles per pair (16 = one 16-word record per cycle on the 32-bit read mover).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLOCK_MHZ = 100


def rows(variant: str):
    s = ROOT / "build" / "mm" / "bitap_kernel" / f"{variant}-bj_perf_small" / "results" / "summary.json"
    if not s.exists():
        raise SystemExit(f"{s} missing: run hls/bitap_build.py for {variant} with --xsi-set bj:perf_small")
    summ = json.loads(s.read_text())
    cyc = {int(k): v for k, v in summ["mm"]["gap0"]["resp_cycle_by_job"].items()}
    sys.path.insert(0, str(ROOT / "board"))
    import bitap_jobs as bj
    jobs = bj.SETS["perf_small"]()
    L = int(variant.split("_L")[1])
    prev = 0
    for j in jobs:
        c = cyc[j.job_id]
        cpp = (c - prev) / j.num_pairs
        target = max(j.n / L, 16)
        yield dict(variant=variant, n=j.n, K=j.K, pairs=j.num_pairs, cycles=c - prev, cpp=cpp, target=target,
                   mpairs=CLOCK_MHZ / cpp, passed=summ["mm"]["gap0"]["passed"])
        prev = c


def main() -> None:
    variants = sys.argv[1:] or ["hls_L4"]
    lines = ["# Cycles per pair in XSI", "",
             "Made by `hls/timing_sim.py` from `board/bitap/mm_build.py`'s memory-mapped runs (commands back "
             "to back) of `bj:perf_small`: four batches of 2,000 pairs, m = n. Target: max(n/L, 16) cycles "
             f"per pair (README section 4). Pairs/s at {CLOCK_MHZ} MHz.", "",
             "| Kernel | n | K | Cycles | Cycles per pair | Target | M pairs/s | Correct |",
             "|---|---|---|---|---|---|---|---|"]
    for v in variants:
        for r in rows(v):
            lines.append(f"| {r['variant']} | {r['n']} | {r['K']} | {r['cycles']:,} | {r['cpp']:.1f} | "
                         f"{r['target']:.0f} | {r['mpairs']:.2f} | {'yes' if r['passed'] else 'NO'} |")
    out = ROOT / "eval" / "timing_sim.md"
    out.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"-> {out}")


if __name__ == "__main__":
    main()
