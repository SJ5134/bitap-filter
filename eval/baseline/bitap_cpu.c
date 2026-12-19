// eval/baseline/bitap_cpu.c -- the Bitap filter in plain C, one core: the software baseline.
//
// The same computation as model/bitap_golden.py (and the kernel): 128-bit state vectors as two
// uint64 limbs, all K+1 levels per reference base, the leftmost start of a best match. It reads the
// pair records and commands that board/bitap_jobs.py writes (mem_in.bin, cmds.bin), filters every
// batch, writes mem_out.bin (the result words in place) and prints pairs/s.
//
//   gcc -O3 -march=native -o bitap_cpu bitap_cpu.c        (on the A53: -O3 -mcpu=cortex-a53)
//   ./bitap_cpu <dir> [repeats]
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef struct { uint64_t lo, hi; } v128;

static inline v128 shl1(v128 a) { v128 r = {a.lo << 1, (a.hi << 1) | (a.lo >> 63)}; return r; }
static inline v128 and2(v128 a, v128 b) { v128 r = {a.lo & b.lo, a.hi & b.hi}; return r; }
static inline v128 or2(v128 a, v128 b) { v128 r = {a.lo | b.lo, a.hi | b.hi}; return r; }
static inline int bit(v128 a, int b) { return b < 64 ? (int)((a.lo >> b) & 1) : (int)((a.hi >> (b - 64)) & 1); }
static inline v128 ones_m(int m) {
    v128 r;
    r.lo = m >= 64 ? ~0ULL : ((1ULL << m) - 1);
    r.hi = m >= 128 ? ~0ULL : (m > 64 ? ((1ULL << (m - 64)) - 1) : 0);
    return r;
}
static inline v128 shl(v128 a, int s) {       /* s in 0..7 */
    if (!s) return a;
    v128 r = {a.lo << s, (a.hi << s) | (a.lo >> (64 - s))};
    return r;
}

static uint32_t filter_pair(const uint32_t* rec, int m, int n, int K) {
    const v128 ones = ones_m(m);
    v128 pm[4];
    for (int c = 0; c < 4; c++) pm[c] = ones;
    for (int j = 0; j < m; j++) {
        int c = (rec[j >> 4] >> (2 * (j & 15))) & 3, b = m - 1 - j;
        if (b < 64) pm[c].lo &= ~(1ULL << b); else pm[c].hi &= ~(1ULL << (b - 64));
    }
    v128 R[8], old[8];
    for (int d = 0; d <= K; d++) R[d] = and2(shl(ones, d), ones);
    int dist = K + 1, start = 0;
    for (int i = n - 1; i >= 0; i--) {
        const v128 p = pm[(rec[8 + (i >> 4)] >> (2 * (i & 15))) & 3];
        memcpy(old, R, sizeof(v128) * (K + 1));
        R[0] = and2(or2(shl1(old[0]), p), ones);
        for (int d = 1; d <= K; d++)
            R[d] = and2(and2(and2(old[d - 1], shl1(old[d - 1])), and2(shl1(R[d - 1]), or2(shl1(old[d]), p))), ones);
        for (int d = 0; d <= K && d <= dist; d++)
            if (!bit(R[d], m - 1)) { if (d <= dist) { dist = d; start = i; } break; }
    }
    const int pass = dist <= K;
    return (uint32_t)(dist & 15) | ((uint32_t)pass << 4) | ((uint32_t)(pass ? start : 0) << 8);
}

static uint32_t* load(const char* path, size_t* n) {
    FILE* f = fopen(path, "rb");
    if (!f) { fprintf(stderr, "cannot open %s\n", path); exit(1); }
    fseek(f, 0, SEEK_END);
    *n = (size_t)ftell(f) / 4;
    fseek(f, 0, SEEK_SET);
    uint32_t* p = malloc(*n * 4 + 4);
    if (fread(p, 4, *n, f) != *n) { fprintf(stderr, "short read %s\n", path); exit(1); }
    fclose(f);
    return p;
}

int main(int argc, char** argv) {
    if (argc < 2) { fprintf(stderr, "usage: %s <dir> [repeats]\n", argv[0]); return 1; }
    const int reps = argc > 2 ? atoi(argv[2]) : 1;
    char path[4096];
    size_t nmem, ncmd;
    snprintf(path, sizeof path, "%s/mem_in.bin", argv[1]);
    uint32_t* mem = load(path, &nmem);
    snprintf(path, sizeof path, "%s/cmds.bin", argv[1]);
    uint32_t* cmd = load(path, &ncmd);
    long pairs = 0;
    struct timespec t0, t1;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    for (int r = 0; r < reps; r++) {
        pairs = 0;
        for (size_t k = 0; k + 5 <= ncmd; k += 5) {
            const uint32_t pa = cmd[k + 1], ra = cmd[k + 2], np = cmd[k + 3], w4 = cmd[k + 4];
            const int m = w4 & 0xFF, n = (w4 >> 8) & 0xFF, K = (w4 >> 16) & 0xF;
            if (m < 1 || m > 128 || n < 1 || n > 128 || K > 7) continue;
            for (uint32_t p = 0; p < np; p++) mem[ra + p] = filter_pair(mem + pa + 16 * p, m, n, K);
            pairs += np;
        }
    }
    clock_gettime(CLOCK_MONOTONIC, &t1);
    const double s = (t1.tv_sec - t0.tv_sec) + 1e-9 * (t1.tv_nsec - t0.tv_nsec);
    snprintf(path, sizeof path, "%s/mem_out.bin", argv[1]);
    FILE* f = fopen(path, "wb");
    fwrite(mem, 4, nmem, f);
    fclose(f);
    printf("BITAP_CPU: %ld pairs x %d in %.3f s: %.0f pairs/s\n", pairs, reps, s, pairs * (double)reps / s);
    return 0;
}
