"""The golden model of the Bitap edit-distance filter (plans/initial_plan.md, "Mathematical operations").

    bitap_filter(read, ref, K) -> (dist, pass, start)

For a read of m bases and a reference window of n bases (1 <= m, n <= 128) and 0 <= K <= 7:
  - dist:  the fewest substitutions, insertions and deletions that match the whole read against
           some substring of the window, or K+1 if no match has K edits or fewer;
  - pass:  dist <= K;
  - start: the leftmost window index where a best match starts (-1 when not pass).

This is edlib's infix ("HW") edit distance, capped at K, with the leftmost start; test_bitap.py
checks it against edlib. Every other model in the repository is checked against this one:
  - the lane-level trace (bitap_trace) that gen_vectors.py dumps for the RTL testbenches;
  - the NumPy batch golden in board/bitap_jobs.py (`python board/bitap_jobs.py --selftest`);
  - the HLS kernel, through the vectors.

The lane-level pieces (the masks, the per-base R[d], the hit word, the Match Tracker's level-m rule)
are here too, so the step token and hit word that both lanes use are defined in one place.
"""
from __future__ import annotations

BASES = "ACGT"                                  # 2-bit codes 0..3: A=00 C=01 G=10 T=11
M_MAX, N_MAX, K_MAX = 128, 128, 7


def params_ok(m: int, n: int, K: int) -> bool:
    """A batch is refused (BAD_PARAMS) unless 1 <= m, n <= 128 and 0 <= K <= 7."""
    return 1 <= m <= M_MAX and 1 <= n <= N_MAX and 0 <= K <= K_MAX


def pattern_masks(read: str) -> dict[str, int]:
    """PM[c]: bit m-1-j is 0 where read[j] == c; bits >= m are 0 (masked to m bits)."""
    m = len(read)
    ones = (1 << m) - 1
    PM = {c: ones for c in BASES}
    for j, c in enumerate(read):
        PM[c] &= ~(1 << (m - 1 - j)) & ones
    return PM


def bitap_filter(read: str, ref: str, K: int):
    """Min edits to match all of `read` against any substring of `ref` (capped at K+1).

    The initial plan's model, unchanged: R[d] bit b == 0 <=> the last b+1 read bases match
    starting at ref[i] with <= d edits. The reference is scanned right to left, so the last
    update with the smallest d is the leftmost start."""
    m, n = len(read), len(ref)                  # 1 <= m, n <= 128, 0 <= K <= 7
    ONES = (1 << m) - 1
    PM = pattern_masks(read)
    R = [(ONES << d) & ONES for d in range(K + 1)]   # last d read bases may be inserted
    dist, start = K + 1, -1
    for i in range(n - 1, -1, -1):
        old, pm = R[:], PM[ref[i]]
        R[0] = ((old[0] << 1) | pm) & ONES                       # exact match
        for d in range(1, K + 1):
            R[d] = (old[d - 1]                                   # deletion: ref base unmatched
                    & (old[d - 1] << 1)                          # substitution
                    & (R[d - 1] << 1)                            # insertion: read base unmatched
                    & ((old[d] << 1) | pm)                       # match, no new edit
                    ) & ONES
        d_i = next((d for d in range(K + 1) if not (R[d] >> (m - 1)) & 1), K + 1)
        if d_i <= K and d_i <= dist:                             # ties go to smaller i
            dist, start = d_i, i
    return dist, dist <= K, start


def bitap_trace(read: str, ref: str, K: int):
    """bitap_filter, also returning per base (i, PM[ref[i]], [R[0], .., R[K]]), i = n-1 .. 0."""
    m, n = len(read), len(ref)
    ONES = (1 << m) - 1
    PM = pattern_masks(read)
    R = [(ONES << d) & ONES for d in range(K + 1)]
    dist, start = K + 1, -1
    trace = []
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


# ---------------------------------------------------------------- the lane's two messages
# docs/interfaces.md and rtl/bitap_pkg.sv. Fields LSB-first in this order; the same layout Waveflow's
# pack_to_uint() gives schema/bitap_schema.py's StepToken and HitWord.
TOK_PM_LSB, TOK_I_LSB, TOK_FIRST_BIT, TOK_LAST_BIT, TOK_MSB_LSB, TOK_DMAX_LSB, TOK_W = 0, 128, 135, 136, 137, 144, 147
HIT_I_LSB, HIT_FOUND_BIT, HIT_D_LSB, HIT_LAST_BIT, HIT_W = 0, 7, 8, 11, 12


def dmax_of(m: int, K: int) -> int:
    """The highest level a lane computes: level m always hits, so levels above m-1 are never needed."""
    return min(K, m - 1)


def pack_token(pm: int, i: int, first: bool, last: bool, msb: int, dmax: int) -> int:
    return (pm | (i << TOK_I_LSB) | (int(first) << TOK_FIRST_BIT) | (int(last) << TOK_LAST_BIT)
            | (msb << TOK_MSB_LSB) | (dmax << TOK_DMAX_LSB))


def pack_hit(i: int, found: bool, d: int, last: bool) -> int:
    """d is 0 when found is 0."""
    return (i << HIT_I_LSB) | (int(found) << HIT_FOUND_BIT) | ((d if found else 0) << HIT_D_LSB) \
        | (int(last) << HIT_LAST_BIT)


def unpack_hit(h: int):
    return (h >> HIT_I_LSB) & 0x7F, bool((h >> HIT_FOUND_BIT) & 1), (h >> HIT_D_LSB) & 7, bool((h >> HIT_LAST_BIT) & 1)


def lane_vectors(read: str, ref: str, K: int):
    """One pair as the lane sees it: its step tokens, the R[0..dmax] after each base and each base's
    hit word, i = n-1 .. 0. Returns (golden result, [(i, token, [R..], hit), ...])."""
    m, n = len(read), len(ref)
    gold, trace = bitap_trace(read, ref, K)
    dmax = dmax_of(m, K)
    rows = []
    for (i, pm, R) in trace:
        fd = next((d for d in range(dmax + 1) if not (R[d] >> (m - 1)) & 1), None)
        tok = pack_token(pm, i, i == n - 1, i == 0, m - 1, dmax)
        hit = pack_hit(i, fd is not None, fd or 0, i == 0)
        rows.append((i, tok, R[:dmax + 1], hit))
    return gold, rows


def match_tracker(hits, m: int, K: int):
    """The Match Tracker on one pair's hit words: d_i = found ? d : (K >= m ? m : K+1) -- level m
    always hits -- then the smallest d, ties to the smaller i (i arrives in decreasing order)."""
    dist, start = K + 1, -1
    for h in hits:
        i, found, d, _last = unpack_hit(h)
        d_i = d if found else (m if K >= m else K + 1)
        if d_i <= K and d_i <= dist:
            dist, start = d_i, i
    return dist, dist <= K, start


# ---------------------------------------------------------------- the result word (DDR)
def result_word(dist: int, ok: bool, start: int) -> int:
    """dist [3:0], pass [4], start [14:8] (0 unless pass)."""
    return (dist & 0xF) | (int(ok) << 4) | (((start if ok else 0) & 0x7F) << 8)


def unpack_result(w: int):
    ok = bool((w >> 4) & 1)
    return w & 0xF, ok, ((w >> 8) & 0x7F) if ok else -1
