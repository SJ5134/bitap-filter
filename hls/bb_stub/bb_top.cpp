// hls/bb_stub/bb_top.cpp -- a small hls::task design around an RTL-blackbox lane.
//
//   s_in -> src (5 words -> one step token) -> lane (RTL blackbox) -> sink (hit word -> 1 word) -> s_out
//
// Free-running (ap_ctrl_none), like the Bitap kernel will be. The lane is chosen at compile time:
//   BB_LANE = 0  the stub (bitap_lane_stub.v), BB_LANE = 1  the real lane (rtl/bitap_lane.sv)
// and how it is placed:
//   BB_WRAP = 0  the blackbox function is the hls::task body itself
//   BB_WRAP = 1  an hls::task body that calls the blackbox function: Vitis 2026.1 refuses it at
//                synthesis ("Ap_ctrl_none blackbox module ... can not be used in sequential region"),
//                so the kernel must use the BB_WRAP = 0 form
#include "bb_types.h"
#include <hls_task.h>

#ifndef BB_LANE
#define BB_LANE 0
#endif
#ifndef BB_WRAP
#define BB_WRAP 0
#endif

#if BB_LANE == 0
#define LANE_FN bitap_lane_stub
#else
#define LANE_FN bitap_lane_rtl
#endif

static void src_task(hls::stream<word_t>& s_in, hls::stream<tok_t>& tok) {
    tok_t t = 0;
WORDS:
    for (int w = 0; w < TOK_WORDS; w++) {
#pragma HLS pipeline II=1
        word_t x = s_in.read();
        if (w < TOK_WORDS - 1) t.range(32 * w + 31, 32 * w) = x;
        else                   t.range(146, 128) = x.range(18, 0);
    }
    tok.write(t);
}

static void sink_task(hls::stream<hit_t>& hit, hls::stream<word_t>& s_out) {
    s_out.write((word_t)hit.read());
}

#if BB_WRAP == 1
static void lane_task(hls::stream<tok_t>& tok, hls::stream<hit_t>& hit) {
    LANE_FN(tok, hit);
}
#undef LANE_FN
#define LANE_FN lane_task
#endif

void bb_top(hls::stream<word_t>& s_in, hls::stream<word_t>& s_out) {
#pragma HLS INTERFACE axis port=s_in
#pragma HLS INTERFACE axis port=s_out
#pragma HLS INTERFACE ap_ctrl_none port=return
    hls_thread_local hls::stream<tok_t, 4> tok;
    hls_thread_local hls::stream<hit_t, 16> hit;
    hls_thread_local hls::task t_src(src_task, s_in, tok);
    hls_thread_local hls::task t_lane(LANE_FN, tok, hit);
    hls_thread_local hls::task t_sink(sink_task, hit, s_out);
}
