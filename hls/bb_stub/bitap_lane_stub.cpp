// hls/bb_stub/bitap_lane_stub.cpp -- C model of bitap_lane_stub.v, for C simulation only:
// synthesis replaces it by the RTL (bitap_lane_stub.json). One token in, one hit word out.
#include "bb_types.h"

void bitap_lane_stub(hls::stream<tok_t>& tok, hls::stream<hit_t>& hit) {
    tok_t t = tok.read();
    hit_t h = 0;
    h.range(6, 0)  = t.range(134, 128);   // i
    h[7]           = t[135];              // found = first
    h.range(10, 8) = t.range(146, 144);   // d = dmax
    h[11]          = t[136];              // last
    hit.write(h);
}
