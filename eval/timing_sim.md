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

# Latency per batch in XSI

From the corner set's memory-mapped run with commands 2,000 cycles apart, so each batch runs alone: cycles from the host writing the command into `qcmd` to the host reading the response from `qresp`, as the A53 will. m and K do not change it. Source: `build/mm/bitap_kernel/<variant>-corner/` (`results/summary.json` and `xsi_mm/gap2000/cmd_sent/`); the response cycles are also committed in `eval/evidence/xsi/<variant>-corner.json`.

| Batch | m | n | K | Pairs | hls_L4 (cycles) | rtl_L4 (cycles) |
|---|---|---|---|---|---|---|
| refused (`BAD_PARAMS`) | 0 | 64 | 3 | 3 | 45 | 45 |
| empty (`num_pairs` = 0) | 32 | 96 | 4 | 0 | 45 | 45 |
| 1 pair, n = 8 | 7 | 8 | 7 | 1 | 70 | 80 |
| 1 pair, n = 64 | 4 | 64 | 0 | 1 | 126 | 136 |
| 1 pair, n = 128 | 50 | 128 | 0 | 1 | 190 | 200 |
| 2 pairs, n = 128 | 128 | 128 | 0 | 2 | 207 | 217 |
| 5 pairs, n = 128 | 1 | 128 | 7 | 5 | 319 | 329 |
| 17 pairs, n = 96 | 32 | 96 | 4 | 17 | 543 | 553 |

hls_L4: one pair takes 62 + n cycles, on every one-pair batch of the corner set (7 batches).

rtl_L4: one pair takes 72 + n cycles, on every one-pair batch of the corner set (7 batches).
