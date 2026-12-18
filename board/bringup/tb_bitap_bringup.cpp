// board/bringup/tb_bitap_bringup.cpp -- C simulation of the bring-up kernel.
//   tb <in_dir> <out_dir>: reads mem_in.bin and cmds.bin (board/bitap_jobs.py save()), runs every
//   command, writes mem_out.bin and resp.bin. bringup_build.py checks them (bitap_jobs.check).
#include <cstdio>
#include <cstdint>
#include <string>
#include <vector>
#include "bitap_bringup.h"

static std::vector<uint32_t> read_raw(const std::string& path) {
    std::vector<uint32_t> v;
    FILE* f = std::fopen(path.c_str(), "rb");
    if (!f) { std::fprintf(stderr, "cannot open %s\n", path.c_str()); return v; }
    uint32_t w;
    while (std::fread(&w, 4, 1, f) == 1) v.push_back(w);
    std::fclose(f);
    return v;
}

static void write_raw(const std::string& path, const std::vector<uint32_t>& v) {
    FILE* f = std::fopen(path.c_str(), "wb");
    if (!f) return;
    std::fwrite(v.data(), 4, v.size(), f);
    std::fclose(f);
}

int main(int argc, char** argv) {
    const std::string in_dir = argc > 1 ? argv[1] : "vectors";
    const std::string out_dir = argc > 2 ? argv[2] : ".";
    std::vector<uint32_t> mem_in = read_raw(in_dir + "/mem_in.bin");
    std::vector<uint32_t> cmds = read_raw(in_dir + "/cmds.bin");
    const int cw = BitapCmd::nwords<MEM_DW>(), rw = BitapResp::nwords<MEM_DW>();
    if (mem_in.empty() || cmds.empty() || cmds.size() % cw) { std::fprintf(stderr, "bad vectors\n"); return 1; }
    const int njobs = (int)(cmds.size() / cw);
    std::vector<word_t> mem(mem_in.begin(), mem_in.end());
    hls::stream<word_t> s_cmd, s_done;
    for (uint32_t w : cmds) s_cmd.write(w);
    bitap_bringup(s_cmd, mem.data(), mem.data(), s_done);
    std::vector<uint32_t> resp;
    for (int i = 0; i < njobs * rw; i++) resp.push_back((uint32_t)s_done.read());
    write_raw(out_dir + "/mem_out.bin", std::vector<uint32_t>(mem.begin(), mem.end()));
    write_raw(out_dir + "/resp.bin", resp);
    std::printf("BRINGUP_CSIM: %d jobs, %d responses\n", njobs, (int)(resp.size() / rw));
    return 0;
}
