// hls/kernel/bitap_types.h -- what every task of the Bitap kernel shares.
//
// Generated headers (include/, by hls/bitap_build.py from schema/bitap_schema.py and Waveflow):
//   BitapCmd, BitapDesc, BitapResp, LaneHdr   this kernel's messages
//   MemRCmd, MemWCmd                          the framed memory movers' commands
// The lane's two messages are flat words, laid out as in rtl/bitap_pkg.sv (docs/interfaces.md).
#ifndef BITAP_TYPES_H
#define BITAP_TYPES_H

#include <ap_int.h>
#include <hls_stream.h>
#include "streamutils_hls.h"
#include "bitap_cmd.h"
#include "bitap_desc.h"
#include "bitap_resp.h"
#include "lane_hdr.h"
#include "mem_r_cmd.h"
#include "mem_w_cmd.h"

#ifndef BITAP_L
#define BITAP_L 4                       // lanes; pair p goes to lane p mod L
#endif

static const int MEM_DW = 32;           // memory and stream word
static const int PAIR_WORDS = 16;       // one pair record: 8 words of read, 8 of reference
static const int NL = BITAP_L;
static const int M_MAX = 128, N_MAX = 128, K_MAX = 7, NLEV = K_MAX + 1;

typedef ap_uint<MEM_DW> word_t;
typedef streamutils::framed_word<MEM_DW> frame_t;
typedef ap_uint<256> seq_t;             // a packed read or reference: base j at bits [2j+1:2j]
typedef ap_uint<128> vec_t;             // a state vector or a pattern mask
typedef ap_uint<512> masks_t;           // PM[A], PM[C], PM[G], PM[T]: PM[c] at bits [128c+127:128c]
typedef ap_uint<LaneHdr::bitwidth> hdr_t;

// The lane's ports (rtl/bitap_pkg.sv). Both lanes, HLS and RTL, take exactly these types.
typedef ap_uint<147> tok_t;             // pm[127:0] i[134:128] first[135] last[136] msb[143:137] dmax[146:144]
typedef ap_uint<12>  hit_t;             // i[6:0] found[7] d[10:8] last[11]
static const int TOK_I = 128, TOK_FIRST = 135, TOK_LAST = 136, TOK_MSB = 137, TOK_DMAX = 144;
static const int HIT_FOUND = 7, HIT_D = 8, HIT_LAST = 11;

// FIFOs. Every one has an explicit depth, which is the depth it gets in hardware (and in the
// host-compiled C simulation, hls/host_sim/, which blocks a writer on a full FIFO so a depth that
// could deadlock shows up there too). BITAP_UNBOUNDED_FIFOS (tb_lane_tasks.cpp only, which calls the tasks one after another
// in one thread) drops the depths.
#ifdef BITAP_UNBOUNDED_FIFOS
#define BITAP_FIFO(T, D) hls::stream<T>
#else
#define BITAP_FIFO(T, D) hls::stream<T, D>
#endif
static const int HDR_WORDS = MemWCmd::nwords<MEM_DW>() + BitapDesc::nwords<MEM_DW>();
typedef BITAP_FIFO(frame_t, 2 * HDR_WORDS + PAIR_WORDS) frame_fifo_t;   // movers' framed streams
typedef BITAP_FIFO(word_t, 4 * BitapDesc::nwords<MEM_DW>()) desc_fifo_t; // Dispatcher -> Collector
typedef BITAP_FIFO(hdr_t, 4) hdr_fifo_t;     // LaneHdr along a lane, once per batch
typedef BITAP_FIFO(seq_t, 2) rd_fifo_t;      // Dispatcher -> Mask Generator: one read per pair
typedef BITAP_FIFO(seq_t, 4) rf_fifo_t;      // Dispatcher -> Step Sequencer: one reference per pair
typedef BITAP_FIFO(masks_t, 2) masks_fifo_t;   // Mask Generator -> Step Sequencer
typedef BITAP_FIFO(tok_t, 4) tok_fifo_t;     // Step Sequencer -> lane
typedef BITAP_FIFO(hit_t, 16) hit_fifo_t;     // lane -> Match Tracker
typedef BITAP_FIFO(word_t, 4) res_fifo_t;     // Match Tracker -> Collector: one result word per pair

// Per-lane code is written once and expanded for lanes 0..L-1 by LANES(X): every per-lane FIFO is a
// separately named variable (hdr_mg0, hdr_mg1, ...), never an array, because Vitis does not treat a
// top function that builds arrays of hls::stream as a task region (HLS 214-389).
#if BITAP_L == 1
#define LANES(X) X(0)
#elif BITAP_L == 2
#define LANES(X) X(0) X(1)
#elif BITAP_L == 3
#define LANES(X) X(0) X(1) X(2)
#elif BITAP_L == 4
#define LANES(X) X(0) X(1) X(2) X(3)
#else
#error "BITAP_L must be 1..4"
#endif

// The lanes. LANE_RTL picks which one each lane task runs; the RTL lane is a Vitis RTL blackbox
// (hls/lane_rtl/), whose C body (bitap_lane_rtl.cpp) C simulation runs. Vitis refuses the blackbox
// if a task function calls it, so the lane function is the hls::task body itself. The kernel gives
// each lane its own blackbox, bitap_lane_rtl0..3 (bitap_kernel.cpp); tb_lane_tasks.cpp runs the
// C model under its plain name.
void bitap_lane_hls(hls::stream<tok_t>& tok, hls::stream<hit_t>& hit);
void bitap_lane_rtl(hls::stream<tok_t>& tok, hls::stream<hit_t>& hit);
void bitap_lane_rtl0(hls::stream<tok_t>& tok, hls::stream<hit_t>& hit);
void bitap_lane_rtl1(hls::stream<tok_t>& tok, hls::stream<hit_t>& hit);
void bitap_lane_rtl2(hls::stream<tok_t>& tok, hls::stream<hit_t>& hit);
void bitap_lane_rtl3(hls::stream<tok_t>& tok, hls::stream<hit_t>& hit);

void bitap_kernel(hls::stream<word_t>& s_cmd, const word_t* m_rd, word_t* m_wr,
                  hls::stream<word_t>& s_done);

#endif  // BITAP_TYPES_H
