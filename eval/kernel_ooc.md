# The kernel on the K26: HLS estimate and out-of-context implementation

The whole kernel `bitap_kernel` (`hls/kernel/`), as Vitis HLS 2026.1 synthesized it (`hls/bitap_build.py`), then implemented out of context on `xck26-sfvc784-2LV-c` with Vivado 2026.1 at 100 MHz: synthesis, `opt_design`, `place_design`, `phys_opt_design`, `route_design` (`eval/ooc/kernel_ooc.tcl`). As for the lane alone (`eval/lane_ooc.md`), every port has a 0 ns input or output delay against `ap_clk`. The kernel's ports are its AXI4-Stream and `m_axi` interfaces; the memory-mapped queues, the interconnect and the Zynq are not included (the board overlay has them: `board/README.md`). Reproduce with `eval/ooc/run_kernel_ooc.sh` after `hls/bitap_build.py` (reports in `build/hls/<variant>/proj/sol/syn/report/` and `build/ooc/kernel/<variant>/`). Committed copies, made by `eval/collect_evidence.py`: `eval/evidence/hls/<variant>/` (the kernel's synthesis report, and one report per loop in `loops/`) and `eval/evidence/ooc/kernel/<variant>/` (post-route utilization, timing and worst paths).

Generated 2026-12-20 by `eval/ooc/make_kernel_table.py`.

## Whole kernel

| Variant | Lane | HLS estimated clock | HLS LUTs | HLS FFs | HLS BRAM_18K | HLS DSP | Post-route at 100 MHz: WNS (ns) | WHS, reg to reg (ns) | WHS, from inputs (ns) | Met | fmax (MHz) = 1000 / (10 − WNS) | CLB LUTs | CLB registers | BRAM tiles | DSP |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| hls_L4 | HLS one-cycle lane | 7.300 ns (137 MHz) | 103,710 | 17,736 | 8 | 16 | +2.332 | +0.041 | -0.130 | yes | 130.4 | 29,587 (25.3%) | 20,464 (8.7%) | 0.5 | 16 |
| rtl_L4 | RTL systolic lane (blackbox) | 7.300 ns (137 MHz) | 78,598 | 25,876 | 8 | 16 | +2.571 | +0.037 | -0.130 | yes | 134.6 | 23,999 (20.5%) | 28,616 (12.2%) | 0.5 | 16 |

K26 PL: 117,120 CLB LUTs, 234,240 CLB registers, 144 BRAM tiles, 1,248 DSPs. The HLS columns are Vitis's estimate before Vivado; for the RTL lane Vitis does not estimate the blackbox and adds the figures declared in `hls/lane_rtl/bitap_lane_rtl.json` (1,272 LUTs and 3,047 FFs per lane, from `eval/lane_ooc.md`). "Met" is setup and register-to-register hold. "WHS, from inputs" is the worst hold slack overall, which is on a path from an input port: a port's 0 ns input delay has no clock-tree delay behind it, so a small negative slack there is an artifact of the out-of-context constraints (`eval/lane_ooc.md`).

## Where the logic goes

Each group sums all its instances ("× L": one per lane). Post-route numbers come from `post_route_util_hier.rpt`, HLS numbers from the instance table of `bitap_kernel_csynth.rpt` (its FIFOs from the FIFO row). Vivado synthesizes with its default `-flatten_hierarchy rebuilt`, which optimizes across task boundaries and then rebuilds the hierarchy, so logic can be counted in a neighbouring instance (a task's input FIFO, for example). The split between neighbours is approximate; the totals in the table above are exact.

| Task | hls_L4 LUTs (HLS → post-route) | hls_L4 FFs (HLS → post-route) | rtl_L4 LUTs (HLS → post-route) | rtl_L4 FFs (HLS → post-route) |
|---|---|---|---|---|
| FIFOs between the tasks | 2,684 → 12,517 | 4,221 → 6,486 | 2,684 → 9,108 | 4,221 → 6,486 |
| Control | 217 → 140 | 161 → 229 | 217 → 140 | 161 → 229 |
| Read mover + `m_axi` gmem0 | 1,360 → 812 | 1,016 → 1,186 | 1,360 → 813 | 1,016 → 1,186 |
| Pair Dispatcher | 791 → 165 | 804 → 803 | 791 → 168 | 804 → 803 |
| Mask Generator, × L | 39,896 → 5,446 | 1,168 → 1,071 | 39,896 → 5,446 | 1,168 → 1,071 |
| Step Sequencer, × L | 24,528 → 992 | 3,820 → 3,564 | 24,528 → 988 | 3,820 → 3,564 |
| Lane, × L | 30,200 → 7,273 | 4,048 → 4,036 | 5,088 → 5,088 | 12,188 → 12,188 |
| Match Tracker, × L | 1,320 → 225 | 500 → 404 | 1,320 → 216 | 500 → 404 |
| Result Collector | 570 → 249 | 364 → 299 | 570 → 265 | 364 → 299 |
| Write mover + `m_axi` gmem1 | 2,066 → 1,199 | 1,628 → 2,160 | 2,066 → 1,199 | 1,628 → 2,160 |
| Response | 78 → 46 | 6 → 74 | 78 → 46 | 6 → 74 |

## One lane inside the kernel (post-route)

| Variant | Lane | Lanes | LUTs per lane | FFs per lane | LUTs in each token FIFO (`tok<l>_U`) | Lane + its token FIFO: LUTs, all lanes (per lane) |
|---|---|---|---|---|---|---|
| hls_L4 | HLS one-cycle lane | 4 | 1,811–1,826 | 1,009 | 846–1,028 | 11,021 (2,755) |
| rtl_L4 | RTL systolic lane (blackbox) | 4 | 1,272 | 3,047 | 84 | 5,424 (1,356) |

The token FIFO is the lane's input FIFO, which the Step Sequencer writes. It is the same module in both kernels (`fifo_w147_d4_S`), and the Step Sequencer is the same size in both (previous table). So the extra LUTs that Vivado places in the token FIFOs of the HLS-lane kernel are the HLS lane's logic, moved across the boundary. The RTL lane latches each token before any logic (the token register in `rtl/bitap_lane.sv`), and its token FIFO holds only the FIFO. The lane plus its token FIFO is therefore the fair per-lane comparison. The RTL lane alone, out of context: 1,272 LUTs and 3,047 registers (`eval/lane_ooc.md`).

## Worst path at 100 MHz

From `worst_paths.rpt`:

| Variant | Slack (ns) | From | To | Logic levels | Route share |
|---|---|---|---|---|---|
| hls_L4 | 2.332 | `bitap_stepseq_10_U0/grp_bitap_stepseq_10_Pipeline_STEPS_fu_74/i_reg_4770_pp0_iter2_reg_reg[1]` | `tok2_U/U_bitap_kernel_fifo_w147_d4_S_ShiftReg/SRL_SIG_reg[3][124]_srl4` | 6  (LUT6=3 MUXF7=2 MUXF8=1) | 89.489% |
| rtl_L4 | 2.571 | `bitap_stepseq_5_U0/grp_bitap_stepseq_5_Pipeline_STEPS_fu_74/i_reg_4770_pp0_iter2_reg_reg[1]` | `tok1_U/U_bitap_kernel_fifo_w147_d4_S_ShiftReg/SRL_SIG_reg[3][90]_srl4` | 6  (LUT6=3 MUXF7=2 MUXF8=1) | 90.049% |

## Loops (Vitis HLS)

Every loop in the kernel's tasks, from the `*_csynth.rpt` reports. A row covers all lane copies of a task; II is the initiation interval in cycles.

| Task | Loop | hls_L4: II target / achieved, iteration latency | rtl_L4: II target / achieved, iteration latency |
|---|---|---|---|
| `bitap_collect` | `RESULTS` | 1 / 1, 2 | 1 / 1, 2 |
| `bitap_dispatch` | `WORDS` | 1 / 1, 2 | 1 / 1, 2 |
| `bitap_lane_hls` | `TOKENS` | 1 / 1, 2 | – |
| `bitap_maskgen` | `PAIRS` | 1 / 1, 2 | 1 / 1, 2 |
| `bitap_stepseq` | `STEPS` | 1 / 1, 3 | 1 / 1, 3 |
| `bitap_tracker` | `HITS` | 1 / 1, 3 | 1 / 1, 3 |
| `mem_r_stream_framed_task` | `A2S` | 1 / 1, 3 | 1 / 1, 3 |
| `mem_r_stream_framed_task` | `RELAY` | 1 / 1, 1 | 1 / 1, 1 |
| `mem_w_stream_framed_done_task` | `BUFF` | 1 / 1, 1 | 1 / 1, 1 |
| `mem_w_stream_framed_done_task` | `ECHO` | 1 / 1, 2 | 1 / 1, 2 |
| `mem_w_stream_framed_done_task` | `S2A` | 1 / 1, 3 | 1 / 1, 3 |
