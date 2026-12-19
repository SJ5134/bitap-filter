// hls/kernel/tb_lane_tasks.cpp -- one lane's tasks on their own, against step 1's lane vectors:
// Mask Generator -> Step Sequencer -> lane -> Match Tracker, with every step token and hit word
// written out, so hls/bitap_build.py can compare them with tokens.hex and rdump.txt bit for bit.
// This is the plan's "one shared vector checks that the HLS packing and the RTL unpacking agree":
// the RTL testbenches replay the same tokens.hex.
//
//   tb <lane_in.txt> <out_dir>
//     lane_in.txt: per batch a line 'b <m> <n> <K> <pairs>', then per pair a line of 16 hex words
//     writes tokens.hex (37 hex digits), hits.hex (3), results.hex (8), one per line
// The lane is bitap_lane_hls, or the RTL lane's C model with -DLANE_RTL. Host compile or Vitis csim.
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>
#include "bitap_types.h"
#include "bitap_lane_tasks.h"

#ifdef LANE_RTL
#define LANE_FN bitap_lane_rtl
#else
#define LANE_FN bitap_lane_hls
#endif

static void put_hex(FILE* f, ap_uint<160> v, int digits) {
    for (int k = digits - 1; k >= 0; k--) std::fputc("0123456789abcdef"[(int)v.range(4 * k + 3, 4 * k)], f);
    std::fputc('\n', f);
}

int main(int argc, char** argv) {
    if (argc < 3) { std::fprintf(stderr, "usage: tb <lane_in.txt> <out_dir>\n"); return 1; }
    FILE* in = std::fopen(argv[1], "r");
    if (!in) { std::fprintf(stderr, "cannot open %s\n", argv[1]); return 1; }
    const std::string out = argv[2];
    FILE* ft = std::fopen((out + "/tokens.hex").c_str(), "w");
    FILE* fh = std::fopen((out + "/hits.hex").c_str(), "w");
    FILE* fr = std::fopen((out + "/results.hex").c_str(), "w");
    hdr_fifo_t hdr_mg, hdr_ss, hdr_tr;
    rd_fifo_t rd;
    rf_fifo_t rf;
    masks_fifo_t masks;
    hls::stream<tok_t> tok, tok2;
    hls::stream<hit_t> hit, hit2;
    res_fifo_t res;
    int m, n, K, P, nb = 0, ntok = 0;
    while (std::fscanf(in, " b %d %d %d %d", &m, &n, &K, &P) == 4) {
        LaneHdr h;
        h.m = m; h.n = n; h.K = K; h.lane_pairs = P;
        hdr_mg.write(LaneHdr::pack_to_uint(h));
        for (int p = 0; p < P; p++) {
            ap_uint<512> rec = 0;
            for (int w = 0; w < PAIR_WORDS; w++) {
                unsigned x;
                if (std::fscanf(in, " %x", &x) != 1) { std::fprintf(stderr, "bad lane_in\n"); return 1; }
                rec.range(32 * w + 31, 32 * w) = x;
            }
            rd.write(rec.range(255, 0));
            rf.write(rec.range(511, 256));
        }
        // One batch through the four tasks, one call each (the tasks fire once per batch / pair).
        bitap_maskgen(hdr_mg, rd, hdr_ss, masks);
        bitap_stepseq(hdr_ss, masks, rf, hdr_tr, tok);
        while (!tok.empty()) { tok_t t = tok.read(); put_hex(ft, t, 37); tok2.write(t); ntok++; }
        for (int p = 0; p < P; p++) LANE_FN(tok2, hit);
        while (!hit.empty()) { hit_t x = hit.read(); put_hex(fh, x, 3); hit2.write(x); }
        bitap_tracker(hdr_tr, hit2, res);
        while (!res.empty()) put_hex(fr, res.read(), 8);
        nb++;
    }
    std::fclose(ft); std::fclose(fh); std::fclose(fr); std::fclose(in);
    std::printf("LANE_TASKS: %d batches, %d tokens\n", nb, ntok);
    return 0;
}
