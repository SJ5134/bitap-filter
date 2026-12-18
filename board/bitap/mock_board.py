#!/usr/bin/env python3
"""Run board/bitap_host.py on the ecs server against a simulated board: no KV260, no PYNQ.

A fake `pynq` module stands in for the board: Overlay knows bitap_mmqueue_0 at 0xA000_0000;
allocate() returns a NumPy buffer with a made-up physical address; MMIO models the two queues as
rtl/bitap_mmqueue.v does (qcmd room, [len | words] packets, qresp occupancy, SLVERR on popping an
empty qresp) with a software kernel behind them that decodes each BitapCmd, reads the pairs at the
word offsets the host sent, runs the golden model and writes the result words. It checks the host's
side of the protocol: flush before the kernel reads, word offsets, queue room, never popping an
empty qresp.

    python board/bitap/mock_board.py                       # corner + rand1k + perf_small
    python board/bitap/mock_board.py --fault result        # the host must report FAIL
    python board/bitap/mock_board.py --fault noresp        # a missing response: FAIL, no hang
    python board/bitap/mock_board.py --overlay-dir build/board/bitap/bitap_bringup/overlay \
        --set corner --set rand10k --set perf                # the overlay directory as the board gets it:
                                                             # its copies of the host code, its vectors/

What it cannot check: anything about the real bus, caches, clocks or the bitstream.
"""
from __future__ import annotations

import argparse
import sys
import types
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "board"))
import bitap_jobs as bj  # noqa: E402

PHYS = 0x3E00_0000
FAULT = None


class _Buf(np.ndarray):
    def flush(self): self._flushed = True
    def invalidate(self): self._invalidated = True
    def freebuffer(self): pass


_bufs: list[_Buf] = []


def allocate(shape, dtype):
    b = np.zeros(shape, dtype=dtype).view(_Buf)
    b._flushed = False
    b.physical_address = PHYS + 0x0100_0000 * len(_bufs)
    _bufs.append(b)
    return b


def _find(word_addr: int, n: int):
    for b in reversed(_bufs):
        base = b.physical_address // 4
        if base <= word_addr and word_addr + n <= base + b.size:
            return b, word_addr - base
    raise RuntimeError(f"kernel access to word {word_addr:#x}..+{n} outside every buffer")


class Overlay:
    def __init__(self, bit):
        self.ip_dict = {"bitap_mmqueue_0": {"phys_addr": 0xA0000000}}


class MMIO:
    DEPTH = 64

    def __init__(self, base, length):
        self.cmd, self.pending, self.resp, self.njobs = [], None, [], 0

    def read(self, off):
        if off < 0x1000:
            return self.DEPTH - len(self.cmd)
        if off == 0x1800:
            return len(self.resp)
        if off == 0x1000:
            if not self.resp:
                raise RuntimeError("SLVERR: the host popped an empty qresp")
            return self.resp.pop(0)
        raise RuntimeError(f"read of {off:#x}")

    def write(self, off, v):
        if off >= 0x800:
            raise RuntimeError(f"write outside qcmd's lower half: {off:#x}")
        if self.pending is None:
            self.pending = v
            return
        self.cmd.append(v)
        if len(self.cmd) == self.pending:
            words, self.cmd, self.pending = self.cmd, [], None
            self._kernel(words)

    def _kernel(self, w):
        job_id, pair_addr, res_addr, P = w[:4]
        m, n, K = w[4] & 0xFF, (w[4] >> 8) & 0xFF, (w[4] >> 16) & 0xF
        self.njobs += 1
        if FAULT == "noresp" and self.njobs == 2:
            return
        if not bj.params_ok(m, n, K):
            self.resp += [job_id, bj.STATUS_BAD_PARAMS]
            return
        if P:
            b, i = _find(pair_addr, bj.PAIR_WORDS * P)
            if not b._flushed:
                raise RuntimeError("the kernel read a buffer the host never flushed")
            words = np.array(b[i:i + bj.PAIR_WORDS * P]).reshape(P, bj.PAIR_WORDS)
            d, ok, s = bj.golden_batch(bj.unpack_seq(words[:, :8], m), bj.unpack_seq(words[:, 8:], n), K)
            res = bj.result_words(d, ok, s)
            if FAULT == "result" and self.njobs == 3:
                res[0] ^= 1
            rb, ri = _find(res_addr, P)
            rb[ri:ri + P] = res
        self.resp += [job_id, bj.STATUS_OK]


def main() -> int:
    global FAULT
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fault", choices=["result", "noresp"])
    ap.add_argument("--set", action="append")
    ap.add_argument("--overlay-dir", type=Path, help="run the host code and vectors/ of an overlay directory")
    a = ap.parse_args()
    FAULT = a.fault
    fake = types.ModuleType("pynq")
    fake.Overlay, fake.MMIO, fake.allocate = Overlay, MMIO, allocate
    sys.modules["pynq"] = fake
    if a.overlay_dir:
        sys.path.insert(0, str(a.overlay_dir.resolve()))
        sys.modules.pop("bitap_jobs", None)
    import bitap_host
    if a.overlay_dir:
        assert Path(bitap_host.__file__).resolve().parent == a.overlay_dir.resolve(), bitap_host.__file__
        globals()["bj"] = bitap_host.bj                  # the kernel model uses the same module
    out = ROOT / "build" / "mock_board"
    out.mkdir(parents=True, exist_ok=True)
    argv = ["--overlay", str(out / "bitap.bit"), "--json", str(out / "results.json"), "--repeat", "1"]
    for s in a.set or ["corner", "rand1k", "perf_small"]:
        argv += ["--set", s]
    if FAULT == "noresp":
        bitap_host.Overlay.run.__defaults__ = (2.0,)        # don't wait a minute for the missing response
    sys.argv = ["bitap_host.py"] + argv
    return bitap_host.main()


if __name__ == "__main__":
    sys.exit(main())
