#!/usr/bin/env python3
"""The software baseline (step 5): the same batches the board runs, filtered on the CPU.

Run it on the KV260's A53 (Srijan, from the repo) and on the ecs server (x86 reference):

    python3 eval/baseline/bitap_baseline.py                       # all points, 20k pairs each
    python3 eval/baseline/bitap_baseline.py --pairs 100000 --out eval/baseline/a53.json

For each throughput point of the board runs (n in {64, 128}, K in {0, 7}, m = n; the batches of
board/bitap_jobs.py's perf set, so the inputs are the same as bitap_host.py's) it times, single-
threaded:
  c       eval/baseline/bitap_cpu.c, compiled here with -O3 (the fair CPU baseline: the same
          bit-parallel algorithm in C, 128-bit vectors as two 64-bit words)
  numpy   board/bitap_jobs.golden_batch: the batch golden, vectorized across pairs
  edlib   edlib's infix (HW) distance with k = K (the usual software filter; an upper bound on what
          a library gives without the bit-parallel trick); pip install edlib, skipped if missing
and checks every result of every method against the batch golden. Writes a JSON with pairs/s per
method and point, and the machine's details. results.md ("Against a CPU") tabulates it, and
eval/make_plots.py plots it against the kernel (eval/plots/baseline.png).
Needs only NumPy (and gcc for the C baseline).
"""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "board"))
import bitap_jobs as bj  # noqa: E402


def build_c(work: Path) -> Path | None:
    cc = shutil.which("gcc") or shutil.which("cc")
    if not cc:
        return None
    exe = work / "bitap_cpu"
    arch = "-mcpu=native" if platform.machine() in ("aarch64", "arm64") else "-march=native"
    r = subprocess.run([cc, "-O3", arch, "-o", str(exe), str(HERE / "bitap_cpu.c")], capture_output=True, text=True)
    if r.returncode:
        r = subprocess.run([cc, "-O3", "-o", str(exe), str(HERE / "bitap_cpu.c")], capture_output=True, text=True)
    return exe if r.returncode == 0 else None


def run_c(exe: Path, job, work: Path, reps: int) -> tuple[float, np.ndarray]:
    d = work / f"job{job.job_id}"
    mem = bj.save([job], d)
    out = subprocess.run([str(exe), str(d), str(reps)], capture_output=True, text=True, check=True).stdout
    rate = float(out.split("pairs/s")[0].split(":")[-1].strip().split()[-1])
    res = np.fromfile(d / "mem_out.bin", dtype="<u4")[job.res_addr:job.res_addr + job.num_pairs]
    del mem
    return rate, res


def run_numpy(job) -> tuple[float, np.ndarray]:
    t = time.perf_counter()
    d, ok, s = bj.golden_batch(job.reads, job.refs, job.K)
    dt = time.perf_counter() - t
    return job.num_pairs / dt, bj.result_words(d, ok, s)


def run_edlib(job) -> tuple[float, np.ndarray] | None:
    try:
        import edlib
    except ImportError:
        return None
    B = bj.BASES
    reads = ["".join(B[c] for c in r) for r in job.reads]
    refs = ["".join(B[c] for c in r) for r in job.refs]
    K = job.K
    t = time.perf_counter()
    dist = np.empty(job.num_pairs, np.int64)
    for p in range(job.num_pairs):
        e = edlib.align(reads[p], refs[p], mode="HW", task="distance", k=K)["editDistance"]
        dist[p] = e if e >= 0 else K + 1
    dt = time.perf_counter() - t
    return job.num_pairs / dt, dist


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pairs", type=int, default=20_000, help="pairs per point (board runs use 100k)")
    ap.add_argument("--reps", type=int, default=3, help="C baseline: repetitions per point")
    ap.add_argument("--out", type=Path, default=None, help="JSON (default eval/baseline/<host>.json)")
    a = ap.parse_args()
    host = platform.node() or "host"
    out = a.out or HERE / f"baseline_{platform.machine()}_{host}.json"
    work = Path(tempfile.mkdtemp(prefix="bitap_baseline_"))
    exe = build_c(work)
    info = {"host": host, "machine": platform.machine(), "processor": platform.processor(),
            "python": platform.python_version(), "numpy": np.__version__, "pairs_per_point": a.pairs,
            "c_baseline": bool(exe), "points": []}
    try:
        info["cpu_model"] = next((l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo")
                                  if l.lower().startswith(("model name", "cpu part"))), None)
    except OSError:
        pass
    ok_all = True
    for job in bj.perf_jobs(pairs=a.pairs):
        pt = {"m": job.m, "n": job.n, "K": job.K, "pairs": job.num_pairs}
        exp = job.expected
        rate, res = run_numpy(job)
        pt["numpy_pairs_per_s"] = rate
        if exe:
            rate, res = run_c(exe, job, work, a.reps)
            good = np.array_equal(res & 0x7F1F, exp & 0x7F1F)
            pt["c_pairs_per_s"], pt["c_correct"] = rate, bool(good)
            ok_all &= good
        e = run_edlib(job)
        if e:
            rate, dist = e
            good = np.array_equal(dist, (exp & 0xF).astype(np.int64))
            pt["edlib_pairs_per_s"], pt["edlib_correct"] = rate, bool(good)
            ok_all &= good
        info["points"].append(pt)
        print(f"n={job.n:3d} K={job.K}: " + ", ".join(f"{k.split('_')[0]} {v:,.0f}/s" for k, v in pt.items()
                                                       if k.endswith("pairs_per_s")))
    info["all_correct"] = bool(ok_all)
    out.write_text(json.dumps(info, indent=1) + "\n")
    print(f"{'BASELINE: PASS' if ok_all else 'BASELINE: FAIL (a method disagrees with the golden)'} -> {out}")
    shutil.rmtree(work, ignore_errors=True)
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
