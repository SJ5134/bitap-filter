"""pytest model/ -- the golden model against edlib, and the lane-level pieces against the golden.

  test_edlib_random     30,000 random pairs (planted matches and pure noise; every m, n, K bucket):
                        dist, pass and the leftmost start equal edlib's infix (HW) distance, capped
  test_edlib_corner     the vector generator's corner pairs, same check
  test_lane_tracker     every corner and 1k pair: the hit words through the Match Tracker's level-m
                        rule give the golden result
  test_packing          token and hit layouts against rtl/bitap_pkg.sv's constants
  test_vectors_consistent  pairs.hex / tokens.hex / expected.hex of a generated set agree with each other
"""
from __future__ import annotations

import random
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import bitap_golden as bg  # noqa: E402
import gen_vectors as gv  # noqa: E402

edlib = pytest.importorskip("edlib")


def edlib_ref(read: str, ref: str, K: int):
    """edlib infix distance capped at K, and the leftmost start of a best match.

    edlib's HW mode returns every end location of a best alignment, but only one start per end. The
    golden's start is the leftmost start over all best alignments, so for each best end we search
    the starts: a start s is valid when the global distance of read vs ref[s:e+1] equals dist."""
    r = edlib.align(read, ref, mode="HW", task="locations", k=K)
    if r["editDistance"] < 0:
        return K + 1, False, -1
    dist = r["editDistance"]
    best = None
    for (_s, e) in r["locations"]:
        for s in range(max(0, e + 1 - len(read) - dist), e + 2):
            if s > e + 1:
                break
            seg = ref[s:e + 1]
            if edlib.align(read, seg, mode="NW", task="distance")["editDistance"] == dist:
                best = s if best is None else min(best, s)
                break
    return dist, True, best


def check_pair(read, ref, K):
    got = bg.bitap_filter(read, ref, K)
    want = edlib_ref(read, ref, K)
    assert got[0] == want[0] and got[1] == want[1], f"{read} / {ref} K={K}: golden {got}, edlib {want}"
    if got[1]:
        assert got[2] == want[2], f"{read} / {ref} K={K}: start golden {got[2]}, edlib {want[2]}"


def test_edlib_random():
    rng = random.Random(20261217)
    n_pass = 0
    for _ in range(30_000):
        m, n, K = rng.randint(1, 128), rng.randint(1, 128), rng.randrange(8)
        if rng.random() < 0.6:
            read, ref, _ = gv.planted_pair(rng, m, n, K, rng.randrange(K + 3))
        else:
            read, ref = gv.rand_seq(rng, m), gv.rand_seq(rng, n)
        check_pair(read, ref, K)
        n_pass += bg.bitap_filter(read, ref, K)[1]
    assert n_pass > 5000                         # the planted pairs give plenty of passes


def test_edlib_corner():
    for job in gv.corner_set():
        if bg.params_ok(job.m, job.n, job.K):
            for (read, ref) in job.pairs:
                check_pair(read, ref, job.K)


def test_lane_tracker():
    for jobs in (gv.corner_set(), gv.random_set(1000)):
        for job in jobs:
            if not bg.params_ok(job.m, job.n, job.K):
                continue
            for (read, ref) in job.pairs:
                gold, rows = bg.lane_vectors(read, ref, job.K)
                assert bg.match_tracker([r[3] for r in rows], job.m, job.K) == gold


def test_packing():
    pkg = (ROOT / "rtl" / "bitap_pkg.sv").read_text()
    want = {k: int(v) for k, v in re.findall(r"localparam int (TOK_\w+|HIT_\w+)\s*=\s*(\d+);", pkg)}
    for name in ("TOK_PM_LSB", "TOK_I_LSB", "TOK_FIRST_BIT", "TOK_LAST_BIT", "TOK_MSB_LSB", "TOK_DMAX_LSB",
                 "TOK_W", "HIT_I_LSB", "HIT_FOUND_BIT", "HIT_D_LSB", "HIT_LAST_BIT", "HIT_W"):
        assert getattr(bg, name) == want[name], f"{name}: model {getattr(bg, name)}, rtl/bitap_pkg.sv {want[name]}"
    t = bg.pack_token((1 << 128) - 1, 127, True, True, 127, 7)
    assert t == (1 << 147) - 1
    assert bg.pack_hit(5, False, 3, False) == 5          # d = 0 when not found


def test_schema_matches_model():
    """schema/bitap_schema.py's StepToken / HitWord / result word pack like the model (needs Waveflow)."""
    pytest.importorskip("waveflow")
    sys.path.insert(0, str(ROOT / "schema"))
    import bitap_schema as bs
    rng = random.Random(1)
    for _ in range(200):
        pm, i, f, l, msb, dmax = rng.getrandbits(128), rng.randrange(128), rng.randrange(2), rng.randrange(2), \
            rng.randrange(128), rng.randrange(8)
        assert bs.pack_step_token(pm, i, f, l, msb, dmax) == bg.pack_token(pm, i, f, l, msb, dmax)
        i, found, d, last = rng.randrange(128), rng.randrange(2), rng.randrange(8), rng.randrange(2)
        assert bs.pack_hit_word(i, found, d if found else 0, last) == bg.pack_hit(i, found, d, last)
    for c in (dict(job_id=7, pair_addr=0x1234, res_addr=0xBEEF, num_pairs=3, m=100, n=128, K=5),):
        words = [int(w) for w in bs.BitapCmd(**c).serialize(word_bw=32)]
        assert words == gv.cmd_words(**c)


def test_board_packing_agrees():
    """board/bitap_jobs.py (the board host's packing) packs every pair and command as gen_vectors does."""
    np = pytest.importorskip("numpy")
    sys.path.insert(0, str(ROOT / "board"))
    import bitap_jobs as bj
    for jobs in (gv.corner_set(), gv.random_set(1000)):
        gv.layout(jobs)
        for j in jobs:
            assert bj.cmd_words(j.job_id, j.pair_addr, j.res_addr, j.num_pairs, j.m, j.n, j.K) == \
                gv.cmd_words(j.job_id, j.pair_addr, j.res_addr, j.num_pairs, j.m, j.n, j.K)
            if j.ok and j.pairs:
                reads = np.array([[gv.BASES.index(c) for c in r] for r, _ in j.pairs], np.uint8)
                refs = np.array([[gv.BASES.index(c) for c in f] for _, f in j.pairs], np.uint8)
                assert bj.pack_pairs(reads, refs).tolist() == [gv.pack_pair(r, f) for r, f in j.pairs]


def test_vectors_consistent(tmp_path):
    out = tmp_path / "corner"
    gv.write_set(gv.corner_set(), out, lane_files=True)
    gv.verify_set(out)
