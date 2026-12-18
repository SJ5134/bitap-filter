#!/usr/bin/env python3
"""Interim lane vectors for the RTL testbenches: tokens.hex and rdump.txt.

Step 1 owns the project's vectors (model/gen_vectors.py writes vectors/<set>/). Until they land,
this script writes the two files the array and lane testbenches read, in the format of
plans/execution_plan.md ("Vector files"), so step 2 can test without waiting:

    tokens.hex   one step token per line, 37 hex digits (147 bits, rtl/bitap_pkg.sv layout),
                 every pair's tokens back to back, i = n-1 down to 0
    rdump.txt    per pair a header line, then one line per base i (n-1 down to 0):
                     pair <p> m <m> n <n> K <K> dmax <dmax>
                     <i> <R[0]> <R[1]> ... <R[dmax]> <hit>
                 i in decimal, each R[d] as 32 hex digits (bits >= m are 0), and the base's
                 expected hit word as 3 hex digits (rtl/bitap_pkg.sv layout)
    expected.hex one 32-bit result word per pair (initial plan's result layout), as a cross-check
                 that the hit words and the level-m rule reproduce the golden result

The golden model is model/bitap_golden.py if it exists (step 1), else the copy of the initial
plan's model below; when both exist they are compared on every pair.

    python3 verif/rtl/gen_lane_vectors.py --set corner  --out build/vectors/corner
    python3 verif/rtl/gen_lane_vectors.py --set rand1k  --out build/vectors/rand1k
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

BASES = "ACGT"
ROOT = Path(__file__).resolve().parents[2]

# ---------------------------------------------------------------- the lane's message layouts
TOK_I_LSB, TOK_FIRST_BIT, TOK_LAST_BIT, TOK_MSB_LSB, TOK_DMAX_LSB, TOK_W = 128, 135, 136, 137, 144, 147
HIT_I_LSB, HIT_FOUND_BIT, HIT_D_LSB, HIT_LAST_BIT, HIT_W = 0, 7, 8, 11, 12


def pack_token(pm: int, i: int, first: bool, last: bool, msb: int, dmax: int) -> int:
    return (pm | (i << TOK_I_LSB) | (int(first) << TOK_FIRST_BIT) | (int(last) << TOK_LAST_BIT)
            | (msb << TOK_MSB_LSB) | (dmax << TOK_DMAX_LSB))


def pack_hit(i: int, found: bool, d: int, last: bool) -> int:
    return (i << HIT_I_LSB) | (int(found) << HIT_FOUND_BIT) | (d << HIT_D_LSB) | (int(last) << HIT_LAST_BIT)


# ---------------------------------------------------------------- golden model (initial plan)
def bitap_trace(read: str, ref: str, K: int):
    """The initial plan's bitap_filter, also returning R[0..K] after every base and PM."""
    m, n = len(read), len(ref)
    ONES = (1 << m) - 1
    PM = {c: ONES for c in BASES}
    for j, c in enumerate(read):
        PM[c] &= ~(1 << (m - 1 - j)) & ONES
    R = [(ONES << d) & ONES for d in range(K + 1)]
    dist, start = K + 1, -1
    trace = []                                  # (i, pm, [R[d] ...]) for i = n-1 .. 0
    for i in range(n - 1, -1, -1):
        old, pm = R[:], PM[ref[i]]
        R[0] = ((old[0] << 1) | pm) & ONES
        for d in range(1, K + 1):
            R[d] = (old[d - 1] & (old[d - 1] << 1) & (R[d - 1] << 1) & ((old[d] << 1) | pm)) & ONES
        d_i = next((d for d in range(K + 1) if not (R[d] >> (m - 1)) & 1), K + 1)
        if d_i <= K and d_i <= dist:
            dist, start = d_i, i
        trace.append((i, pm, R[:]))
    return (dist, dist <= K, start), trace


def step1_golden():
    """Step 1's bitap_filter, if model/bitap_golden.py exists."""
    p = ROOT / "model" / "bitap_golden.py"
    if not p.exists():
        return None
    sys.path.insert(0, str(p.parent))
    try:
        import bitap_golden  # type: ignore
        return getattr(bitap_golden, "bitap_filter", None)
    except Exception as exc:                    # a broken step-1 file must not hide our vectors
        print(f"warning: model/bitap_golden.py did not import ({exc}); using the embedded model")
        return None


def tracker(hits, m: int, K: int):
    """The Match Tracker on one pair's hit words (execution plan, "Interfaces")."""
    dist, start = K + 1, -1
    for (i, found, d, _last) in hits:
        d_i = d if found else (m if K >= m else K + 1)
        if d_i <= K and d_i <= dist:
            dist, start = d_i, i
    return dist, dist <= K, start


def result_word(dist: int, ok: bool, start: int) -> int:
    return (dist & 0xF) | (int(ok) << 4) | (((start if ok else 0) & 0x7F) << 8)


# ---------------------------------------------------------------- pairs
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
    read = rand_seq(rng, m)
    ref = list(rand_seq(rng, n))
    copy = mutate(rng, read, edits)[:n]
    pos = rng.randrange(n - len(copy) + 1)
    ref[pos:pos + len(copy)] = copy
    return read, "".join(ref), K


def corner_pairs(rng: random.Random):
    P = []
    # m = 1 and n = 1
    P += [("A", "A", 0), ("A", "C", 0), ("A", "C", 1), ("G", "ACGTACGT", 0), ("T", "ACGAC", 3)]
    P += [("ACGT", "A", 0), ("ACGT", "A", 7), ("C", "C", 7)]
    # m = n = 128
    r = rand_seq(rng, 128)
    P += [(r, r, 0), (r, r, 7), (r, mutate(rng, r, 3)[:128].ljust(128, "A"), 7), (r, rand_seq(rng, 128), 7)]
    # n < m
    P += [(rand_seq(rng, 100), rand_seq(rng, 40), 7), (r, r[:120], 7), (r, r[5:], 7)]
    # K = 0 and K = 7
    P += [planted_pair(rng, 64, 128, 0, 0), planted_pair(rng, 64, 128, 0, 1),
          planted_pair(rng, 64, 128, 7, 7), planted_pair(rng, 64, 128, 7, 9)]
    # m <= K: the level-m rule (level m always hits)
    P += [("AC", "TTTT", 7), ("ACG", "TTTTT", 3), ("ACGTACG", "TTTTTTTT", 7), ("ACGTAC", "GGGG", 6),
          ("AC", "GACT", 2), ("ACGTACGT", "ACGTACGT", 7), ("ACG", "AAAAAAAA", 2)]
    # exact match; no match within K; several equal best starts
    P += [(r[10:60], r, 0), (rand_seq(rng, 50), rand_seq(rng, 128), 2),
          ("ACGT", "ACGTTTACGTTTACGT", 0), ("ACGTA", "ACGTCCCACGTGGGACGTT", 1),
          ("AAAA", "A" * 64, 0), ("AAAA", "A" * 64, 7)]
    # mixed random, every m and n bucket
    for m in (1, 2, 7, 8, 9, 31, 32, 33, 63, 64, 65, 127, 128):
        for n in (1, m, 128):
            P.append(planted_pair(rng, m, n, rng.randrange(8), rng.randrange(10)))
    return P


def random_pairs(rng: random.Random, count: int):
    P = []
    for _ in range(count):
        m, n, K = rng.randint(1, 128), rng.randint(1, 128), rng.randrange(8)
        if rng.random() < 0.6:
            P.append(planted_pair(rng, m, n, K, rng.randrange(K + 3)))
        else:
            P.append((rand_seq(rng, m), rand_seq(rng, n), K))
    return P


SETS = {"corner": lambda rng: corner_pairs(rng),
        "rand1k": lambda rng: random_pairs(rng, 1000),
        "rand10k": lambda rng: random_pairs(rng, 10000)}


# ---------------------------------------------------------------- writer
def write_set(pairs, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    other = step1_golden()
    ntok = 0
    with open(out / "tokens.hex", "w") as ft, open(out / "rdump.txt", "w") as fr, \
         open(out / "expected.hex", "w") as fe:
        fr.write("# rdump.txt: per pair 'pair <p> m <m> n <n> K <K> dmax <dmax>', then per base i\n"
                 "# (n-1 down to 0) '<i> <R[0]> .. <R[dmax]> <hit word>'; R as 32 hex digits\n")
        for p, (read, ref, K) in enumerate(pairs):
            m, n = len(read), len(ref)
            assert 1 <= m <= 128 and 1 <= n <= 128 and 0 <= K <= 7
            gold, trace = bitap_trace(read, ref, K)
            if other is not None:
                assert tuple(other(read, ref, K)) == gold, f"pair {p}: model/bitap_golden.py disagrees"
            dmax = min(K, m - 1)
            fr.write(f"pair {p} m {m} n {n} K {K} dmax {dmax}\n")
            hits = []
            for (i, pm, R) in trace:
                found_d = next((d for d in range(dmax + 1) if not (R[d] >> (m - 1)) & 1), None)
                found = found_d is not None
                d = found_d if found else 0
                hit = pack_hit(i, found, d, i == 0)
                hits.append((i, found, d, i == 0))
                ft.write(f"{pack_token(pm, i, i == n - 1, i == 0, m - 1, dmax):037x}\n")
                fr.write(f"{i} " + " ".join(f"{R[x]:032x}" for x in range(dmax + 1)) + f" {hit:03x}\n")
                ntok += 1
            # the hit words, through the tracker, must give the golden result (level-m rule)
            assert tracker(hits, m, K) == gold, f"pair {p}: tracker {tracker(hits, m, K)} != golden {gold}"
            fe.write(f"{result_word(*gold):08x}\n")
    return {"pairs": len(pairs), "tokens": ntok, "model": "model/bitap_golden.py + embedded"
            if other else "embedded (initial plan)"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", choices=list(SETS), default="corner")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seed", type=int, default=6463)
    a = ap.parse_args()
    info = write_set(SETS[a.set](random.Random(f"{a.seed}-{a.set}")), a.out)
    print(f"{a.set}: {info['pairs']} pairs, {info['tokens']} tokens -> {a.out} (golden: {info['model']})")


if __name__ == "__main__":
    main()
