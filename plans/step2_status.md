# Step 2 status: RTL systolic lane, and the board flow

As of Sun 12/20 (first written Thu 12/17, night). **Step 2 is done.** Each item of step 2 in `execution_plan.md` is
listed below, with what was done and how to rerun it. What needs the KV260, and how to do it, is in
`board/README.md`.

## Done (no board needed)

| Plan item | Where | Rerun | Result |
|---|---|---|---|
| Blackbox stub through csim, synthesis and XSI (Thu night) | `hls/bb_stub/` | `python hls/bb_stub/bb_build.py --lane stub` | **passes**, so the first cut-off is not triggered. Tell Siddh: the lane must be the `hls::task` body itself (see `hls/lane_rtl/README.md`) |
| Array into `rtl/`: WORD = 128, NUM_PE = 8, PASSES = 1; no multi-pass or window logic; a hit test on every token; source headers naming GenASM-N16 `ab84cfa` | `rtl/bitap_pkg.sv`, `bitap_pe.sv`, `bitap_array.sv` | | done |
| Array testbench, adapted from `tb_dc_array` and the scoreboard (credited): random bubbles; every (i, d) `R` and every hit word checked against `rdump.txt` | `verif/rtl/tb_bitap_array.sv`, `bitap_tb_pkg.sv` | `verif/rtl/run_all.sh` | passes step 1's `vectors/corner` (198 pairs, 12,787 tokens) and `vectors/rand1k` (63,620 tokens), 12-19; the interim sets before that |
| `rtl/bitap_lane.sv`: FIFO ports, `i` alongside, reads only while the output FIFO has room for everything in flight; tested with random backpressure | `rtl/bitap_lane.sv`, `verif/rtl/tb_bitap_lane.sv` | `verif/rtl/run_all.sh` | passes all 6 modes on step 1's corner and rand1k sets (12-19); fixed 11-cycle latency |
| Out-of-context implementation of one lane at 100, 200 and 250 MHz; LUT, FF and fmax | `eval/ooc/`, `eval/lane_ooc.md` | `eval/ooc/run_lane_ooc.sh` | 1,272 LUTs and 3,047 FFs; timing met at every target; 316 MHz from the 250 MHz run |
| Blackbox description of the real lane, ready for step 4 (Sat morning) | `hls/lane_rtl/`, `rtl/bitap_lane_rtl.v` | `python hls/bb_stub/bb_build.py --lane rtl --vec vectors/rand1k` | **passes** csim, synthesis and XSI, free-running and with stalls, on the 1k set |
| Board pipe-cleaner: the bitstream and the host code | `board/hist_mmqueue/` | `board/hist_mmqueue/build.sh` | bitstream built and 100 MHz met; **on the board: `BOARD HIST: PASS`** (12-20, `board/README.md` §4) |

## Needs the board (Srijan): done 12-20

1. The Kria Ubuntu image and Kria-PYNQ are installed: Ubuntu 22.04.4 LTS, PYNQ 3.0.1
   (`board/README.md` section 4).
2. `hist_mmqueue_host.py` ran on the board: `BOARD HIST: PASS`, all five histogram jobs correct,
   with job 4 refused as designed (`board/README.md` section 4).

## Step 1's inputs (resolved 12-19)

- **Vectors.** `verif/rtl/run_all.sh` now replays step 1's `vectors/corner` and `vectors/rand1k`
  and passes (`run_all: PASSED`, 12-19). The counts are in `rtl/README.md`, "Tests".
- **Interfaces.** `docs/interfaces.md` section 4 adopts the bit layouts, `d` = 0 when not found,
  and the `rdump.txt` and `tokens.hex` formats proposed in `rtl/README.md` as they stand.
  `rtl/bitap_pkg.sv` did not change.

## Step 2 "Done when" (Sat 12/19 noon)

- [x] the array testbench passes the corner set and the 1k set: step 1's sets, 12-19.
- [x] the lane passes its backpressure test.
- [x] the histogram jobs are correct on the board: `BOARD HIST: PASS`, 12-20 (`board/README.md` §4).
- [x] the out-of-context numbers are recorded (`eval/lane_ooc.md`).
