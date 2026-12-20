# RTL lane, out of context on the K26

One `bitap_lane` (rtl/bitap_lane.sv: 8-PE array, 128-bit vectors, i/last delay line, 16-entry
output FIFO and credit counter), implemented out of context on `xck26-sfvc784-2LV-c` with Vivado
2026.1: synthesis, `opt_design`, `place_design`, `phys_opt_design`, `route_design`. One clock,
`ap_clk`; every port has a 0 ns input or output delay against it, so port-to-register paths are
timed against the full period. Reproduce with `eval/ooc/run_lane_ooc.sh` (reports and routed
checkpoints in `build/ooc/<period>ns/`; the reports are committed in
`eval/evidence/ooc/rtl_lane/<period>ns/` by `eval/collect_evidence.py`).

Generated 2026-12-20 by `eval/ooc/make_table.py`.

| target MHz | period (ns) | setup WNS (ns) | hold WHS, reg to reg (ns) | hold WHS, from inputs (ns) | met | fmax (MHz) = 1000 / (period - WNS) | CLB LUTs | of which LUT as memory | CLB registers |
|---|---|---|---|---|---|---|---|---|---|
| 100 | 10 | +5.759 | +0.055 | -0.130 | yes | 235.8 | 1272 | 16 | 3047 |
| 200 | 5 | +1.199 | +0.046 | -0.130 | yes | 263.1 | 1272 | 16 | 3047 |
| 250 | 4 | +0.833 | +0.050 | -0.130 | yes | 315.8 | 1272 | 16 | 3047 |

"Met" is setup and register-to-register hold. Hold from the input ports is listed apart: a
port's 0 ns input delay has no clock-tree delay behind it, so a small negative slack there is an
artifact of the out-of-context constraints. In the kernel the lane's inputs come from HLS FIFO
registers on the same clock tree.

fmax is taken from each run's worst setup path; the highest across the runs is
315.8 MHz. The run closest to that frequency is the
one to quote, because Vivado works harder on a tighter target.

Utilization is the post-route `report_utilization` (K26: 117,120 CLB LUTs and 234,240 CLB
registers). Where the lane uses its logic: `build/ooc/<period>ns/post_route_util_hier.rpt`. The
worst paths: `build/ooc/<period>ns/worst_paths.rpt`.
