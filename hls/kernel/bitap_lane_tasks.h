// hls/kernel/bitap_lane_tasks.h -- the per-lane tasks around the lane: Mask Generator, Step
// Sequencer, Match Tracker. Each lane runs its own copy of each, with its own FIFOs:
//
//   LaneHdr -> Mask Generator -LaneHdr, masks-> Step Sequencer -tokens-> lane -hits-> Match Tracker
//   read ------^                  ref ---------^              LaneHdr -------------------^
//
// Each task fires once per batch (one LaneHdr) and handles the lane's lane_pairs pairs in one loop,
// so the Step Sequencer and the Tracker run at one base per cycle across pair boundaries. Each one
// is one piece of the golden model (model/bitap_golden.py): pattern_masks, the scan order and pm
// selection, and match_tracker with the level-m rule.
#ifndef BITAP_LANE_TASKS_H
#define BITAP_LANE_TASKS_H
#include "bitap_types.h"

// The four pattern masks of one read: PM[c] bit m-1-j is 0 where read[j] == c, bits >= m are 0.
// Reversing the read base by base (wiring) and shifting it down by 128-m bases puts read[m-1-b] at
// base position b, so one 256-bit shifter serves all four masks, and the compare per bit position
// is fixed.
static masks_t bitap_masks(const seq_t& rd, int m) {
#pragma HLS INLINE
    seq_t rv = 0;
REV:
    for (int j = 0; j < 128; j++) {
#pragma HLS UNROLL
        rv.range(2 * (127 - j) + 1, 2 * (127 - j)) = rd.range(2 * j + 1, 2 * j);
    }
    const seq_t y = rv >> (2 * (128 - m));     // base b of y is read[m-1-b]
    masks_t pm = 0;
BITS:
    for (int b = 0; b < 128; b++) {
#pragma HLS UNROLL
        const ap_uint<2> base = y.range(2 * b + 1, 2 * b);
        const bool in = b < m;
        for (int c = 0; c < 4; c++) {
#pragma HLS UNROLL
            pm[128 * c + b] = in && (base != c);
        }
    }
    return pm;
}

// Mask Generator: LaneHdr, then one read per pair -> LaneHdr, then one mask table per pair.
static void bitap_maskgen(hdr_fifo_t& hdr_in, rd_fifo_t& rd_in, hdr_fifo_t& hdr_out, masks_fifo_t& masks_out) {
    const hdr_t hw = hdr_in.read();
    hdr_out.write(hw);
    const LaneHdr h = LaneHdr::unpack_from_uint(hw);
    const int m = (int)h.m;
PAIRS:
    for (ap_uint<32> p = 0; p < h.lane_pairs; p++) {
#pragma HLS PIPELINE II=1
#pragma HLS LOOP_TRIPCOUNT min=1 max=250
        masks_out.write(bitap_masks(rd_in.read(), m));
    }
}

// Step Sequencer: per pair, one step token per reference base, i = n-1 down to 0, one per cycle:
// PM[ref[i]], i, first (i = n-1), last (i = 0), msb = m-1, dmax = min(K, m-1). It forwards the
// LaneHdr to the Tracker first.
static void bitap_stepseq(hdr_fifo_t& hdr_in, masks_fifo_t& masks_in, rf_fifo_t& rf_in,
                          hdr_fifo_t& hdr_out, hls::stream<tok_t>& tok) {
    const hdr_t hw = hdr_in.read();
    hdr_out.write(hw);
    const LaneHdr h = LaneHdr::unpack_from_uint(hw);
    const ap_uint<7> nm1 = (ap_uint<7>)(h.n - 1);
    const ap_uint<7> msb = (ap_uint<7>)(h.m - 1);
    const ap_uint<3> dmax = (h.K < h.m - 1) ? (ap_uint<3>)h.K : (ap_uint<3>)(h.m - 1);
    const ap_uint<40> total = (ap_uint<40>)h.lane_pairs * h.n;

    masks_t pm = 0;
    ap_uint<2> base[128];
#pragma HLS ARRAY_PARTITION variable=base complete
    ap_uint<7> i = nm1;
STEPS:
    for (ap_uint<40> t = 0; t < total; t++) {
#pragma HLS PIPELINE II=1
#pragma HLS LOOP_TRIPCOUNT min=64 max=16000
        if (i == nm1) {                 // a new pair: its masks and its reference
            pm = masks_in.read();
            const seq_t rf = rf_in.read();
            for (int j = 0; j < 128; j++) {
#pragma HLS UNROLL
                base[j] = rf.range(2 * j + 1, 2 * j);
            }
        }
        const ap_uint<2> c = base[i];
        tok_t k = 0;
        k.range(127, 0) = (c == 0) ? pm.range(127, 0) : (c == 1) ? pm.range(255, 128)
                        : (c == 2) ? pm.range(383, 256) : pm.range(511, 384);
        k.range(TOK_I + 6, TOK_I) = i;
        k[TOK_FIRST] = (i == nm1);
        k[TOK_LAST] = (i == 0);
        k.range(TOK_MSB + 6, TOK_MSB) = msb;
        k.range(TOK_DMAX + 2, TOK_DMAX) = dmax;
        tok.write(k);
        i = (i == 0) ? nm1 : (ap_uint<7>)(i - 1);
    }
}

// Match Tracker: one hit word per base. d_i = found ? d : (K >= m ? m : K+1) -- level m always hits,
// so the lane computes only levels 0..min(K, m-1) -- then the smallest d, ties to the smaller i (i
// arrives in decreasing order, so a later equal d replaces). At each pair's last base it emits the
// result word: dist [3:0], pass [4], start [14:8] (0 unless pass).
static void bitap_tracker(hdr_fifo_t& hdr_in, hls::stream<hit_t>& hit, res_fifo_t& res) {
    const LaneHdr h = LaneHdr::unpack_from_uint(hdr_in.read());
    const ap_uint<4> K = h.K;
    const ap_uint<4> miss = (h.K >= h.m) ? (ap_uint<4>)h.m : (ap_uint<4>)(h.K + 1);
    const ap_uint<40> total = (ap_uint<40>)h.lane_pairs * h.n;
    ap_uint<4> dist = K + 1;
    ap_uint<7> start = 0;
HITS:
    for (ap_uint<40> t = 0; t < total; t++) {
#pragma HLS PIPELINE II=1
#pragma HLS LOOP_TRIPCOUNT min=64 max=16000
        const hit_t x = hit.read();
        const ap_uint<4> d_i = x[HIT_FOUND] ? (ap_uint<4>)x.range(HIT_D + 2, HIT_D) : miss;
        const bool better = (d_i <= K) && (d_i <= dist);
        const ap_uint<4> nd = better ? d_i : dist;
        const ap_uint<7> ns = better ? (ap_uint<7>)x.range(6, 0) : start;
        if (x[HIT_LAST]) {
            const bool pass = nd <= K;
            word_t w = 0;
            w.range(3, 0) = nd;
            w[4] = pass;
            w.range(14, 8) = pass ? ns : (ap_uint<7>)0;
            res.write(w);
            dist = K + 1;
            start = 0;
        } else {
            dist = nd;
            start = ns;
        }
    }
}

#endif  // BITAP_LANE_TASKS_H
