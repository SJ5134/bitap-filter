# Design option: the HLS one-cycle lane against the RTL systolic lane

The plan's design-option comparison (execution plan, step 5): LUTs, registers and fmax of each lane on the K26 (`xck26-sfvc784-2LV-c`), Vivado 2026.1, post-route. Both lanes are built for K ≤ 7 (eight levels; K is a run-time input), have the same ports (`docs/interfaces.md` §4) and give the same hit words on every vector.

- **(a) HLS one-cycle lane** (`hls/kernel/bitap_lane_hls.cpp`): all eight levels of the recurrence in one cycle per base. Vitis HLS synthesizes it alone at each clock (`hls/run.tcl`, stage `lane_synth`), then Vivado implements it out of context with `eval/ooc/kernel_ooc.tcl`.
- **(c) RTL systolic lane** (`rtl/bitap_lane.sv`): eight PEs, one level each, pipelined; with its 16-entry output FIFO and credit counter. From `eval/lane_ooc.md` (`eval/ooc/lane_ooc.tcl`).

Both flows are the same: synthesis, `opt_design`, `place_design`, `phys_opt_design`, `route_design`; `ap_clk` at the period, 0 ns input and output delays on every other port. The HLS lane alone has no FIFOs (its ports are `ap_fifo` handshakes), so these numbers slightly favour it; the in-kernel table below counts each lane with its input FIFO.

Generated 2026-12-20 by `eval/ooc/hls_lane_ooc.py`. Reports: `build/hls/lane_hls_<p>ns/proj/sol/syn/report/`, `build/ooc/hls_lane/<p>ns/` and `build/ooc/<p>ns/`.

## Each lane alone, out of context

| Target | Lane | HLS: estimated clock | HLS: `TOKENS` II | Iteration latency (cycles) | WNS (ns) | Met | fmax (MHz) = 1000 / (period − WNS) | M tokens/s at fmax | CLB LUTs | of which LUT as memory | CLB registers |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 100 MHz (10 ns) | (a) HLS | 6.677 ns | 1 | 2 | +5.058 | yes | 202.3 | 202.3 | 2,562 | 0 | 1,010 |
| 100 MHz (10 ns) | (c) RTL | – | 1 | 11 | +5.759 | yes | 235.8 | 235.8 | 1,272 | 16 | 3,047 |
| 200 MHz (5 ns) | (a) HLS | 3.593 ns | 1 | 3 | +1.051 | yes | 253.2 | 253.2 | 2,036 | 0 | 1,435 |
| 200 MHz (5 ns) | (c) RTL | – | 1 | 11 | +1.199 | yes | 263.1 | 263.1 | 1,272 | 16 | 3,047 |
| 250 MHz (4 ns) | (a) HLS | 2.835 ns | 1 | 4 | +0.913 | yes | 323.9 | 323.9 | 2,436 | 2 | 1,577 |
| 250 MHz (4 ns) | (c) RTL | – | 1 | 11 | +0.833 | yes | 315.8 | 315.8 | 1,272 | 16 | 3,047 |

"M tokens/s at fmax" is fmax / II: one reference base per token. The RTL lane's latency is 11 cycles from token to hit word; the HLS lane's is its loop's iteration latency. Vivado works hardest on the tightest target, so each lane's best fmax is the one to quote.

## Each lane inside the four-lane kernel (post-route, 100 MHz)

From `eval/kernel_ooc.md`. Vivado moves part of the HLS lane's logic into its input FIFO, so the fair per-lane count is the lane plus its token FIFO.

| Kernel | Lane LUTs | Lane registers | Lane + token FIFO, LUTs (all 4 lanes, per lane) | Kernel CLB LUTs | Kernel fmax (MHz) |
|---|---|---|---|---|---|
| `hls_L4`, (a) HLS lane | 1,811–1,826 | 1,009 | 11,021 (2,755) | 29,587 (25.3%) | 130.4 |
| `rtl_L4`, (c) RTL lane | 1,272 | 3,047 | 5,424 (1,356) | 23,999 (20.5%) | 134.6 |

Both kernels give the same cycles per pair in XSI (`eval/timing_sim.md`): at 100 MHz neither lane is the bottleneck, and in both kernels the worst path is in the Step Sequencer, which caps the kernel near 130 MHz.

## Reading

- **Speed:** the RTL lane reaches 315.8 MHz alone; the HLS lane 323.9 MHz (at 4 ns, II 1), so 323.9 M tokens/s against 315.8 M: the HLS lane is 1.03× faster per lane.
- **Area alone:** 2,436 LUTs and 1,577 registers (HLS) against 1,272 and 3,047 (RTL): 1.92× the LUTs, 0.52× the registers. In the kernel, with each lane's input FIFO: 11,021 (2,755) against 5,424 (1,356) LUTs.
- **Why:** the HLS lane computes all eight levels in one cycle (R[d] needs R[d−1] of the same base), then the 128:1 hit select; its worst path at 4 ns has 4  (LUT6=3 MUXF7=1) logic levels (72.712% routing; `build/ooc/hls_lane/4ns/worst_paths.rpt`). The RTL lane puts one level in each PE and pipelines the bases through them, which shortens the path to one level and costs registers (each PE keeps its own R and old R).
- **Choice:** at the kernel's 100 MHz both lanes give the same throughput; the RTL lane does it with fewer LUTs and with the clock headroom to go faster once the Step Sequencer path is pipelined. The board overlay uses the RTL lane (`rtl_L4`).
