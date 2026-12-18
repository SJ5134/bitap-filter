// board/bitap/tb_xsi_bitap_kernel.cpp -- a Bitap kernel's synthesized RTL under XSI, on its own.
//
// Adapted from the course's tb_xsi_hist_simple.cpp (hwdesign demos/histogram/simple): an AXI4-Stream
// master playing every BitapCmd on s_cmd, an AXI4 read slave on m_axi_gmem0 and a write slave on
// m_axi_gmem1 over one flat memory, and an always-ready AXI4-Stream slave recording s_done. The
// kernel's top name replaces @TOP@ (mm_build.py does it). Python checks the memory and responses.
#include <cstdio>
#include "xsi_bfm.h"

using namespace wfbfm;

#ifdef _WIN32
static const char* const DESIGN_DLL = "xsim.dir/@TOP@/xsimk.dll";
#else
static const char* const DESIGN_DLL = "xsim.dir/@TOP@/xsimk.so";
#endif

// Inputs no model drives: the unused half of each m_axi bundle and the response side-bands.
static const char* const ZERO_PORTS[] = {
    "m_axi_gmem0_AWREADY", "m_axi_gmem0_WREADY", "m_axi_gmem0_BVALID", "m_axi_gmem0_BRESP",
    "m_axi_gmem0_BID", "m_axi_gmem0_BUSER", "m_axi_gmem0_RRESP", "m_axi_gmem0_RID",
    "m_axi_gmem0_RUSER",
    "m_axi_gmem1_ARREADY", "m_axi_gmem1_RVALID", "m_axi_gmem1_RDATA", "m_axi_gmem1_RLAST",
    "m_axi_gmem1_RRESP", "m_axi_gmem1_RID", "m_axi_gmem1_RUSER", "m_axi_gmem1_BRESP",
    "m_axi_gmem1_BID", "m_axi_gmem1_BUSER",
};

int main() {
    const long mem_words = run_param("mem_words", 8192);
    const long resp_words = run_param("resp_words", 10);
    const long n_cycles = run_param("n_cycles", 20000);
    const long drain = 50;

    XsiSim sim(DESIGN_DLL, "@TOP@.wdb");
    FlatMemory mem(mem_words, 4);                       // 32-bit words
    AxisMaster s_cmd(sim.dut(), "s_cmd", {});
    AxiMmReadSlave m_rd(sim.dut(), "m_axi_gmem0", mem);
    AxiMmWriteSlave m_wr(sim.dut(), "m_axi_gmem1", mem);
    AxisSlave s_done(sim.dut(), "s_done");
    sim.pin_low(ZERO_PORTS, sizeof(ZERO_PORTS) / sizeof(ZERO_PORTS[0]));

    mem.load_segs = {{0, 0, "vectors/mem_in"}};
    mem.dump_segs = {{0, 0, "vectors/mem_out"}};
    s_cmd.in_bundle = "vectors/s_cmd";                  // one burst per command
    s_cmd.burst_gap_cycles = (int)run_param("cmd_gap", 0);   // idle cycles between commands
    s_done.out_bundle = "vectors/s_done";

    XsiSimObj* models[] = {&mem, &s_cmd, &m_rd, &m_wr, &s_done};
    for (auto* m : models) m->pre_sim();
    sim.reset([&] { for (auto* m : models) m->drive(); });
    long c = 0, done_at = -1;
    for (; c < n_cycles; ++c) {
        sim.clock_low();
        for (auto* m : models) m->sample();
        sim.clock_high();
        for (auto* m : models) m->update();
        for (auto* m : models) m->drive();
        if (done_at < 0 && (long)s_done.count() >= resp_words) done_at = c;
        if (done_at >= 0 && c >= done_at + drain) break;
    }
    for (auto* m : models) m->post_sim();
    std::printf("BITAP_XSI: %ld cycles, %zu of %ld response words, %d result words written\n",
                c, s_done.count(), resp_words, m_wr.w_count());
    sim.close();
    return 0;
}
