// board/bringup/bitap_bringup.cpp -- a stand-in Bitap kernel for bringing up the board path.
//
// NOT the project's kernel (that is step 3's, in hls/). It has the same external interface --
// BitapCmd on s_cmd, BitapResp on s_done, pair records read on m_axi gmem0, result words written on
// m_axi gmem1, 32-bit words, ap_ctrl_none -- and the simplest body that honours it, so the
// memory-mapped top, the block design, the bitstream and the host code (step 4) can be built and
// tested before the real kernel exists. Swap the real kernel in when it does (board/README.md).
//
// The structure is the course's hist_simple: one compute task between Waveflow's two plain movers.
//
//   s_cmd -> +---------+ -MRCmd-> mem_r_stream (m_rd) -pair words-+
//            |         | <----------------------------------------+
//            | compute | -MWCmd, result words-> mem_w_stream_done (m_wr) -+
//   s_done <-+---------+ <------------------ MemComplete -----------------+
//
// One batch per firing: check m, n, K (a refused batch touches no memory), then per pair the
// initial plan's golden model as hardware: the four masks at once, then one reference base per
// cycle with all K+1 levels computed in that cycle (option (a) of the initial plan), and the
// tracker's rule (smallest d, ties to the smaller i). The response follows the write's completion.
#include "bitap_bringup.h"
#include "mem_r_stream_task.h"
#include "mem_w_stream_done_task.h"
#include <hls_task.h>

typedef ap_uint<128> vec_t;

static vec_t rev128(vec_t x) {
    vec_t y = 0;
    for (int b = 0; b < 128; b++) {
#pragma HLS UNROLL
        y[127 - b] = x[b];
    }
    return y;
}

// One pair: the result word, dist [3:0], pass [4], start [14:8] (0 unless pass).
static word_t bitap_pair(ap_uint<256> rd, ap_uint<256> rf, int m, int n, int K) {
    const vec_t ones = (m == 128) ? vec_t(~vec_t(0)) : vec_t((vec_t(1) << m) - 1);
    // PM[c]: bit m-1-j is 0 if read[j] == c. q[c] bit j marks read[j] == c (j < m); reversing all
    // 128 bits and shifting down by 128-m puts bit j at m-1-j.
    vec_t pm[4];
#pragma HLS ARRAY_PARTITION variable=pm complete
MASKS:
    for (int c = 0; c < 4; c++) {
#pragma HLS UNROLL
        vec_t q = 0;
        for (int j = 0; j < 128; j++) {
#pragma HLS UNROLL
            q[j] = (j < m) && (rd.range(2 * j + 1, 2 * j) == c);
        }
        pm[c] = ones & ~(rev128(q) >> (128 - m));
    }
    vec_t R[8];
#pragma HLS ARRAY_PARTITION variable=R complete
INIT:
    for (int d = 0; d < 8; d++) {
#pragma HLS UNROLL
        R[d] = (ones << d) & ones;
    }
    int dist = K + 1, start = 0;
STEP:
    for (int i = n - 1; i >= 0; i--) {
#pragma HLS PIPELINE II=1
#pragma HLS LOOP_TRIPCOUNT min=1 max=128
        const vec_t p = pm[rf.range(2 * i + 1, 2 * i)];
        vec_t old[8];
        for (int d = 0; d < 8; d++) {
#pragma HLS UNROLL
            old[d] = R[d];
        }
        R[0] = ((old[0] << 1) | p) & ones;
        for (int d = 1; d < 8; d++) {
#pragma HLS UNROLL
            if (d <= K)
                R[d] = old[d - 1] & (old[d - 1] << 1) & (R[d - 1] << 1) & ((old[d] << 1) | p) & ones;
        }
        int d_i = K + 1;
        for (int d = 7; d >= 0; d--) {
#pragma HLS UNROLL
            if (d <= K && !R[d][m - 1]) d_i = d;
        }
        if (d_i <= K && d_i <= dist) {
            dist = d_i;
            start = i;
        }
    }
    word_t w = 0;
    const bool pass = dist <= K;
    w.range(3, 0) = dist;
    w[4] = pass;
    w.range(14, 8) = pass ? start : 0;
    return w;
}

static void bitap_compute(hls::stream<word_t>& s_cmd, hls::stream<word_t>& s_done,
                          hls::stream<word_t>& rd_cmd, hls::stream<word_t>& rd_data,
                          hls::stream<word_t>& wr_cmd, hls::stream<word_t>& wr_data,
                          hls::stream<word_t>& wr_done) {
    BitapCmd cmd;
    cmd.read_stream<MEM_DW>(s_cmd);
    const int m = cmd.m, n = cmd.n, K = cmd.K;
    const bool ok = m >= 1 && m <= 128 && n >= 1 && n <= 128 && K <= 7;
    BitapResp resp;
    resp.job_id = cmd.job_id;
    resp.status = ok ? BitapStatus::OK : BitapStatus::BAD_PARAMS;

    if (ok && cmd.num_pairs != 0) {
        MRCmd rc;
        rc.addr = cmd.pair_addr;
        rc.len = PAIR_WORDS * cmd.num_pairs;
        rc.write_stream<MEM_DW>(rd_cmd);
        MWCmd wc;
        wc.addr = cmd.res_addr;
        wc.len = cmd.num_pairs;
        wc.write_stream<MEM_DW>(wr_cmd);
    PAIRS:
        for (ap_uint<32> p = 0; p < cmd.num_pairs; p++) {
            ap_uint<256> rd = 0, rf = 0;
        LOAD:
            for (int w = 0; w < PAIR_WORDS; w++) {
#pragma HLS PIPELINE II=1
                const word_t x = rd_data.read();
                if (w < 8) rd.range(32 * w + 31, 32 * w) = x;
                else       rf.range(32 * (w - 8) + 31, 32 * (w - 8)) = x;
            }
            wr_data.write(bitap_pair(rd, rf, m, n, K));
        }
        MemComplete done;
        done.read_stream<MEM_DW>(wr_done);
    }
    resp.write_stream<MEM_DW>(s_done);
}

void bitap_bringup(hls::stream<word_t>& s_cmd, const word_t* m_rd, word_t* m_wr,
                   hls::stream<word_t>& s_done) {
#pragma HLS INTERFACE axis port=s_cmd
#pragma HLS INTERFACE m_axi port=m_rd offset=off bundle=gmem0 depth=65536
#pragma HLS stable variable=m_rd
#pragma HLS INTERFACE m_axi port=m_wr offset=off bundle=gmem1 depth=65536
#pragma HLS stable variable=m_wr
#pragma HLS INTERFACE axis port=s_done
#pragma HLS INTERFACE ap_ctrl_none port=return
    hls_thread_local hls::stream<word_t> rd_cmd, wr_cmd, wr_done;
    hls_thread_local hls::stream<word_t, 32> rd_data, wr_data;

    hls_thread_local hls::task t_rd(mem_r_stream_task<MEM_DW>, rd_cmd, m_rd, rd_data);
    hls_thread_local hls::task t_comp(bitap_compute, s_cmd, s_done,
                                      rd_cmd, rd_data, wr_cmd, wr_data, wr_done);
    hls_thread_local hls::task t_wr(mem_w_stream_done_task<MEM_DW>, wr_cmd, wr_data, m_wr, wr_done);
}
