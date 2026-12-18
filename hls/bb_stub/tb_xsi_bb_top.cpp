// hls/bb_stub/tb_xsi_bb_top.cpp -- the synthesized bb_top under XSI, with Waveflow's bus models:
// an AXI4-Stream master on s_in playing vectors/s_in (TVALID low on s_in_stall % of cycles) and an
// AXI4-Stream slave on s_out recording every word (TREADY low on s_out_stall % of cycles).
// Runs until every hit word has arrived (n_hits) plus a drain, or n_cycles. Python checks the words.
#include <cstdio>
#include "xsi_bfm.h"

using namespace wfbfm;

static const char* const DESIGN_DLL = "xsim.dir/bb_top/xsimk.so";

int main() {
    const long n_hits = run_param("n_hits", 1);
    const long n_cycles = run_param("n_cycles", 200000);
    const long drain = 50;

    XsiSim sim(DESIGN_DLL, "bb_top.wdb");
    AxisMaster s_in(sim.dut(), "s_in", {});
    AxisSlave s_out(sim.dut(), "s_out");
    s_in.in_bundle = "vectors/s_in";
    s_in.stall_pct = (int)run_param("s_in_stall", 0);
    s_in.stall_seed = 1;
    s_out.out_bundle = "vectors/s_out";
    s_out.stall_pct = (int)run_param("s_out_stall", 0);
    s_out.stall_seed = 2;

    XsiSimObj* models[] = {&s_in, &s_out};
    for (auto* m : models) m->pre_sim();
    sim.reset([&] { for (auto* m : models) m->drive(); });
    long c = 0, done_at = -1, first_out = -1;
    for (; c < n_cycles; ++c) {
        sim.clock_low();
        for (auto* m : models) m->sample();
        sim.clock_high();
        for (auto* m : models) m->update();
        for (auto* m : models) m->drive();
        if (first_out < 0 && s_out.count() > 0) first_out = c;
        if (done_at < 0 && (long)s_out.count() >= n_hits) done_at = c;
        if (done_at >= 0 && c >= done_at + drain) break;
    }
    for (auto* m : models) m->post_sim();
    std::printf("BB_XSI: %ld cycles, %zu of %ld hit words, first at cycle %ld, last at cycle %ld\n",
                c, s_out.count(), n_hits, first_out, done_at);
    sim.close();
    return 0;
}
