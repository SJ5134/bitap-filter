#!/usr/bin/env python3
"""Bitap batches for the kernel's memory-mapped runs: packing, commands, the golden and the checks.

One module for every place the whole kernel runs against memory: C simulation and XSI of a kernel
(board/bringup/bringup_build.py), XSI of the memory-mapped top, and the KV260 itself
(board/bitap_host.py). It needs only NumPy, so it runs on the board as it does on the server.

The layout is the initial plan's (plans/initial_plan.md, "Interaction with the PS"):
  - a pair is 16 32-bit words: words 0-7 the read, 8-15 the reference, 2 bits per base
    (A=0, C=1, G=2, T=3), base j in word j >> 4 of its half at bits [2(j&15)+1 : 2(j&15)];
  - BitapCmd {job_id, pair_addr, res_addr, num_pairs, m, n, K}, addresses as word offsets. Five
    words: job_id, pair_addr, res_addr, num_pairs, then m | n << 8 | K << 16 -- what Waveflow's
    serializer gives the plan's field table at 32-bit words (checked against the schema in use by
    board/bringup/bringup_build.py);
  - one result word per pair: dist [3:0], pass [4], start [14:8] (compared only when pass);
  - BitapResp {job_id, status}: two words, status OK = 0 or BAD_PARAMS = 1 (m or n outside
    1..128, or K > 7). A refused job reads and writes nothing.

The golden is the initial plan's bitap_filter. golden_batch() runs it on a whole batch at once in
NumPy (128-bit vectors as two uint64 limbs), fast enough for 100k-pair batches on the A53; it is
checked against the scalar model (model/bitap_golden.py once step 1 has it, else the copy in
verif/rtl/gen_lane_vectors.py) by `python board/bitap_jobs.py --selftest`.
"""
from __future__ import annotations

import json
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

BASES = "ACGT"
PAIR_WORDS = 16
CMD_WORDS = 5
RESP_WORDS = 2
STATUS_OK, STATUS_BAD_PARAMS = 0, 1
SENTINEL = 0xDEADBEEF
U64 = np.uint64


def params_ok(m: int, n: int, K: int) -> bool:
    return 1 <= m <= 128 and 1 <= n <= 128 and 0 <= K <= 7


# ---------------------------------------------------------------- packing
def pack_pairs(reads: np.ndarray, refs: np.ndarray) -> np.ndarray:
    """(P, m) and (P, n) base codes -> (P, 16) uint32 words."""
    P = reads.shape[0]
    out = np.zeros((P, PAIR_WORDS), dtype=np.uint32)
    for half, seq in ((0, reads), (8, refs)):
        for j in range(seq.shape[1]):
            out[:, half + (j >> 4)] |= (seq[:, j].astype(np.uint32) & 3) << np.uint32(2 * (j & 15))
    return out


def unpack_seq(words: np.ndarray, length: int) -> np.ndarray:
    """(P, 8) words -> (P, length) base codes."""
    return np.stack([(words[:, j >> 4] >> np.uint32(2 * (j & 15))) & 3 for j in range(length)],
                    axis=1).astype(np.uint8) if length else np.zeros((words.shape[0], 0), np.uint8)


def cmd_words(job_id: int, pair_addr: int, res_addr: int, num_pairs: int, m: int, n: int, K: int) -> list[int]:
    return [job_id & 0xFFFFFFFF, pair_addr & 0xFFFFFFFF, res_addr & 0xFFFFFFFF, num_pairs & 0xFFFFFFFF,
            (m & 0xFF) | ((n & 0xFF) << 8) | ((K & 0xF) << 16)]


def result_words(dist: np.ndarray, ok: np.ndarray, start: np.ndarray) -> np.ndarray:
    return ((dist.astype(np.uint32) & 0xF) | (ok.astype(np.uint32) << 4)
            | ((np.where(ok, start, 0).astype(np.uint32) & 0x7F) << 8))


# ---------------------------------------------------------------- golden, a batch at a time
class _V:
    """A batch of 128-bit vectors as two uint64 limbs."""
    __slots__ = ("lo", "hi")

    def __init__(self, lo, hi):
        self.lo, self.hi = lo, hi

    def __and__(self, o): return _V(self.lo & o.lo, self.hi & o.hi)
    def __or__(self, o): return _V(self.lo | o.lo, self.hi | o.hi)
    def shl1(self): return _V(self.lo << U64(1), (self.hi << U64(1)) | (self.lo >> U64(63)))
    def bit(self, b: int):
        return ((self.lo >> U64(b)) & U64(1)) if b < 64 else ((self.hi >> U64(b - 64)) & U64(1))


def _const(value: int, P: int) -> _V:
    return _V(np.full(P, value & ((1 << 64) - 1), dtype=U64), np.full(P, value >> 64, dtype=U64))


def golden_batch(reads: np.ndarray, refs: np.ndarray, K: int):
    """The initial plan's bitap_filter on P pairs of one batch (same m, n, K).
    Returns (dist, ok, start) arrays; start is -1 where there is no match."""
    P, m = reads.shape
    n = refs.shape[1]
    ones_int = (1 << m) - 1
    ONES = _const(ones_int, P)
    PM = []
    for c in range(4):
        lo = np.full(P, ones_int & ((1 << 64) - 1), dtype=U64)
        hi = np.full(P, ones_int >> 64, dtype=U64)
        for j in range(m):
            b = m - 1 - j
            hit = reads[:, j] == c
            if b < 64:
                lo[hit] &= ~U64(1 << b)
            else:
                hi[hit] &= ~U64(1 << (b - 64))
        PM.append(_V(lo, hi))
    PM_lo = np.stack([v.lo for v in PM])
    PM_hi = np.stack([v.hi for v in PM])
    R = [_const((ones_int << d) & ones_int, P) for d in range(K + 1)]
    dist = np.full(P, K + 1, dtype=np.int64)
    start = np.full(P, -1, dtype=np.int64)
    cols = np.arange(P)
    for i in range(n - 1, -1, -1):
        sel = refs[:, i]
        pm = _V(PM_lo[sel, cols], PM_hi[sel, cols])
        old = R
        R = [None] * (K + 1)
        R[0] = (old[0].shl1() | pm) & ONES
        for d in range(1, K + 1):
            R[d] = old[d - 1] & old[d - 1].shl1() & R[d - 1].shl1() & (old[d].shl1() | pm) & ONES
        d_i = np.full(P, K + 1, dtype=np.int64)
        for d in range(K, -1, -1):
            d_i = np.where(R[d].bit(m - 1) == 0, d, d_i)
        upd = (d_i <= K) & (d_i <= dist)
        dist = np.where(upd, d_i, dist)
        start = np.where(upd, i, start)
    return dist, dist <= K, start


# ---------------------------------------------------------------- jobs and the memory image
@dataclass
class Job:
    job_id: int
    m: int
    n: int
    K: int
    reads: np.ndarray = field(repr=False)        # (P, m) codes; empty for a refused job
    refs: np.ndarray = field(repr=False)
    num_pairs: int = 0
    pair_addr: int = 0                           # word offsets in the image
    res_addr: int = 0
    expected: np.ndarray | None = field(default=None, repr=False)   # result words

    @property
    def ok(self) -> bool:
        return params_ok(self.m, self.n, self.K)

    @property
    def status(self) -> int:
        return STATUS_OK if self.ok else STATUS_BAD_PARAMS

    def cmd(self, base_word: int = 0) -> list[int]:
        return cmd_words(self.job_id, self.pair_addr + base_word, self.res_addr + base_word,
                         self.num_pairs, self.m, self.n, self.K)


def make_job(job_id, m, n, K, reads=None, refs=None, num_pairs=None) -> Job:
    if reads is None:
        P = num_pairs or 0
        reads = np.zeros((P, max(min(m, 128), 0)), np.uint8)
        refs = np.zeros((P, max(min(n, 128), 0)), np.uint8)
    j = Job(job_id, m, n, K, reads, refs, num_pairs=reads.shape[0] if num_pairs is None else num_pairs)
    if j.ok and j.num_pairs:
        d, ok, s = golden_batch(j.reads, j.refs, K)
        j.expected = result_words(d, ok, s)
    return j


def layout(jobs: list[Job]) -> np.ndarray:
    """Place every job's pairs, then every job's result block (filled with SENTINEL), in one image.
    Sets pair_addr/res_addr. A refused job gets a small sentinel block too: nothing may touch it."""
    addr = 0
    for j in jobs:
        j.pair_addr = addr
        addr += PAIR_WORDS * j.reads.shape[0]
    for j in jobs:
        j.res_addr = addr
        addr += max(j.num_pairs if j.ok else 0, 1)
    mem = np.full(addr, SENTINEL, dtype=np.uint32)
    for j in jobs:
        if j.reads.shape[0]:
            mem[j.pair_addr:j.pair_addr + PAIR_WORDS * j.reads.shape[0]] = pack_pairs(j.reads, j.refs).ravel()
    return mem


def pairs_end(jobs: list[Job]) -> int:
    return max((j.pair_addr + PAIR_WORDS * j.reads.shape[0] for j in jobs), default=0)


def check(jobs: list[Job], mem_in: np.ndarray, mem_out: np.ndarray, resp: list[int]) -> list[str]:
    """Every result word, the untouched pairs and sentinel blocks, one response per job by job_id."""
    fails = []
    for j in jobs:
        blk = mem_out[j.res_addr:j.res_addr + (j.num_pairs if j.ok else 1)]
        if j.ok and j.num_pairs:
            exp = j.expected
            ok_mask = (exp >> 4) & 1
            cmp_mask = np.where(ok_mask == 1, 0x7F1F, 0x1F).astype(np.uint32)   # start only when pass
            bad = np.flatnonzero(((blk ^ exp) & cmp_mask) != 0)
            if bad.size:
                k = int(bad[0])
                fails.append(f"job {j.job_id} (m={j.m} n={j.n} K={j.K}): {bad.size} of {j.num_pairs} results wrong; "
                             f"pair {k}: got {int(blk[k]):#x}, expected {int(exp[k]):#x}")
        else:
            if not np.all(mem_out[j.res_addr:j.res_addr + 1] == SENTINEL):
                fails.append(f"job {j.job_id}: refused or empty, but its result block was written")
    pe = pairs_end(jobs)
    if not np.array_equal(mem_out[:pe], mem_in[:pe]):
        fails.append("the pair region changed")
    got = {}
    for k in range(0, len(resp) - 1, RESP_WORDS):
        got.setdefault(int(resp[k]), []).append(int(resp[k + 1]))
    for j in jobs:
        st = got.pop(j.job_id, [])
        if st != [j.status]:
            fails.append(f"job {j.job_id}: responses with status {st}, expected one with {j.status}")
    if got:
        fails.append(f"responses for unknown job ids {sorted(got)}")
    return fails


# ---------------------------------------------------------------- the sets
def _mutate(rng: random.Random, s: list[int], edits: int) -> list[int]:
    s = list(s)
    for _ in range(edits):
        op = rng.randrange(3)
        if op == 0 and s:
            j = rng.randrange(len(s))
            s[j] = rng.choice([b for b in range(4) if b != s[j]])
        elif op == 1 and len(s) > 1:
            del s[rng.randrange(len(s))]
        else:
            s.insert(rng.randrange(len(s) + 1), rng.randrange(4))
    return s


def random_pairs(rng: random.Random, P: int, m: int, n: int, K: int, planted: float = 0.6):
    """P pairs; a fraction have a copy of the read, with 0..K+2 random edits, planted in the reference."""
    reads = np.array([[rng.randrange(4) for _ in range(m)] for _ in range(P)], np.uint8).reshape(P, m)
    refs = np.array([[rng.randrange(4) for _ in range(n)] for _ in range(P)], np.uint8).reshape(P, n)
    for p in range(P):
        if rng.random() < planted:
            cp = _mutate(rng, list(reads[p]), rng.randrange(K + 3))[:n]
            pos = rng.randrange(n - len(cp) + 1)
            refs[p, pos:pos + len(cp)] = cp
    return reads, refs


def fast_pairs(seed: int, P: int, m: int, n: int, planted: float = 0.6, sub_rate: float = 0.03):
    """Large batches for throughput runs, vectorized: random pairs, a fraction with the read planted
    in the reference with random substitutions."""
    g = np.random.default_rng(seed)
    reads = g.integers(0, 4, (P, m), dtype=np.uint8)
    refs = g.integers(0, 4, (P, n), dtype=np.uint8)
    L = min(m, n)
    pl = g.random(P) < planted
    pos = g.integers(0, n - L + 1, P)
    cp = reads[:, :L].copy()
    sub = g.random((P, L)) < sub_rate
    cp[sub] = (cp[sub] + g.integers(1, 4, int(sub.sum()), dtype=np.uint8)) & 3
    idx = pos[:, None] + np.arange(L)[None, :]
    rows = np.nonzero(pl)[0]
    refs[rows[:, None], idx[rows]] = cp[rows]
    return reads, refs


def seqs(*strs) -> np.ndarray:
    return np.array([[BASES.index(c) for c in s] for s in strs], dtype=np.uint8)


def corner_jobs(seed: int = 6463) -> list[Job]:
    """Batches covering the plan's corner list (execution plan, step 1)."""
    rng = random.Random(seed)
    J: list[Job] = []

    def add(m, n, K, reads=None, refs=None, P=None):
        if reads is None and params_ok(m, n, K):
            reads, refs = random_pairs(rng, P if P is not None else 5, m, n, K)
        J.append(make_job(len(J) + 1, m, n, K, reads, refs, None if reads is not None else (P or 0)))

    add(1, 1, 0, seqs("A", "A", "C", "G", "T"), seqs("A", "C", "C", "T", "T"))     # m = 1, n = 1
    add(1, 1, 7, seqs("A", "C"), seqs("A", "G"))
    add(1, 128, 7)                                                                   # m = 1
    add(128, 1, 7)                                                                   # n = 1, n < m
    add(128, 128, 0)                                                                 # m = n = 128
    add(128, 128, 7)
    r = rng.choices("ACGT", k=128)
    add(128, 128, 3, seqs("".join(r), "".join(r)), seqs("".join(r), "".join(rng.choices("ACGT", k=128))))
    add(100, 40, 7)                                                                  # n < m
    add(64, 128, 0)                                                                  # K = 0
    add(64, 128, 7)                                                                  # K = 7
    add(3, 20, 7)                                                                    # m <= K: level-m rule
    add(7, 64, 7)
    add(2, 5, 2, seqs("AC", "AC", "GT"), seqs("TTTTT", "GACTA", "AAAAA"))
    add(4, 16, 0, seqs("ACGT", "ACGT"), seqs("ACGTTTACGTTTACGT", "TTTTTTTTTTTTTTTT"))  # exact; equal starts
    add(5, 19, 1, seqs("ACGTA"), seqs("ACGTCCCACGTGGGACGTT"))
    add(4, 64, 0, seqs("AAAA"), seqs("A" * 64))                                      # many equal best starts
    add(50, 128, 2, *random_pairs(rng, 3, 50, 128, 2, planted=0.0))                  # no match within K
    for P in (0, 1, 3, 5):                                                           # num_pairs = 0, 1, 3, 5
        add(32, 96, 4, P=P)
    for (m, n, K) in ((0, 64, 3), (129, 64, 3), (64, 0, 3), (64, 129, 3), (64, 64, 8)):   # refused
        add(m, n, K, P=3)
    for m in (8, 9, 31, 32, 33, 63, 64, 65, 127):                                    # word boundaries
        add(m, 128, rng.randrange(8))
    return J


def random_jobs(total: int, per_job: int = 100, seed: int = 6463) -> list[Job]:
    rng = random.Random(f"{seed}-rand{total}")
    J = []
    while sum(j.num_pairs for j in J) < total:
        P = min(per_job, total - sum(j.num_pairs for j in J))
        m, n, K = rng.randint(1, 128), rng.randint(1, 128), rng.randrange(8)
        reads, refs = random_pairs(rng, P, m, n, K)
        J.append(make_job(len(J) + 1, m, n, K, reads, refs))
    return J


def perf_jobs(pairs: int = 100_000, ns=(64, 128), Ks=(0, 7), m: int | None = None, seed: int = 6463) -> list[Job]:
    """One batch per (n, K): the plan's throughput points. m = n unless given."""
    J = []
    for n in ns:
        for K in Ks:
            mm = m or n
            reads, refs = fast_pairs(seed + 97 * n + K, pairs, mm, n)
            J.append(make_job(len(J) + 1, mm, n, K, reads, refs))
    return J


SETS = {
    "corner": lambda: corner_jobs(),
    "rand1k": lambda: random_jobs(1000),
    "rand10k": lambda: random_jobs(10_000),
    "rand100k": lambda: random_jobs(100_000, per_job=1000),
    "perf": lambda: perf_jobs(),
    "perf_small": lambda: perf_jobs(pairs=2000),
}


# ---------------------------------------------------------------- files
def save(jobs: list[Job], d: Path) -> np.ndarray:
    """d/mem_in.bin (the image), d/cmds.bin (every command, addresses from word 0), d/jobs.json."""
    d.mkdir(parents=True, exist_ok=True)
    mem = layout(jobs)
    mem.astype("<u4").tofile(d / "mem_in.bin")
    np.array([w for j in jobs for w in j.cmd()], dtype="<u4").tofile(d / "cmds.bin")
    exp = np.concatenate([j.expected for j in jobs if j.expected is not None] or [np.zeros(0, np.uint32)])
    exp.astype("<u4").tofile(d / "expected.bin")
    meta = [{"job_id": j.job_id, "m": j.m, "n": j.n, "K": j.K, "num_pairs": j.num_pairs,
             "pair_addr": j.pair_addr, "res_addr": j.res_addr, "status": j.status} for j in jobs]
    (d / "jobs.json").write_text(json.dumps({"mem_words": int(mem.size), "jobs": meta}, indent=1) + "\n")
    return mem


def load(d: Path) -> tuple[list[Job], np.ndarray]:
    """The jobs save() wrote, with their expected result words (no golden run needed)."""
    meta = json.loads((d / "jobs.json").read_text())
    mem = np.fromfile(d / "mem_in.bin", dtype="<u4")
    exp = np.fromfile(d / "expected.bin", dtype="<u4")
    jobs, k = [], 0
    for x in meta["jobs"]:
        P = x["num_pairs"] if params_ok(x["m"], x["n"], x["K"]) else 0
        w = mem[x["pair_addr"]:x["pair_addr"] + PAIR_WORDS * P].reshape(P, PAIR_WORDS)
        j = Job(x["job_id"], x["m"], x["n"], x["K"], unpack_seq(w[:, :8], min(max(x["m"], 0), 128)),
                unpack_seq(w[:, 8:], min(max(x["n"], 0), 128)), num_pairs=x["num_pairs"],
                pair_addr=x["pair_addr"], res_addr=x["res_addr"])
        if j.ok and j.num_pairs:
            j.expected = exp[k:k + j.num_pairs]
            k += j.num_pairs
        jobs.append(j)
    return jobs, mem


# ---------------------------------------------------------------- self-test
def _scalar_golden():
    root = Path(__file__).resolve().parents[1]
    p = root / "model" / "bitap_golden.py"
    if p.exists():
        sys.path.insert(0, str(p.parent))
        import bitap_golden  # type: ignore
        return bitap_golden.bitap_filter, "model/bitap_golden.py"
    sys.path.insert(0, str(root / "verif" / "rtl"))
    import gen_lane_vectors  # type: ignore
    return (lambda read, ref, K: gen_lane_vectors.bitap_trace(read, ref, K)[0]), "verif/rtl/gen_lane_vectors.py"


def selftest() -> None:
    gold, where = _scalar_golden()
    npairs = 0
    for jobs in (corner_jobs(), random_jobs(1000), perf_jobs(pairs=200)):
        for j in jobs:
            if not (j.ok and j.num_pairs):
                continue
            # packing round trip
            w = pack_pairs(j.reads, j.refs)
            assert np.array_equal(unpack_seq(w[:, :8], j.m), j.reads) and np.array_equal(unpack_seq(w[:, 8:], j.n), j.refs)
            for p in range(j.num_pairs):
                read = "".join(BASES[c] for c in j.reads[p])
                ref = "".join(BASES[c] for c in j.refs[p])
                d, ok, s = gold(read, ref, j.K)
                e = int(j.expected[p])
                assert (e & 0xF) == d and ((e >> 4) & 1) == int(ok) and (not ok or ((e >> 8) & 0x7F) == s), \
                    f"job {j.job_id} pair {p}: batch golden {e:#x}, scalar {(d, ok, s)}"
                npairs += 1
    print(f"selftest: batch golden == {where} on {npairs} pairs; packing round-trips")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--set", choices=list(SETS))
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    if a.selftest:
        selftest()
    if a.set:
        jobs = SETS[a.set]()
        mem = save(jobs, a.out)
        print(f"{a.set}: {len(jobs)} jobs, {sum(j.num_pairs for j in jobs if j.ok)} pairs, "
              f"{mem.size} words -> {a.out}")
