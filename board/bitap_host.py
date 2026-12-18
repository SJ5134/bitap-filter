#!/usr/bin/env python3
"""Run the Bitap overlay on the KV260: correctness on the vector sets, and pairs/s.

Runs ON THE BOARD (Kria-PYNQ), as root in PYNQ's virtual environment, from the overlay directory
board/bitap/build_overlay.sh writes (bitap.bit, bitap.hwh, this file, bitap_jobs.py, vectors/):

    python3 bitap_host.py                         # corner + rand10k (correctness), perf (pairs/s)
    python3 bitap_host.py --set corner            # one set
    python3 bitap_host.py --set rand100k --set perf --json results.json

Vector sets come from vectors/<set>/ when that directory exists (written on the server by
bitap_jobs.py, expected results from the golden model there), else they are generated here with
bitap_jobs.py (NumPy golden; slower on the A53).

Per set:
  correctness  every batch of the set queued at once: commands are written into qcmd as room allows
               (5 words each, [len | words]), responses popped from qresp as they arrive (its
               occupancy at +0x1800 is read first: popping an empty qresp is an SLVERR, an external
               abort on the A53). Then every result word, the untouched pairs, the untouched result
               blocks of refused and empty batches, and one response per batch with its status are
               checked (bitap_jobs.check).
  pairs/s      the perf set's batches one at a time, each alone in the kernel: wall time from the
               first command word to its response, so it includes the host's polling and the
               kernel's whole batch (reads, compute, writes, the write's acknowledgement).

Memory: one pynq buffer per run, flushed before the commands (the HP ports are not coherent) and
invalidated before the results are read. A command's addresses are word offsets: the buffer's
physical address / 4 plus the word's index.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
for p in (HERE, HERE.parent / "board"):          # the overlay directory, or the repo's board/
    if (p / "bitap_jobs.py").exists():
        sys.path.insert(0, str(p))
        break
import bitap_jobs as bj  # noqa: E402

QCMD = 0x0000           # queue in: [len | words]; a read returns the free room (words)
QRESP = 0x1000          # queue out: a read pops one word
QRESP_COUNT = 0x1800    # words waiting in qresp
WINDOW = 0x2000
DEFAULT_BASE = 0xA0000000   # board/bitap/bd_bitap.tcl


class Overlay:
    """The loaded bitstream, its queues, and DDR buffers."""

    def __init__(self, bit: Path):
        from pynq import MMIO, Overlay as PynqOverlay
        self.ol = PynqOverlay(str(bit))
        base = None
        for name, ip in self.ol.ip_dict.items():
            if "bitap_mmqueue" in name:
                base = ip.get("phys_addr")
        self.base = base if base is not None else DEFAULT_BASE
        self.q = MMIO(self.base, WINDOW)

    def idle_check(self) -> list[str]:
        room, waiting = self.q.read(QCMD), self.q.read(QRESP_COUNT)
        out = []
        if room == 0:
            out.append("qcmd reports no room at idle: is the PL clock running?")
        if waiting:
            out.append(f"qresp holds {waiting} words from an earlier run (drained)")
            for _ in range(waiting):
                self.q.read(QRESP)
        return out

    def run(self, jobs: list[bj.Job], timeout_s: float = 60.0) -> dict:
        """Queue every job, collect every response, check. Returns the run's record."""
        from pynq import allocate
        mem = bj.layout(jobs)
        buf = allocate(shape=(mem.size,), dtype=np.uint32)
        try:
            buf[:] = mem
            buf.flush()
            phys = int(buf.physical_address)
            w0 = phys // 4
            if phys % 4 or w0 + mem.size >= 1 << 31:
                raise RuntimeError(f"buffer at {phys:#x} is not reachable with the movers' word offsets")
            cmds = [j.cmd(w0) for j in jobs]
            resp: list[int] = []
            k = 0
            t0 = time.perf_counter()
            while k < len(cmds) or len(resp) < bj.RESP_WORDS * len(jobs):
                progressed = False
                if k < len(cmds) and self.q.read(QCMD) >= len(cmds[k]):
                    self.q.write(QCMD, len(cmds[k]))
                    for i, w in enumerate(cmds[k]):
                        self.q.write(QCMD + 4 * (i + 1), int(w))
                    k += 1
                    progressed = True
                waiting = self.q.read(QRESP_COUNT)
                for _ in range(waiting):
                    resp.append(int(self.q.read(QRESP)))
                progressed |= waiting > 0
                if not progressed and time.perf_counter() - t0 > timeout_s:
                    break
            t1 = time.perf_counter()
            buf.invalidate()
            out = np.array(buf, dtype=np.uint32)
        finally:
            buf.freebuffer()
        fails = bj.check(jobs, mem, out, resp)
        pairs = sum(j.num_pairs for j in jobs if j.ok)
        return {"jobs": len(jobs), "pairs": pairs, "seconds": t1 - t0,
                "pairs_per_s": pairs / (t1 - t0) if t1 > t0 else None,
                "responses": len(resp) // bj.RESP_WORDS, "passed": not fails, "failures": fails[:20],
                "buffer_phys": hex(phys)}


def get_set(name: str) -> list[bj.Job]:
    d = HERE / "vectors" / name
    if (d / "jobs.json").exists():
        jobs, _ = bj.load(d)
        return jobs
    print(f"  (generating {name} here: no {d})")
    return bj.SETS[name]()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--overlay", type=Path, default=HERE / "bitap.bit")
    ap.add_argument("--set", action="append", help="vector sets (default: corner, rand10k, perf)")
    ap.add_argument("--repeat", type=int, default=3, help="pairs/s runs per perf batch (the median is kept)")
    ap.add_argument("--json", type=Path, default=HERE / "bitap_results.json")
    a = ap.parse_args()
    sets = a.set or ["corner", "rand10k", "perf"]

    ov = Overlay(a.overlay)
    print(f"overlay {a.overlay.name}: queues at {ov.base:#x}")
    for note in ov.idle_check():
        print("  note:", note)
    results = {"overlay": str(a.overlay), "base": hex(ov.base), "date": time.strftime("%Y-%m-%d %H:%M"),
               "sets": {}}
    ok = True
    for name in sets:
        jobs = get_set(name)
        if name.startswith("perf"):
            rows = []
            for j in jobs:
                runs = [ov.run([j]) for _ in range(max(a.repeat, 1))]
                good = all(r["passed"] for r in runs)
                ok &= good
                sec = float(np.median([r["seconds"] for r in runs]))
                rows.append({"m": j.m, "n": j.n, "K": j.K, "pairs": j.num_pairs, "seconds": sec,
                             "pairs_per_s": j.num_pairs / sec, "passed": good,
                             "failures": [f for r in runs for f in r["failures"]][:5]})
                print(f"  {name}: m={j.m:3d} n={j.n:3d} K={j.K}: {j.num_pairs} pairs in {sec * 1e3:8.2f} ms = "
                      f"{j.num_pairs / sec / 1e6:6.3f} M pairs/s  {'PASS' if good else 'FAIL'}")
            results["sets"][name] = rows
        else:
            r = ov.run(jobs)
            ok &= r["passed"]
            results["sets"][name] = r
            print(f"  {name}: {r['jobs']} batches, {r['pairs']} pairs, {r['responses']} responses, "
                  f"{r['seconds'] * 1e3:.1f} ms: {'PASS' if r['passed'] else 'FAIL'}")
            for f in r["failures"][:10]:
                print("    FAIL:", f)
    results["passed"] = ok
    a.json.write_text(json.dumps(results, indent=1) + "\n")
    print(f"BOARD BITAP: {'PASS' if ok else 'FAIL'} (results in {a.json})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
