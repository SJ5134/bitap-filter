# Cycles per pair in XSI

Made by `hls/timing_sim.py` from `board/bitap/mm_build.py`'s memory-mapped runs (commands back to back) of `bj:perf_small`: four batches of 2,000 pairs, m = n. Target: max(n/L, 16) cycles per pair (README section 4). Pairs/s at 100 MHz.

| Kernel | n | K | Cycles | Cycles per pair | Target | M pairs/s | Correct |
|---|---|---|---|---|---|---|---|
| hls_L4 | 64 | 0 | 34,125 | 17.1 | 16 | 5.86 | yes |
| hls_L4 | 64 | 7 | 34,020 | 17.0 | 16 | 5.88 | yes |
| hls_L4 | 128 | 0 | 64,025 | 32.0 | 32 | 3.12 | yes |
| hls_L4 | 128 | 7 | 64,005 | 32.0 | 32 | 3.12 | yes |
| rtl_L4 | 64 | 0 | 34,135 | 17.1 | 16 | 5.86 | yes |
| rtl_L4 | 64 | 7 | 34,020 | 17.0 | 16 | 5.88 | yes |
| rtl_L4 | 128 | 0 | 64,025 | 32.0 | 32 | 3.12 | yes |
| rtl_L4 | 128 | 7 | 64,005 | 32.0 | 32 | 3.12 | yes |
