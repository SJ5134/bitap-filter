# The bring-up kernel

`bitap_bringup` is a stand-in Bitap kernel for testing the board path before step 3's kernel
exists. It is **not** the project's kernel and is not part of the submission's design comparison.

What it shares with the real kernel is the external interface from the initial plan:
- `BitapCmd` in on `s_cmd`, and `BitapResp` out on `s_done` after the batch's last result word is
  in memory;
- pair records read on `m_axi_gmem0`, and result words written on `m_axi_gmem1`;
- 32-bit words, word-offset addresses, `ap_ctrl_none`;
- a refused batch (m or n outside 1..128, or K > 7) touches no memory and still gets one response.

Its body is the simplest one that honours that interface: the course's `hist_simple` structure,
with one compute task between Waveflow's plain movers. Per pair, it builds the four masks at once,
then handles one reference base per cycle with all K+1 levels computed in that cycle.

With it, step 4's board pieces can be built and tested now:
- the memory-mapped top (`rtl/bitap_mmqueue.v`) and its host-model XSI test (`board/bitap/`);
- the block design and the bitstream (`board/bitap/bd_bitap.tcl`, `build_overlay.sh`);
- the host code (`board/bitap_host.py`, `board/bitap_jobs.py`).

The real kernel then drops into the same flow: `board/bitap/build_overlay.sh <its syn/verilog> <its top>`.

```bash
python board/bringup/bringup_build.py                          # csim, synth, XSI (corner set)
python board/bringup/bringup_build.py --set rand1k --set perf_small
```

| File | What it is |
|---|---|
| `bitap_bringup.cpp`, `.h` | The kernel |
| `bitap_schema_bringup.py` | `BitapCmd`/`BitapResp` as Waveflow schemas, with the plan's fields in the plan's order. Provisional: `bringup_build.py` checks that they pack to the same words as `board/bitap_jobs.py` and, once it exists, as step 1's `schema/bitap_schema.py` |
| `tb_bitap_bringup.cpp`, `run.tcl` | C simulation and synthesis |
| `bringup_build.py` | Headers, then csim, synth, then XSI through `board/bitap/mm_build.py` |

## Results (2026-12-18, Vitis/Vivado 2026.1, K26, 10 ns)

| Check | Result |
|---|---|
| csim, corner set: 35 batches covering the plan's corner list, including 5 refused batches and num_pairs = 0, 1, 3, 5 | pass |
| synthesis | estimated Fmax 137 MHz; 25,253 LUTs, 6,038 FFs, 2 BRAM (the unrolled mask builder dominates) |
| XSI, the kernel alone: corner, rand1k (1,000 pairs), perf_small (4 × 2,000 pairs) | pass |
| XSI inside `bitap_mmqueue`, host model on `s_axi`, commands back to back and 2,000 cycles apart: same sets | pass |
| Cycles per pair (perf_small, from the response cycles) | 88 at n = 64, 152 at n = 128 (about n + 24), for K = 0 and K = 7 alike |

At 100 MHz that is about 1.14 M pairs/s at n = 64 and 0.66 M pairs/s at n = 128. If the board's
`bitap_host.py` measures close to this on the bring-up overlay, the host's timing method is
sound, and the real kernel's numbers can be trusted the same way.
