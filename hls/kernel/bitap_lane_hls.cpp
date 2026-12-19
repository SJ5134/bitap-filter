// hls/kernel/bitap_lane_hls.cpp -- the HLS lane: option (a) of the initial plan, "all K+1 distances
// in one cycle per base". The comparison point for the RTL systolic lane (step 5).
//
// Same ports and same output as rtl/bitap_lane.sv (docs/interfaces.md, section 4): one hit word per
// step token, in order. It is an hls::task body (bitap_kernel.cpp), so the RTL blackbox can take its
// place under LANE_RTL. One firing handles one pair: it reads tokens up to and including the one with
// last = 1. The state vectors are local, so lanes share nothing.
//
// Per token, all eight levels of the recurrence in the same cycle (R[d] waits on R[d-1]: about eight
// LUT levels on the loop-carried path), and the hit test on each, as in bitap_pe.sv: 128-bit words,
// nothing masked above bit m-1 (every term shifts left, so bits >= m never reach bit m-1). Levels
// above dmax are computed but never tested.
#include "bitap_types.h"

void bitap_lane_hls(hls::stream<tok_t>& tok, hls::stream<hit_t>& hit) {
    vec_t R[NLEV];
#pragma HLS ARRAY_PARTITION variable=R complete
    bool last = false;
TOKENS:
    do {
#pragma HLS PIPELINE II=1
#pragma HLS LOOP_TRIPCOUNT min=1 max=128
        const tok_t t = tok.read();
        const vec_t pm = t.range(127, 0);
        const bool first = t[TOK_FIRST];
        last = t[TOK_LAST];
        const ap_uint<7> msb = t.range(TOK_MSB + 6, TOK_MSB);
        const ap_uint<3> dmax = t.range(TOK_DMAX + 2, TOK_DMAX);

        vec_t old[NLEV], nr[NLEV];
#pragma HLS ARRAY_PARTITION variable=old complete
#pragma HLS ARRAY_PARTITION variable=nr complete
        for (int d = 0; d < NLEV; d++) {
#pragma HLS UNROLL
            old[d] = first ? (vec_t)(~vec_t(0) << d) : R[d];
        }
        nr[0] = (old[0] << 1) | pm;
        for (int d = 1; d < NLEV; d++) {
#pragma HLS UNROLL
            nr[d] = old[d - 1] & (old[d - 1] << 1) & (nr[d - 1] << 1) & ((old[d] << 1) | pm);
        }
        bool found = false;
        ap_uint<3> fd = 0;
        for (int d = NLEV - 1; d >= 0; d--) {       // the lowest level with a hit wins
#pragma HLS UNROLL
            if (d <= dmax && !nr[d][msb]) {
                found = true;
                fd = d;
            }
        }
        for (int d = 0; d < NLEV; d++) {
#pragma HLS UNROLL
            R[d] = nr[d];
        }
        hit_t h = 0;
        h.range(6, 0) = t.range(TOK_I + 6, TOK_I);
        h[HIT_FOUND] = found;
        h.range(HIT_D + 2, HIT_D) = found ? fd : (ap_uint<3>)0;
        h[HIT_LAST] = last;
        hit.write(h);
    } while (!last);
}
