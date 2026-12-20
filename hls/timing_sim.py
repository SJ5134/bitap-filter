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

Latency per batch comes from the corner set's memory-mapped run with commands 2,000 cycles apart
(gap2000): from the cycle the host model finished writing a command into qcmd (cmd_sent/cycles.bin)
to the cycle it finished reading that batch's response from qresp. That is the latency the A53 sees,
through the queues. The script checks that each response came before the next command, so no batch
waits behind another.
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


# Corner-set batches for the latency table: (label, test on a vectors/corner/jobs.json entry); the
# first batch that passes each test is used.
LAT_CASES = [
    ("refused (`BAD_PARAMS`)", lambda j: j["status"] != 0),
    ("empty (`num_pairs` = 0)", lambda j: j["status"] == 0 and j["num_pairs"] == 0),
    ("1 pair, n = 8", lambda j: j["status"] == 0 and j["num_pairs"] == 1 and j["n"] == 8),
    ("1 pair, n = 64", lambda j: j["status"] == 0 and j["num_pairs"] == 1 and j["n"] == 64),
    ("1 pair, n = 128", lambda j: j["status"] == 0 and j["num_pairs"] == 1 and j["n"] == 128),
    ("2 pairs, n = 128", lambda j: j["status"] == 0 and j["num_pairs"] == 2 and j["n"] == 128),
    ("5 pairs, n = 128", lambda j: j["status"] == 0 and j["num_pairs"] == 5 and j["n"] == 128),
    ("17 pairs, n = 96", lambda j: j["status"] == 0 and j["num_pairs"] == 17 and j["n"] == 96),
]


def latencies(variant: str) -> dict:
    """job_id -> cycles from command written to response read, in the corner set's gap2000 run."""
    import numpy as np
    d = ROOT / "build" / "mm" / "bitap_kernel" / f"{variant}-corner"
    s, c = d / "results" / "summary.json", d / "xsi_mm" / "gap2000" / "cmd_sent" / "cycles.bin"
    if not (s.exists() and c.exists()):
        raise SystemExit(f"{d} has no gap2000 run: run hls/bitap_build.py for {variant} with --xsi-set corner")
    resp = {int(k): v for k, v in json.loads(s.read_text())["mm"]["gap2000"]["resp_cycle_by_job"].items()}
    cmd = np.fromfile(c, dtype="<u8").tolist()
    jobs = json.loads((ROOT / "vectors" / "corner" / "jobs.json").read_text())["jobs"]
    out = {}
    for k, j in enumerate(jobs):
        if k + 1 < len(cmd) and resp[j["job_id"]] >= cmd[k + 1]:
            raise SystemExit(f"{variant}: batch {j['job_id']} overlaps the next command; latency not isolated")
        out[j["job_id"]] = resp[j["job_id"]] - cmd[k]
    return out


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
    jobs = json.loads((ROOT / "vectors" / "corner" / "jobs.json").read_text())["jobs"]
    lat = {v: latencies(v) for v in variants}
    lines += ["", "# Latency per batch in XSI", "",
              "From the corner set's memory-mapped run with commands 2,000 cycles apart, so each batch runs "
              "alone: cycles from the host writing the command into `qcmd` to the host reading the "
              "response from `qresp`, as the A53 will. m and K do not change it. Source: "
              "`build/mm/bitap_kernel/<variant>-corner/` (`results/summary.json` and "
              "`xsi_mm/gap2000/cmd_sent/`); the response cycles are also committed in "
              "`eval/evidence/xsi/<variant>-corner.json`.", "",
              "| Batch | m | n | K | Pairs | " + " | ".join(f"{v} (cycles)" for v in variants) + " |",
              "|---|---|---|---|---|" + "---|" * len(variants)]
    for label, test in LAT_CASES:
        j = next((j for j in jobs if test(j)), None)
        if j is None:
            continue
        lines.append(f"| {label} | {j['m']} | {j['n']} | {j['K']} | {j['num_pairs']} | "
                     + " | ".join(f"{lat[v][j['job_id']]:,}" for v in variants) + " |")
    one = [j for j in jobs if j["status"] == 0 and j["num_pairs"] == 1]
    for v in variants:
        offs = sorted({lat[v][j["job_id"]] - j["n"] for j in one})
        if len(offs) == 1:
            lines.append("")
            lines.append(f"{v}: one pair takes {offs[0]} + n cycles, on every one-pair batch of the corner set "
                         f"({len(one)} batches).")
    out = ROOT / "eval" / "timing_sim.md"
    out.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"-> {out}")


if __name__ == "__main__":
    main()
