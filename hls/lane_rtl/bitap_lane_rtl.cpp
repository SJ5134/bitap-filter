// hls/lane_rtl/bitap_lane_rtl.cpp -- C model of rtl/bitap_lane.sv, for C simulation only.
//
// Synthesis replaces this function by the RTL lane (bitap_lane_rtl.json, an RTL blackbox); C
// simulation runs this body. It computes what the lane computes: for every step token, the
// lowest level d <= dmax whose R[d] has a 0 at bit msb = m-1, as a hit word (rtl/bitap_pkg.sv).
//
// One call handles one pair: it reads tokens up to and including the one with last = 1. The state
// vectors are local, so several lanes (several instances of this function in one design) do not
// share them in C simulation, and an hls::task re-fires the body for the next pair.
//
// Arithmetic as in the RTL (bitap_pe.sv): 128-bit words, nothing masked above bit m-1.
//
// BITAP_LANE_RTL_FN names the function (default bitap_lane_rtl). The kernel has one blackbox per
// lane, bitap_lane_rtl0..3, and hls/bitap_build.py writes each lane's C file as a #define of this
// name followed by an #include of this file (README.md here, rule 6).
#include <ap_int.h>
#include <hls_stream.h>

#ifndef BITAP_LANE_RTL_FN
#define BITAP_LANE_RTL_FN bitap_lane_rtl
#endif

typedef ap_uint<147> lane_tok_t;
typedef ap_uint<12>  lane_hit_t;

void BITAP_LANE_RTL_FN(hls::stream<lane_tok_t>& tok, hls::stream<lane_hit_t>& hit) {
    const int NLEV = 8;
    ap_uint<128> R[NLEV];
    bool last = false;
    while (!last) {
        lane_tok_t t = tok.read();
        ap_uint<128> pm = t.range(127, 0);
        ap_uint<7> i = t.range(134, 128);
        bool first = t[135];
        last = t[136];
        int msb = (int)t.range(143, 137);
        int dmax = (int)t.range(146, 144);

        ap_uint<128> old[NLEV];
        for (int d = 0; d < NLEV; d++) {
            ap_uint<128> ones = ~ap_uint<128>(0);
            old[d] = first ? ap_uint<128>(ones << d) : R[d];
        }
        bool found = false;
        int fd = 0;
        for (int d = 0; d <= dmax; d++) {
            ap_uint<128> m = (old[d] << 1) | pm;
            if (d == 0) R[0] = m;
            else        R[d] = old[d - 1] & (old[d - 1] << 1) & (R[d - 1] << 1) & m;
            if (!found && !R[d][msb]) { found = true; fd = d; }
        }
        lane_hit_t h = 0;
        h.range(6, 0)  = i;
        h[7]           = found;
        h.range(10, 8) = found ? fd : 0;
        h[11]          = last;
        hit.write(h);
    }
}
