// hls/kernel/bitap_kernel.cpp -- the Bitap edit-distance filter kernel (step 3).
//
// Free-running (ap_ctrl_none): concurrent hls::tasks joined by FIFOs, load -> compute -> store, as in
// the course's hist_pipeline (unit 10). Memory is reached only through Waveflow's framed movers, so
// reading batch b+1, filtering batch b and writing batch b-1 overlap. The lane tasks are replicated
// BITAP_L times (default 4); pair p goes to lane p mod L.
//
//   s_cmd -> Control -> read mover (m_axi gmem0) -> Dispatcher -+-> lane 0 .. L-1 -+-> Collector
//                                                              +--- descriptor ----+      |
//   s_done <- Response <- write mover (m_axi gmem1, after the last write response) <-------+
//
//   lane l:  Mask Generator -> Step Sequencer -> lane (HLS, or the RTL blackbox) -> Match Tracker
//
// External interface (docs/interfaces.md, section 1), the same as the bring-up kernel's, so
// rtl/bitap_mmqueue.v, the block design and the host code take this kernel unchanged:
//   s_cmd   AXI4-Stream, 32-bit: one BitapCmd (5 words) per batch
//   m_rd    m_axi gmem0, offset=off: the 64-byte pair records (word offsets)
//   m_wr    m_axi gmem1, offset=off: one 32-bit result word per pair
//   s_done  AXI4-Stream, 32-bit: one BitapResp (2 words) per batch, after its results are in memory
//
// Compile-time switches: BITAP_L (lanes), LANE_RTL (lane task l runs the RTL blackbox
// bitap_lane_rtl<l>, a copy of hls/lane_rtl/'s, instead of bitap_lane_hls).
#include "bitap_types.h"
#include "bitap_job.h"
#include "bitap_lane_tasks.h"
#include "mem_r_stream_framed_task.h"
#include "mem_w_stream_framed_done_task.h"
#include <hls_task.h>

// Under LANE_RTL each lane runs its own copy of the RTL blackbox, bitap_lane_rtl0..3 (written by
// hls/bitap_build.py from hls/lane_rtl/): when several tasks run one function, Vitis clones it
// (bitap_lane_rtl.10, .11, ...), and C synthesis crashes on a cloned blackbox
// (hls/lane_rtl/README.md, rule 6).
#ifdef LANE_RTL
#define LANE_FN(l) bitap_lane_rtl##l
#else
#define LANE_FN(l) bitap_lane_hls
#endif

// One lane's FIFOs and its four tasks. The lane task's body is the lane function itself (an RTL
// blackbox may not be called from inside a task body: hls/lane_rtl/README.md, rule 1).
#define LANE_FIFOS(l)                                                                              \
    hls_thread_local hdr_fifo_t hdr_mg##l, hdr_ss##l, hdr_tr##l;                                   \
    hls_thread_local rd_fifo_t lane_rd##l;                                                         \
    hls_thread_local rf_fifo_t lane_rf##l;                                                         \
    hls_thread_local masks_fifo_t masks##l;                                                        \
    hls_thread_local tok_fifo_t tok##l;                                                            \
    hls_thread_local hit_fifo_t hit##l;                                                            \
    hls_thread_local res_fifo_t res##l;
#define LANE_TASKS(l)                                                                              \
    hls_thread_local hls::task t_mg##l(bitap_maskgen, hdr_mg##l, lane_rd##l, hdr_ss##l, masks##l); \
    hls_thread_local hls::task t_ss##l(bitap_stepseq, hdr_ss##l, masks##l, lane_rf##l, hdr_tr##l,  \
                                       tok##l);                                                    \
    hls_thread_local hls::task t_ln##l(LANE_FN(l), tok##l, hit##l);                                \
    hls_thread_local hls::task t_tr##l(bitap_tracker, hdr_tr##l, hit##l, res##l);
#define DISP_ARGS(l) , hdr_mg##l, lane_rd##l, lane_rf##l
#define COLL_ARGS(l) , res##l

void bitap_kernel(hls::stream<word_t>& s_cmd, const word_t* m_rd, word_t* m_wr,
                  hls::stream<word_t>& s_done) {
#pragma HLS INTERFACE axis port=s_cmd
#pragma HLS INTERFACE m_axi port=m_rd offset=off bundle=gmem0 depth=65536
#pragma HLS stable variable=m_rd
#pragma HLS INTERFACE m_axi port=m_wr offset=off bundle=gmem1 depth=65536
#pragma HLS stable variable=m_wr
#pragma HLS INTERFACE axis port=s_done
#pragma HLS INTERFACE ap_ctrl_none port=return
    // Framed FIFOs hold two whole headers (a memory command and the descriptor) and a record, so a
    // task can pass the next batch's header on while the task after it is still busy.
    hls_thread_local frame_fifo_t rd_cmd, rd_data, wr_data;
    hls_thread_local hls::stream<word_t, 2 * BitapDesc::nwords<MEM_DW>()> wr_done;
    hls_thread_local desc_fifo_t desc_c;
    LANES(LANE_FIFOS)

    hls_thread_local hls::task t_ctrl(bitap_control, s_cmd, rd_cmd);
    hls_thread_local hls::task t_rd(mem_r_stream_framed_task<MEM_DW>, rd_cmd, m_rd, rd_data);
    hls_thread_local hls::task t_disp(bitap_dispatch, rd_data, desc_c LANES(DISP_ARGS));
    LANES(LANE_TASKS)
    hls_thread_local hls::task t_coll(bitap_collect, desc_c, wr_data LANES(COLL_ARGS));
    hls_thread_local hls::task t_wr(mem_w_stream_framed_done_task<MEM_DW, BitapDesc::nwords<MEM_DW>()>,
                                    wr_data, m_wr, wr_done);
    hls_thread_local hls::task t_resp(bitap_response, wr_done, s_done);
}
