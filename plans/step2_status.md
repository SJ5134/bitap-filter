# Step 2 status: RTL systolic lane, and the board flow

As of Thu 12/17, night. Each item of step 2 in `execution_plan.md` is listed below, with what was
done and how to rerun it. What needs the KV260, and how to do it, is in `board/README.md`.

## Done (no board needed)

| Plan item | Where | Rerun | Result |
|---|---|---|---|
| Blackbox stub through csim, synthesis and XSI (Thu night) | `hls/bb_stub/` | `python hls/bb_stub/bb_build.py --lane stub` | **passes**, so the first cut-off is not triggered. Tell Siddh: the lane must be the `hls::task` body itself (see `hls/lane_rtl/README.md`) |
| Array into `rtl/`: WORD = 128, NUM_PE = 8, PASSES = 1; no multi-pass or window logic; a hit test on every token; source headers naming GenASM-N16 `ab84cfa` | `rtl/bitap_pkg.sv`, `bitap_pe.sv`, `bitap_array.sv` | | done |
| Array testbench, adapted from `tb_dc_array` and the scoreboard (credited): random bubbles; every (i, d) `R` and every hit word checked against `rdump.txt` | `verif/rtl/tb_bitap_array.sv`, `bitap_tb_pkg.sv` | `verif/rtl/run_all.sh` | passes the corner set and the 1k set (interim vectors) |
| `rtl/bitap_lane.sv`: FIFO ports, `i` alongside, reads only while the output FIFO has room for everything in flight; tested with random backpressure | `rtl/bitap_lane.sv`, `verif/rtl/tb_bitap_lane.sv` | `verif/rtl/run_all.sh` | passes all 6 modes; fixed 11-cycle latency |
| Out-of-context implementation of one lane at 100, 200 and 250 MHz; LUT, FF and fmax | `eval/ooc/`, `eval/lane_ooc.md` | `eval/ooc/run_lane_ooc.sh` | 1,272 LUTs and 3,047 FFs; timing met at every target; 316 MHz from the 250 MHz run |
| Blackbox description of the real lane, ready for step 4 (Sat morning) | `hls/lane_rtl/`, `rtl/bitap_lane_rtl.v` | `python hls/bb_stub/bb_build.py --lane rtl --vec build/vectors/rand1k` | **passes** csim, synthesis and XSI, free-running and with stalls, on the 1k set |
| Board pipe-cleaner: the bitstream and the host code | `board/hist_mmqueue/` | `board/hist_mmqueue/build.sh` | bitstream built and 100 MHz met; **not yet run on the board** |

## Needs the board (Srijan)

See `board/README.md`:
1. Install the Kria Ubuntu image and Kria-PYNQ (section 1).
2. Run `hist_mmqueue_host.py` on the board and record the result (sections 3 and 4). This is the
   remaining "Done when" item of step 2: "the histogram jobs are correct on the board".

## Waiting on step 1 (Siddh)

- **Vectors.** The testbenches read `tokens.hex` and `rdump.txt`. Until `vectors/<set>/` exist,
  `verif/rtl/gen_lane_vectors.py` writes interim sets from the initial plan's golden model into
  `build/vectors/`. `run_all.sh` switches to step 1's sets as soon as they appear. Rerun it then:
  that run is the one the "Done when" means.
- **Interfaces.** The proposed bit layouts, `d` = 0 when not found, and the exact `rdump.txt` text
  are in `rtl/README.md` ("For step 1"). They need to match `docs/interfaces.md` and
  `schema/bitap_schema.py`.

## Step 2 "Done when" (Sat 12/19 noon)

- [x] the array testbench passes the corner set and the 1k set. Done on interim vectors; rerun on
  step 1's sets when they land.
- [x] the lane passes its backpressure test.
- [ ] the histogram jobs are correct on the board. Needs the board: `board/README.md`.
- [x] the out-of-context numbers are recorded (`eval/lane_ooc.md`).
