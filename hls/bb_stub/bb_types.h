// hls/bb_stub/bb_types.h -- the lane's two messages as flat words (rtl/bitap_pkg.sv layout).
#pragma once
#include <ap_int.h>
#include <hls_stream.h>

typedef ap_uint<32>  word_t;        // the AXI4-Stream word of the stub top
typedef ap_uint<147> tok_t;         // step token: pm[127:0] i[134:128] first[135] last[136] msb[143:137] dmax[146:144]
typedef ap_uint<12>  hit_t;         // hit word:   i[6:0] found[7] d[10:8] last[11]

static const int TOK_WORDS = 5;     // 32-bit words per token on s_in (160 >= 147 bits)

// The lane under test: the stub (bitap_lane_stub.v) or the real lane (rtl/bitap_lane.sv), each an
// RTL blackbox whose C body is used by C simulation.
void bitap_lane_stub(hls::stream<tok_t>& tok, hls::stream<hit_t>& hit);
void bitap_lane_rtl(hls::stream<tok_t>& tok, hls::stream<hit_t>& hit);
