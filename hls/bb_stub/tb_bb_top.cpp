// hls/bb_stub/tb_bb_top.cpp -- C simulation of bb_top: play s_in.bin, write s_out.bin.
//   argv[1] input dir (s_in.bin: 32-bit words, TOK_WORDS per token; n_hits.txt: hit words expected)
//   argv[2] output dir (s_out.bin: one 32-bit word per hit word)
// Python (bb_build.py) checks s_out.bin.
#include <cstdio>
#include <vector>
#include "bb_types.h"

void bb_top(hls::stream<word_t>& s_in, hls::stream<word_t>& s_out);

int main(int argc, char** argv) {
    if (argc < 3) { std::printf("usage: tb <in_dir> <out_dir>\n"); return 1; }
    std::string in = argv[1], out = argv[2];
    std::vector<uint32_t> words;
    FILE* f = std::fopen((in + "/s_in.bin").c_str(), "rb");
    if (!f) { std::printf("no %s/s_in.bin\n", in.c_str()); return 1; }
    uint32_t w;
    while (std::fread(&w, 4, 1, f) == 1) words.push_back(w);
    std::fclose(f);
    long n_hits = 0;
    f = std::fopen((in + "/n_hits.txt").c_str(), "r");
    if (!f || std::fscanf(f, "%ld", &n_hits) != 1) { std::printf("no n_hits.txt\n"); return 1; }
    std::fclose(f);

    hls::stream<word_t> s_in, s_out;
    for (uint32_t x : words) s_in.write(x);
    bb_top(s_in, s_out);
    std::vector<uint32_t> hits;
    for (long k = 0; k < n_hits; k++) hits.push_back((uint32_t)s_out.read());
    f = std::fopen((out + "/s_out.bin").c_str(), "wb");
    std::fwrite(hits.data(), 4, hits.size(), f);
    std::fclose(f);
    std::printf("BB_CSIM: %zu words in, %zu hit words out\n", words.size(), hits.size());
    return 0;
}
