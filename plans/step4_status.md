# Step 4 status: RTL lane in the kernel, and the kernel on the board

As of Sun 12/20, evening (first written Fri 12/18). **Step 4 is done.** The plan's step 4
(`execution_plan.md`) has three kinds of work:
- work that needs neither step 3's kernel nor the board: done (first table);
- work that needed step 3's kernel: the lane swap, XSI behind the queues, the kernel's
  implementation numbers and the bitstream are done (second table);
- work that needs the board: done on Sun 12/20, before the board cut-off (third table).

"Done when" (Mon 12/21 10:00): the kernel with the RTL lane passing XSI, board correctness,
pairs/s on the board and the A53 baseline, all committed with their numbers. All four are met.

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
(corner, rand1k/10k/100k, perf) and the checks. Step 1's `pytest model/` checks that it packs every
pair and command of corner and rand1k as `model/gen_vectors.py` does, and `hls/bitap_build.py`
checks `schema/bitap_schema.py`'s `BitapCmd` against its command words.

## Done with step 3's kernel (Sat 12/19, Vitis/Vivado 2026.1, ecs04)

| Plan item | Where | Rerun | Result |
|---|---|---|---|
| Step 2's rerun on step 1's vectors | `verif/rtl/run_all.sh` | `verif/rtl/run_all.sh` | **pass**: array and lane, all 6 modes, on `vectors/corner` and `vectors/rand1k` (`rtl/README.md`, "Tests") |
| **Swap the lane** (cut-off Sat midnight): build Siddh's kernel with `LANE_RTL` and run Siddh's tests on it, unchanged | `hls/kernel/bitap_kernel.cpp` (`LANE_FN(l)`), `hls/run.tcl`, `hls/bitap_build.py` (`gen_lane_copies`) | `python hls/bitap_build.py --sim vitis --lane rtl --lanes 4 --set corner --set rand10k --xsi-set corner --xsi-set rand10k --xsi-set bj:perf_small` | **pass**: lanecheck; Vitis csim on corner and rand10k; synthesis; XSI of the kernel alone on corner, rand10k and `bj:perf_small`. Before it passed, synthesis needed one blackbox per lane (below) |
| The kernel behind the queues, for each kernel that passed | `board/bitap/mm_build.py` (run by `bitap_build.py`'s XSI step) | as above | **pass** for both kernels (`hls_L4`, `rtl_L4`): inside `rtl/bitap_mmqueue.v`, commands back to back and 2,000 cycles apart, on every set |
| Cycles per pair | `hls/timing_sim.py` → `eval/timing_sim.md` | `python hls/timing_sim.py hls_L4 rtl_L4` | both kernels: 17.1 at n = 64 and 32.0 at n = 128 (5.86 M and 3.12 M pairs/s at 100 MHz). The RTL lane's 11-cycle latency adds 10 cycles to the first batch only |
| Post-implementation numbers (here out of context: the kernel without the shell) | `eval/ooc/run_kernel_ooc.sh` → `eval/kernel_ooc.md` | `eval/ooc/run_kernel_ooc.sh hls_L4 rtl_L4` | both kernels close 100 MHz; LUTs, registers and fmax in `eval/kernel_ooc.md` and the README, section 6.2 |
| **Bitstream** with four lanes, from `rtl_L4` (12-20) | `board/bitap/build_overlay.sh`, `board/bitap/report.py` → `eval/board_impl.md` | see the runbook, item 3 | XSI gate passes; 100 MHz met (WNS +3.727 ns, WHS +0.010 ns); 26,899 LUTs (23.0%), within the 75% budget; the overlay directory passes `mock_board.py` on corner, rand10k and perf |
| Blackbox flow recheck after the C model's rename | `hls/bb_stub/` | `python hls/bb_stub/bb_build.py --lane rtl --vec vectors/corner` | **pass**: csim, synthesis, XSI free-running and with stalls, 12,787 hit words |

**What the swap needed.** The runbook below (item 1) planned one `add_files -blackbox` of
`bitap_lane_rtl.json` and four lane tasks running `bitap_lane_rtl`. Vitis csim passed that way, but
C synthesis of the four-lane kernel segfaulted (`BlackBoxModule::getCommonSignal`, from
`CdfgValidator::checkBlackBox`). Vitis clones a function that several tasks run (`bitap_lane_rtl.10`,
`.11`, `.12`), and finds no blackbox for the clones; the one-lane kernel synthesized. Now each lane
has its own blackbox, `bitap_lane_rtl0..3`, with its own JSON, Verilog wrapper and C file, which
`hls/bitap_build.py` writes to `build/hls/lane_rtl/` from the one description in `hls/lane_rtl/`.
Only lane 0's JSON lists the lane's `.sv` files, because Vitis refuses an RTL file name that two
blackboxes share. Both rules are in `hls/lane_rtl/README.md` (rules 6 and 7). The HLS-lane kernel
is unchanged by this: it was rerun through g++ csim (1 lane) and Vitis csim (2 lanes) after the edit.

**Which kernel goes on the board.** Both passed. The plan chose the RTL systolic lane (README,
section 3.2), so the overlay should be built from `rtl_L4`.

## Done on the board (Sun 12/20)

| Plan item | Where | Result |
|---|---|---|
| Kria Ubuntu image and Kria-PYNQ | `board/README.md` §1, §4 | Ubuntu 22.04.4 LTS, PYNQ 3.0.1 |
| Pipe-cleaner (`hist_mmqueue`) | `board/README.md` §3, §4 | `BOARD HIST: PASS` |
| Bring-up overlay | `board/README.md` §5, §7 | `BOARD BITAP: PASS` on corner and rand10k; 0.757 M / 0.438 M pairs/s |
| **The RTL-lane kernel (`rtl_L4`): correctness and pairs/s** | `board/README.md` §6, `eval/board_results.md` | `BOARD BITAP: PASS` on corner, rand10k and rand100k; **3.90 M pairs/s at n = 64, 2.08 M at n = 128**, for K = 0 and 7 |
| A53 software baseline | `board/README.md` §8, `eval/baseline/a53.json` | `BASELINE: PASS`; the kernel is 12× to 37× faster than C on one A53 core |
| Results back in the repository | `board/README.md` §9 | `eval/board_results.md`; the JSON files in `eval/evidence/board/`; README, `results.md` and this page updated |

The board's times are 1.50× XSI's cycles at 100 MHz at every point, for both kernels: the hardware
runs exactly the simulated cycles per pair, but the PL clock appears to have been about 66.7 MHz
(inferred; not read on the board). `board/README.md` §6 has the commands to read the clock and to
rerun at 100 MHz. That rerun is optional and is the only open board item.

## Runbook (as run)

1. ~~Swap the lane~~: done (above).
2. ~~The kernel behind the queues~~: done for both kernels (above).
3. ~~**Bitstream** with four lanes, from the RTL-lane kernel~~: done 12-20 (table above).
   ```bash
   board/bitap/build_overlay.sh build/hls/rtl_L4/proj/sol/syn/verilog bitap_kernel
   python board/bitap/report.py impl build/board/bitap/bitap_kernel
   ```
4. ~~**Board** (cut-off Sun midnight)~~: done 12-20 (table above). Copy `build/board/bitap/bitap_kernel/overlay` and run
   `bitap_host.py` (`board/README.md` section 6). Run Siddh's baseline script on the A53 from
   a clone of the repo (`board/README.md` section 8):
   `python3 eval/baseline/bitap_baseline.py --pairs 100000 --out eval/baseline/a53.json`.
5. ~~**Monday 10:00**~~: done 12-20. Copy the results back, make `eval/board_results.md`, and update every page
   that says "pending": `board/README.md` section 9 lists the commands and the pages
   (`eval/board_impl.md` is already committed).

## Needs the board

All done on 12-20 (table above): the install (`board/README.md` §1), the pipe-cleaner (§3), the
bring-up overlay (§5), the real kernel (§6) and the A53 baseline (§8). Optional: the PL clock check
and a rerun at 100 MHz (§6).
