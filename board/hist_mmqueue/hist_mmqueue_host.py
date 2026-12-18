#!/usr/bin/env python3
"""The board pipe-cleaner's host: run the course histogram demo's five jobs on the KV260.

Runs ON THE BOARD (Kria-PYNQ), from a directory holding hist_mmqueue.bit, hist_mmqueue.hwh,
mem_in.bin and jobs.json (board/hist_mmqueue/build.sh puts all of them in its overlay/ directory):

    sudo -E python3 hist_mmqueue_host.py            # or run it from hist_mmqueue.ipynb

What it settles before the Bitap kernel exists (plans/execution_plan.md, step 2):
  - addressing: the kernel's m_axi ports have offset off and DDR is mapped from 0 on HP0/HP1, so
    a command's word offset is the physical byte address / 4;
  - caches: the HP ports are not coherent, so the host flushes the buffer before the kernel reads
    it and invalidates it before reading what the kernel wrote;
  - the memory-mapped queues: qcmd at +0x0000 (write [len | words]; a read returns the free room),
    qresp at +0x1000 (a read pops one word; a read of +0x1800 returns how many are waiting).
    Reading an empty qresp returns SLVERR, which the A53 takes as an external abort, so the host
    always reads the occupancy first.

Checks, against NumPy on the board: every count of every accepted job; the refused job's count
block still holds the sentinel; the samples are untouched; exactly one response per job, with its
status (matched by job_id, in any order). Exit status 0 only if everything matches.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent

QCMD = 0x0000           # queue in: [len | words]; read = free room
QCMD_THRESH = 0x0800    # irq_cmd threshold (unused here: the host polls)
QRESP = 0x1000          # queue out: read pops a word
QRESP_COUNT = 0x1800    # read = words waiting
WINDOW = 0x2000


def load_overlay(bit: Path):
    from pynq import Overlay
    ol = Overlay(str(bit))
    base = None
    for name, ip in ol.ip_dict.items():
        if "hist_mmqueue" in name:
            base = ip.get("phys_addr")
    if base is None:
        base = 0xA0000000          # bd_hist_mmqueue.tcl's address
    return ol, base


def run(bit: Path = HERE / "hist_mmqueue.bit", timeout_s: float = 5.0, verbose: bool = True) -> bool:
    from pynq import MMIO, allocate

    info = json.loads((HERE / "jobs.json").read_text())
    mem_in = np.fromfile(HERE / "mem_in.bin", dtype="<u4")
    nbins, max_n, sentinel = info["nbins"], info["max_n"], info["sentinel"]
    jobs = info["jobs"]
    resp_words = info["resp_words"]

    ol, base = load_overlay(bit)
    q = MMIO(base, WINDOW)
    buf = allocate(shape=(len(mem_in),), dtype=np.uint32)
    buf[:] = mem_in
    buf.flush()                                  # the kernel reads DDR, not the A53's caches
    w0 = buf.physical_address // 4               # word offset of buf[0]
    if buf.physical_address % 4 or w0 + len(mem_in) >= 1 << 32:
        raise RuntimeError(f"buffer at {buf.physical_address:#x} is not reachable with 32-bit word offsets")
    if verbose:
        print(f"queues at {base:#x}; buffer at physical {buf.physical_address:#x} (word offset {w0:#x})")

    # --- commands: one packet [len | job_id, data_addr, n, cnt_addr, shift] each, as room allows
    t0 = time.perf_counter()
    for j in jobs:
        words = [j["job_id"], j["data_addr"] + w0, j["n"], j["cnt_addr"] + w0, j["shift"]]
        while q.read(QCMD) < len(words):
            if time.perf_counter() - t0 > timeout_s:
                raise RuntimeError("qcmd never had room")
        q.write(QCMD, len(words))
        for k, w in enumerate(words):
            q.write(QCMD + 4 * (k + 1), int(w) & 0xFFFFFFFF)

    # --- responses: poll the occupancy, then pop
    resp = []
    while len(resp) < resp_words * len(jobs):
        n = q.read(QRESP_COUNT)
        for _ in range(n):
            resp.append(q.read(QRESP))
        if not n and time.perf_counter() - t0 > timeout_s:
            break
    t1 = time.perf_counter()
    buf.invalidate()                             # see what the kernel wrote, not stale cache lines
    mem_out = np.array(buf, dtype=np.uint32)

    # --- checks, against NumPy
    fails = []
    for j in jobs:
        got = mem_out[j["cnt_addr"]:j["cnt_addr"] + nbins]
        if j["n"] <= max_n:
            x = mem_in[j["data_addr"]:j["data_addr"] + j["n"]].astype(np.int64)
            exp = np.bincount(np.minimum(x >> j["shift"], nbins - 1), minlength=nbins).astype(np.uint32)
            if j["golden_counts"] is not None and list(exp) != j["golden_counts"]:
                fails.append(f"job {j['job_id']}: NumPy here disagrees with the server's golden")
            if not np.array_equal(got, exp):
                bad = np.flatnonzero(got != exp)
                fails.append(f"job {j['job_id']}: {len(bad)} counts wrong, first bin {bad[0]}: "
                             f"got {got[bad[0]]:#x}, expected {exp[bad[0]]}")
        elif not np.all(got == sentinel):
            fails.append(f"job {j['job_id']}: refused, but its counts were written")
    if not np.array_equal(mem_out[:info["counts_base"]], mem_in[:info["counts_base"]]):
        fails.append("the sample region changed")
    got_resps = [(resp[k], resp[k + 1]) for k in range(0, len(resp) - 1, resp_words)]
    for j in jobs:
        st = [s for (jid, s) in got_resps if jid == j["job_id"]]
        if st != [j["status"]]:
            fails.append(f"job {j['job_id']}: responses with status {st}, expected one with {j['status']}")
    if len(resp) != resp_words * len(jobs):
        fails.append(f"{len(resp)} response words, expected {resp_words * len(jobs)}")

    if verbose:
        print(f"{len(jobs)} jobs, {len(resp) // resp_words} responses in {1e3 * (t1 - t0):.2f} ms: {got_resps}")
        for f in fails:
            print("FAIL:", f)
        print("BOARD HIST: PASS" if not fails else f"BOARD HIST: FAIL ({len(fails)})")
    buf.freebuffer()
    return not fails


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
