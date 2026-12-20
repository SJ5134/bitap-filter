# Bitap overlay, post-implementation (kernel `bitap_kernel`)

`board/bitap/build_overlay.sh`: `rtl/bitap_mmqueue.v` around the kernel, in the KV260 block design
(`board/bitap/bd_bitap.tcl`), Vivado 2026.1, `pl_clk0` = 100 MHz. Whole design (PS, SmartConnects,
adaptor and kernel). Timing: WNS 3.727 ns, WHS 0.010 ns. Reports: `utilization.rpt`,
`utilization_hier.rpt` and `timing_summary.rpt` in `build/board/bitap/bitap_kernel/`, committed in
`eval/evidence/board/bitap_kernel/` by `eval/collect_evidence.py`.

| Resource | Used | Available | % |
|---|---|---|---|
| CLB LUTs | 26899 | 117120 | 22.97 |
| LUT as Logic | 24793 | 117120 | 21.17 |
| LUT as Memory | 2106 | 57600 | 3.66 |
| CLB Registers | 31777 | 234240 | 13.57 |
| CARRY8 | 237 | 14640 | 1.62 |
| Block RAM Tile | 0.5 | 144 | 0.35 |
| URAM | 0 | 64 | 0.00 |
| DSPs | 16 | 1248 | 1.28 |

From `utilization_hier.rpt` (the memory-mapped top, and the kernel inside it):

```
|     bitap_mmqueue_0                                                         |                                                               bitap_bd_bitap_mmqueue_0_0 |      24271 |      22630 |     178 | 1463 | 28757 |      0 |      1 |    0 |         16 |
|         u_kernel                                                            |                                                  bitap_bd_bitap_mmqueue_0_0_bitap_kernel |      23996 |      22435 |      98 | 1463 | 28616 |      0 |      1 |    0 |         16 |
```
