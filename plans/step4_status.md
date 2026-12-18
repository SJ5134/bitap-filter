# Step 4 status: RTL lane in the kernel, and the kernel on the board

As of Fri 12/18. The plan's step 4 (`execution_plan.md`) has three kinds of work:
- work that needs neither step 3's kernel nor the board, all of which is done below;
- work that waits on step 3, for which the runbook is ready;
- work that needs the board (`board/README.md`).

## Done (no board, no step 3)

| Plan item | Where | Rerun | Result |
|---|---|---|---|
| Memory-mapped top around the kernel (adapted from `hist_mmqueue.v`) | `rtl/bitap_mmqueue.v` | | Any kernel with the Bitap ports: its module name is the define `BITAP_KERNEL` |
| Its host-model XSI test (adapted from `tb_xsi_hist_mmqueue.cpp`) | `board/bitap/tb_xsi_bitap_mmqueue.cpp`, `mm_build.py` | `python board/bitap/mm_build.py --verilog <syn/verilog> --top <top> --set corner` | Pass with the bring-up kernel on corner, rand1k and perf_small, commands back to back and 2,000 cycles apart. The kernel alone also passes (`tb_xsi_bitap_kernel.cpp`) |
| Block design as Tcl in `board/`; bitstream at 100 MHz | `board/bitap/bd_bitap.tcl`, `build_overlay.sh` | `board/bitap/build_overlay.sh [<syn/verilog> <top>]` | Built with the bring-up kernel; see `board/README.md` section 7 |
| Host code: `board/bitap_host.py` and a notebook; every result checked against the golden model | `board/bitap_host.py`, `board/bitap_host.ipynb`, `board/bitap_jobs.py` | `python board/bitap/mock_board.py` | Pass against a simulated board; injected faults (a wrong result, a missing response) are reported as FAIL without hanging |
| Board numbers and post-implementation utilization into `eval/` | `board/bitap/report.py` | `report.py impl <build dir>`, `report.py results <json>` | Ready for Monday |

A stand-in kernel made this testable without step 3: `board/bringup/`, the same external interface
and the simplest body. Its README says what it is, and what it is not.

`board/bitap_jobs.py` holds the packing, the command words, a NumPy golden that runs whole batches
(checked against the scalar golden: `python board/bitap_jobs.py --selftest`), the vector sets
(corner, rand1k/10k/100k, perf) and the checks. The plan says the host reuses
`model/gen_vectors.py`'s packing. When step 1 lands, check that the two pack a pair identically,
or switch `bitap_jobs.pack_pairs` to call it. `board/bringup/bringup_build.py` already checks
`schema/bitap_schema.py`'s `BitapCmd` against these command words, as soon as that file exists.

## Waits on step 3 (runbook, Sat 12/19 noon onward)

1. **Swap the lane (cut-off Sat midnight).** In step 3's kernel:
   - make the lane task `hls::task t_lane(bitap_lane_rtl, tok, hit)` under `LANE_RTL`;
   - add `add_files -blackbox hls/lane_rtl/bitap_lane_rtl.json` in place of the HLS lane's source
     (`hls/lane_rtl/README.md`: the lane must be the task body itself, and its streams must be
     `ap_uint<147>` / `ap_uint<12>`);
   - run Siddh's `verify_csim` and `verify_xsi` unchanged. csim proves the C model only; XSI
     proves the RTL lane.
2. **The kernel behind the queues.** For each kernel that passed (HLS lane, RTL lane):
   ```bash
   python board/bitap/mm_build.py --verilog <proj>/sol/syn/verilog --top <top> --set corner --set rand1k
   ```
   A blackbox lane's `.sv` files are in the same `syn/verilog` directory and are picked up.
3. **Bitstream** with four lanes (or one, under the Sunday-noon cut-off):
   ```bash
   board/bitap/build_overlay.sh <proj>/sol/syn/verilog <top>
   python board/bitap/report.py impl build/board/bitap/<top>
   ```
   If timing fails at 100 MHz, the worst paths are in `build/board/bitap/<top>/timing_summary.rpt`.
4. **Board** (cut-off Sun midnight): copy `build/board/bitap/<top>/overlay` and run
   `bitap_host.py` (`board/README.md` section 5). Run Siddh's baseline script on the A53 from
   the repo.
5. **Monday 10:00:** copy `bitap_results.json` back, then run
   `python board/bitap/report.py results <json>...`. Commit `eval/board_results.md`,
   `eval/board_impl.md` and `board/README.md`'s section 7.

## Needs the board

See `board/README.md`:
1. Install the Kria Ubuntu image and Kria-PYNQ (section 1).
2. The pipe-cleaner (section 3).
3. The bring-up overlay (section 5). It tests the host code and the Bitap overlay's address map on
   hardware before the real kernel arrives, so that a board problem on Sunday is not also a
   first-contact problem.
