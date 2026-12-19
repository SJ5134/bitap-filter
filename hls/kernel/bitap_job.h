// hls/kernel/bitap_job.h -- the tasks that see whole batches: Control, Pair Dispatcher, Result
// Collector, Response. As in the course's hist_pipeline, one descriptor per job (BitapDesc) is built
// by Control and rides every stream, so the movers never parse anything:
//
//   s_cmd -> Control -[MemRCmd | desc]-> read mover -[desc | 16 words per pair]-> Dispatcher
//   Dispatcher -desc-> Collector;  Dispatcher -LaneHdr, read, ref-> lane l (pair p to l = p mod L)
//   lanes -result words-> Collector -[MemWCmd | desc | results]-> write mover -desc, after the last
//   write is acknowledged-> Response -> s_done
//
// A refused batch (m or n outside 1..128, K > 7) and an empty one travel the same path with
// num_pairs = 0: the movers read and write nothing, the lanes see nothing, and the batch still gets
// exactly one response, in order.
#ifndef BITAP_JOB_H
#define BITAP_JOB_H
#include "bitap_types.h"

// Control: one BitapCmd in, one framed read request out: [MemRCmd(fwd_bursts = 1) | BitapDesc].
static void bitap_control(hls::stream<word_t>& s_cmd, frame_fifo_t& rd_cmd) {
    BitapCmd cmd;
    cmd.read_stream<MEM_DW>(s_cmd);
    const bool ok = cmd.m >= 1 && cmd.m <= M_MAX && cmd.n >= 1 && cmd.n <= N_MAX && cmd.K <= K_MAX;

    BitapDesc d;
    d.job_id = cmd.job_id;
    d.status = ok ? BitapStatus::OK : BitapStatus::BAD_PARAMS;
    d.num_pairs = ok ? (ap_uint<32>)cmd.num_pairs : (ap_uint<32>)0;
    d.m = cmd.m;
    d.n = cmd.n;
    d.K = cmd.K;
    d.res_addr = cmd.res_addr;

    MemRCmd rc;
    rc.addr = cmd.pair_addr;
    rc.len = d.num_pairs * PAIR_WORDS;
    rc.fwd_bursts = 1;
    rc.write_framed_stream<MEM_DW>(rd_cmd);
    d.write_framed_stream<MEM_DW>(rd_cmd);
}

// Pair Dispatcher: [desc | record words] in. The descriptor goes on to the Collector; each lane
// that gets pairs this batch gets a LaneHdr; then each 16-word record becomes a 256-bit read (to the
// lane's Mask Generator) and a 256-bit reference (to its Step Sequencer), pair p to lane p mod L.
// One record word per cycle.
#define DISP_PARAMS(l) , hdr_fifo_t& hdr_mg##l, rd_fifo_t& lane_rd##l, rf_fifo_t& lane_rf##l
#define DISP_HDR(l)                                                                                \
    if (np > (ap_uint<32>)l) {                                                                     \
        h.lane_pairs = (np + (NL - 1 - l)) / NL;                                                   \
        hdr_mg##l.write(LaneHdr::pack_to_uint(h));                                                 \
    }
#define DISP_PUT(l)                                                                                \
    case l:                                                                                        \
        lane_rd##l.write(rd);                                                                      \
        lane_rf##l.write(rf);                                                                      \
        break;

static void bitap_dispatch(frame_fifo_t& rd_data, desc_fifo_t& desc_c LANES(DISP_PARAMS)) {
    BitapDesc d;
    d.read_framed_stream<MEM_DW>(rd_data);
    d.write_stream<MEM_DW>(desc_c);
    const ap_uint<32> np = d.num_pairs;

    LaneHdr h;
    h.m = d.m;
    h.n = d.n;
    h.K = d.K;
    LANES(DISP_HDR)

    ap_uint<512> buf = 0;               // record words shift in from the top: word 0 ends at [31:0]
    int lane = 0;
    const ap_uint<37> nw = (ap_uint<37>)np * PAIR_WORDS;
WORDS:
    for (ap_uint<37> w = 0; w < nw; w++) {
#pragma HLS PIPELINE II=1
#pragma HLS LOOP_TRIPCOUNT min=16 max=16000
        bool last;
        const word_t x = streamutils::read_boundary_word<frame_t, MEM_DW>(rd_data, last);
        buf = ((ap_uint<512>)x << 480) | (buf >> 32);
        if (w.range(3, 0) == PAIR_WORDS - 1) {
            const seq_t rd = buf.range(255, 0), rf = buf.range(511, 256);
            switch (lane) { LANES(DISP_PUT) default: break; }
            lane = (lane == NL - 1) ? 0 : lane + 1;
        }
    }
}

// Result Collector: frames the write, [MemWCmd(fwd_bursts = 1) | desc | result words], taking pair
// p's result from lane p mod L -- the order the Dispatcher dealt them, so no reorder buffer.
#define COLL_PARAMS(l) , res_fifo_t& res##l
#define COLL_GET(l)                                                                                \
    case l:                                                                                        \
        r = res##l.read();                                                                         \
        break;

static void bitap_collect(desc_fifo_t& desc_c, frame_fifo_t& wr_data LANES(COLL_PARAMS)) {
    BitapDesc d;
    d.read_stream<MEM_DW>(desc_c);
    const ap_uint<32> np = d.num_pairs;
    MemWCmd wc;
    wc.addr = d.res_addr;
    wc.len = np;
    wc.fwd_bursts = 1;
    wc.write_framed_stream<MEM_DW>(wr_data);
    d.write_framed_stream<MEM_DW>(wr_data);
    int lane = 0;
RESULTS:
    for (ap_uint<32> p = 0; p < np; p++) {
#pragma HLS PIPELINE II=1
#pragma HLS LOOP_TRIPCOUNT min=1 max=1000
        word_t r = 0;
        switch (lane) { LANES(COLL_GET) default: break; }
        streamutils::write_boundary_word<frame_t, MEM_DW>(wr_data, r, p == np - 1);
        lane = (lane == NL - 1) ? 0 : lane + 1;
    }
}

// Response: the descriptor the write mover echoes once memory has acknowledged the batch's last
// result word, as one BitapResp.
static void bitap_response(hls::stream<word_t>& wr_done, hls::stream<word_t>& s_done) {
    BitapDesc d;
    d.read_stream<MEM_DW>(wr_done);
    BitapResp r;
    r.job_id = d.job_id;
    r.status = d.status;
    r.write_stream<MEM_DW>(s_done);
}

#endif  // BITAP_JOB_H
