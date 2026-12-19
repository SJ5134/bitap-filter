#!/usr/bin/env python3
"""Step 1's test vectors: vectors/<set>/, from model/bitap_golden.py.

    python model/gen_vectors.py                       # corner, rand1k (committed), rand10k, rand100k
    python model/gen_vectors.py --set corner --set rand1k
    python model/gen_vectors.py --verify vectors/corner

A set is a list of batches (jobs). Every batch has one (m, n, K), as a BitapCmd does; refused batches
(m or n outside 1..128, or K > 7) are part of the corner set. Files, as plans/execution_plan.md
("Vector files") and docs/interfaces.md fix them:

    pairs.hex     the pair region of the DDR image: 16 words per pair, one 8-hex-digit word per line,
                  every batch's records back to back from word 0 (a refused batch keeps num_pairs
                  zero records, which the kernel must not touch)
    tokens.hex    every valid pair's step tokens, in pair order, i = n-1 down to 0: one 37-hex-digit
                  token per line (147 bits, rtl/bitap_pkg.sv layout)
    rdump.txt     per valid pair 'pair <p> m <m> n <n> K <K> dmax <dmax>', then per base i (n-1 down
                  to 0) '<i> <R[0]> .. <R[dmax]> <hit>': i decimal, R as 32 hex digits, the hit word as
                  3 hex digits. Lines starting with '#' are comments
    expected.hex  one result word per valid pair, in pair order (8 hex digits)
    jobs.json     the batches as commands (job_id, pair_addr, res_addr, num_pairs, m, n, K, status, and
                  the five BitapCmd words), the image size and each file's sha256

Addresses are word offsets in one image: the pair region from word 0, then each batch's result block
(num_pairs words; one sentinel word for a refused or empty batch). That is board/bitap_jobs.py's
layout(), so the kernel testbenches and the board host place a set identically.

rand10k and rand100k are not committed (too large); this script regenerates them bit-identically
(fixed seeds), and jobs.json's sha256 values say whether two copies agree. --no-lane-files skips
tokens.hex and rdump.txt (rand100k's would be about 1 GB).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import bitap_golden as bg  # noqa: E402

BASES = bg.BASES
PAIR_WORDS = 16
STATUS_OK, STATUS_BAD_PARAMS = 0, 1
SEED = 6463


# ---------------------------------------------------------------- packing (initial plan, "Interaction with the PS")
def pack_seq(seq: str) -> list[int]:
    """Up to 128 bases -> 8 words: base j in word j >> 4, bits [2(j&15)+1 : 2(j&15)]."""
    w = [0] * 8
    for j, c in enumerate(seq):
        w[j >> 4] |= BASES.index(c) << (2 * (j & 15))
    return w


def unpack_seq(words: list[int], length: int) -> str:
    return "".join(BASES[(words[j >> 4] >> (2 * (j & 15))) & 3] for j in range(length))


def pack_pair(read: str, ref: str) -> list[int]:
    return pack_seq(read) + pack_seq(ref)


def cmd_words(job_id: int, pair_addr: int, res_addr: int, num_pairs: int, m: int, n: int, K: int) -> list[int]:
    """BitapCmd at 32-bit words, as Waveflow serializes schema/bitap_schema.py's BitapCmd."""
    return [job_id & 0xFFFFFFFF, pair_addr & 0xFFFFFFFF, res_addr & 0xFFFFFFFF, num_pairs & 0xFFFFFFFF,
            (m & 0xFF) | ((n & 0xFF) << 8) | ((K & 0xF) << 16)]


# ---------------------------------------------------------------- batches
@dataclass
class Job:
    job_id: int
    m: int
    n: int
    K: int
    pairs: list = field(default_factory=list)     # [(read, ref)]; empty for a refused batch
    num_pairs: int = 0                            # what the command says (a refused batch keeps its count)
    pair_addr: int = 0
    res_addr: int = 0

    @property
    def ok(self) -> bool:
        return bg.params_ok(self.m, self.n, self.K)

    @property
    def status(self) -> int:
        return STATUS_OK if self.ok else STATUS_BAD_PARAMS


def mutate(rng: random.Random, s: str, edits: int) -> str:
    s = list(s)
    for _ in range(edits):
        op = rng.randrange(3)
        if op == 0 and s:                                       # substitution
            j = rng.randrange(len(s))
            s[j] = rng.choice([b for b in BASES if b != s[j]])
        elif op == 1 and len(s) > 1:                            # deletion
            del s[rng.randrange(len(s))]
        else:                                                   # insertion
            s.insert(rng.randrange(len(s) + 1), rng.choice(BASES))
    return "".join(s)


def rand_seq(rng: random.Random, n: int) -> str:
    return "".join(rng.choice(BASES) for _ in range(n))


def planted_pair(rng: random.Random, m: int, n: int, K: int, edits: int):
    """A random read, and a random window with a copy of it (with `edits` random edits) planted."""
    read = rand_seq(rng, m)
    ref = list(rand_seq(rng, n))
    copy = mutate(rng, read, edits)[:n]
    pos = rng.randrange(n - len(copy) + 1)
    ref[pos:pos + len(copy)] = copy
    return read, "".join(ref), K


def random_batch(rng: random.Random, P: int, m: int, n: int, K: int, planted: float = 0.6):
    out = []
    for _ in range(P):
        if rng.random() < planted:
            read, ref, _ = planted_pair(rng, m, n, K, rng.randrange(K + 3))
        else:
            read, ref = rand_seq(rng, m), rand_seq(rng, n)
        out.append((read, ref))
    return out


def corner_set(seed: int = SEED) -> list[Job]:
    """The plan's corner list (execution plan, step 1) as batches."""
    rng = random.Random(f"{seed}-corner")
    J: list[Job] = []

    def add(m, n, K, pairs=None, P=None):
        if pairs is None:
            pairs = random_batch(rng, 5 if P is None else P, m, n, K) if bg.params_ok(m, n, K) else []
        num = len(pairs) if bg.params_ok(m, n, K) else (P or 0)
        J.append(Job(len(J) + 1, m, n, K, list(pairs), num))

    r = rand_seq(rng, 128)
    # m = 1; n = 1
    add(1, 1, 0, [("A", "A"), ("A", "C"), ("C", "C"), ("G", "T"), ("T", "T")])
    add(1, 1, 7, [("A", "A"), ("C", "G")])
    add(1, 8, 0, [("G", "ACGTACGT"), ("T", "AAAAAAAA")])
    add(1, 128, 7)
    add(4, 1, 0, [("ACGT", "A"), ("TTTT", "A")])
    add(4, 1, 7, [("ACGT", "A"), ("TTTT", "A")])
    add(128, 1, 7)
    # m = n = 128
    add(128, 128, 0, [(r, r), (r, rand_seq(rng, 128))])
    add(128, 128, 7, [(r, r), (r, mutate(rng, r, 3)[:128].ljust(128, "A")), (r, rand_seq(rng, 128))])
    add(128, 128, 3)
    # n < m
    add(100, 40, 7)
    add(128, 120, 7, [(r, r[:120]), (r, r[8:])])
    # K = 0 and K = 7
    add(64, 128, 0)
    add(64, 128, 7)
    # m <= K: the level-m rule (level m always hits)
    add(2, 4, 7, [("AC", "TTTT"), ("AC", "GACT")])
    add(3, 5, 3, [("ACG", "TTTTT"), ("ACG", "AAAAA")])
    add(7, 8, 7, [("ACGTACG", "TTTTTTTT")])
    add(6, 4, 6, [("ACGTAC", "GGGG")])
    add(2, 4, 2, [("AC", "GACT"), ("AC", "TTTT")])
    add(8, 8, 7, [("ACGTACGT", "ACGTACGT"), ("ACGTACGT", "TTTTTTTT")])
    add(3, 20, 7)
    add(7, 64, 7)
    # exact match; no match within K; several equal best starts
    add(50, 128, 0, [(r[10:60], r)])
    add(50, 128, 2, random_batch(rng, 3, 50, 128, 2, planted=0.0))
    add(4, 16, 0, [("ACGT", "ACGTTTACGTTTACGT"), ("ACGT", "TTTTTTTTTTTTTTTT")])
    add(5, 19, 1, [("ACGTA", "ACGTCCCACGTGGGACGTT")])
    add(4, 64, 0, [("AAAA", "A" * 64)])
    add(4, 64, 7, [("AAAA", "A" * 64)])
    # num_pairs = 0, 1, 3, 5, and enough to wrap four lanes
    for P in (0, 1, 3, 5, 9, 17):
        add(32, 96, 4, P=P)
    # refused: m = 0 or 129, n = 0 or 129, K = 8 (three records each, which must stay unread/unwritten)
    for (m, n, K) in ((0, 64, 3), (129, 64, 3), (64, 0, 3), (64, 129, 3), (64, 64, 8)):
        add(m, n, K, P=3)
    # 16-base word boundaries of the packing, every m and n bucket
    for m in (2, 7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127):
        for n in (1, m, 128):
            add(m, n, rng.randrange(8), P=2)
    return J


def random_set(total: int, per_job: int = 10, seed: int = SEED) -> list[Job]:
    """Random batches of per_job pairs, each batch with a random (m, n, K); 60% of pairs planted."""
    rng = random.Random(f"{seed}-rand{total}")
    J: list[Job] = []
    left = total
    while left:
        P = min(per_job, left)
        m, n, K = rng.randint(1, 128), rng.randint(1, 128), rng.randrange(8)
        J.append(Job(len(J) + 1, m, n, K, random_batch(rng, P, m, n, K), P))
        left -= P
    return J


SETS = {
    "corner": (lambda: corner_set(), True),
    "rand1k": (lambda: random_set(1000, 10), True),
    "rand10k": (lambda: random_set(10_000, 20), True),
    "rand100k": (lambda: random_set(100_000, 100), False),
}
COMMITTED = ("corner", "rand1k")


# ---------------------------------------------------------------- the image
def layout(jobs: list[Job]) -> int:
    """board/bitap_jobs.py's layout(): pairs from word 0 (a refused batch keeps num_pairs records),
    then a result block per batch (num_pairs words; one word for a refused or empty batch)."""
    addr = 0
    for j in jobs:
        j.pair_addr = addr
        addr += PAIR_WORDS * (len(j.pairs) if j.ok else j.num_pairs)
    for j in jobs:
        j.res_addr = addr
        addr += max(j.num_pairs if j.ok else 0, 1)
    return addr


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write_set(jobs: list[Job], out: Path, lane_files: bool = True) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for f in ("tokens.hex", "rdump.txt"):
        (out / f).unlink(missing_ok=True)
    mem_words = layout(jobs)
    npairs = ntok = 0
    ft = open(out / "tokens.hex", "w") if lane_files else None
    fr = open(out / "rdump.txt", "w") if lane_files else None
    if fr:
        fr.write("# rdump.txt: per pair 'pair <p> m <m> n <n> K <K> dmax <dmax>', then per base i (n-1 down\n"
                 "# to 0) '<i> <R[0]> .. <R[dmax]> <hit word>'; R as 32 hex digits, hit as 3 (model/gen_vectors.py)\n")
    with open(out / "pairs.hex", "w") as fp, open(out / "expected.hex", "w") as fe:
        for j in jobs:
            if not j.ok:
                for _ in range(j.num_pairs):
                    fp.write("00000000\n" * PAIR_WORDS)
                continue
            for (read, ref) in j.pairs:
                assert len(read) == j.m and len(ref) == j.n
                fp.writelines(f"{w:08x}\n" for w in pack_pair(read, ref))
                if lane_files:
                    gold, rows = bg.lane_vectors(read, ref, j.K)
                    assert bg.match_tracker([x[3] for x in rows], j.m, j.K) == gold
                    fr.write(f"pair {npairs} m {j.m} n {j.n} K {j.K} dmax {bg.dmax_of(j.m, j.K)}\n")
                    for (i, tok, R, hit) in rows:
                        ft.write(f"{tok:037x}\n")
                        fr.write(f"{i} " + " ".join(f"{x:032x}" for x in R) + f" {hit:03x}\n")
                    ntok += len(rows)
                else:
                    gold = bg.bitap_filter(read, ref, j.K)
                fe.write(f"{bg.result_word(*gold):08x}\n")
                npairs += 1
    if ft:
        ft.close()
        fr.close()
    files = sorted(p.name for p in out.iterdir() if p.name != "jobs.json")
    meta = {
        "generator": "model/gen_vectors.py",
        "pairs": npairs, "tokens": ntok if lane_files else None, "mem_words": mem_words,
        "layout": "pairs from word 0 (16 words each), then one result block per job; word offsets",
        "jobs": [{"job_id": j.job_id, "m": j.m, "n": j.n, "K": j.K, "num_pairs": j.num_pairs,
                  "pair_addr": j.pair_addr, "res_addr": j.res_addr, "status": j.status,
                  "cmd": cmd_words(j.job_id, j.pair_addr, j.res_addr, j.num_pairs, j.m, j.n, j.K)}
                 for j in jobs],
        "sha256": {f: _sha(out / f) for f in files},
    }
    (out / "jobs.json").write_text(json.dumps(meta, indent=1) + "\n")
    return meta


# ---------------------------------------------------------------- reading a set back
def load_set(d: Path) -> list[Job]:
    """The batches of vectors/<set>/ (pairs decoded from pairs.hex), with their addresses."""
    meta = json.loads((d / "jobs.json").read_text())
    words = [int(x, 16) for x in (d / "pairs.hex").read_text().split()]
    jobs = []
    for x in meta["jobs"]:
        j = Job(x["job_id"], x["m"], x["n"], x["K"], [], x["num_pairs"], x["pair_addr"], x["res_addr"])
        if j.ok:
            for p in range(j.num_pairs):
                w = words[j.pair_addr + PAIR_WORDS * p: j.pair_addr + PAIR_WORDS * (p + 1)]
                j.pairs.append((unpack_seq(w[:8], j.m), unpack_seq(w[8:], j.n)))
        jobs.append(j)
    return jobs


def verify_set(d: Path) -> str:
    """Every file of a set agrees with the others and with the golden model."""
    meta = json.loads((d / "jobs.json").read_text())
    for f, h in meta["sha256"].items():
        assert _sha(d / f) == h, f"{d / f}: sha256 differs from jobs.json"
    jobs = load_set(d)
    exp = [int(x, 16) for x in (d / "expected.hex").read_text().split()]
    k = 0
    for j in jobs:
        assert cmd_words(j.job_id, j.pair_addr, j.res_addr, j.num_pairs, j.m, j.n, j.K) == \
            meta["jobs"][j.job_id - 1]["cmd"]
        for (read, ref) in j.pairs:
            assert bg.result_word(*bg.bitap_filter(read, ref, j.K)) == exp[k], f"{d}: pair {k}"
            k += 1
    assert k == len(exp) == meta["pairs"]
    lane = (d / "tokens.hex").exists()
    if lane:
        toks = [int(x, 16) for x in (d / "tokens.hex").read_text().split()]
        hits, cur = [], None
        res = []
        for line in (d / "rdump.txt").read_text().splitlines():
            if not line or line.startswith("#"):
                continue
            if line.startswith("pair"):
                if cur:
                    res.append(bg.match_tracker(hits, cur[0], cur[1]))
                f = line.split()
                cur, hits = (int(f[3]), int(f[7])), []
            else:
                hits.append(int(line.split()[-1], 16))
        if cur:
            res.append(bg.match_tracker(hits, cur[0], cur[1]))
        assert len(toks) == meta["tokens"]
        assert [bg.result_word(*r) for r in res] == exp, f"{d}: rdump hits through the tracker != expected.hex"
    return f"{d}: {len(jobs)} jobs, {k} pairs" + (f", {meta['tokens']} tokens" if lane else "") + ": consistent"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", action="append", choices=list(SETS))
    ap.add_argument("--out", type=Path, default=ROOT / "vectors", help="parent directory (default vectors/)")
    ap.add_argument("--no-lane-files", action="store_true", help="skip tokens.hex and rdump.txt")
    ap.add_argument("--verify", type=Path, action="append", help="check an existing set and exit")
    a = ap.parse_args()
    if a.verify:
        for d in a.verify:
            print(verify_set(d))
        return
    for s in a.set or list(SETS):
        make, lane_default = SETS[s]
        meta = write_set(make(), a.out / s, lane_files=lane_default and not a.no_lane_files)
        print(f"{s}: {len(meta['jobs'])} jobs, {meta['pairs']} pairs, {meta['tokens'] or 0} tokens, "
              f"{meta['mem_words']} words -> {a.out / s}")


if __name__ == "__main__":
    main()
