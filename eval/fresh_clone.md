# Fresh-clone check

The execution plan's last check before the `v1.0` tag (step 5): from a fresh clone, rerun everything
the README lists, and fix what breaks.

**When and how.** Sun 12/20, 21:29 to 22:04 (US Eastern), on ecs04.
- **Clone:** `git clone https://github.com/SJ5134/bitap-filter.git` at `f6c08df` (main after PR #9),
  into an empty directory on the server's local disk.
- **Environment:** README section 7's: the course `hwdesign` environment's Python first on `PATH`,
  `WAVEFLOW_VITIS_PATH=/eda/xilinx/2026.1/Vitis`, Vitis and Vivado 2026.1. pytest and edlib were
  installed for `pytest model/` (problem 1 below).
- **Commands:** every row of README section 7's table, as written, except the KV260 row, which needs
  the board. Its results (`eval/board_results.md`) come from the board runs of 12/20.
- **Order:** the golden model and vectors first, because they rewrite `vectors/`. Then six
  independent jobs in parallel, each running its rows in the README's order.

## Every row

| README section 7 row | Command | Result | Time |
|---|---|---|---|
| Golden model, edlib check | `pytest model/` (as `python -m pytest model/`) | **7 passed** | 13 s |
| Vectors | `python model/gen_vectors.py` | corner, rand1k, rand10k, rand100k written; the committed `vectors/corner` and `vectors/rand1k` **identical** (`git status` clean) | 30 s |
| RTL regression | `verif/rtl/run_all.sh` | **`run_all: PASSED`** (array and lane, corner and rand1k) | 76 s |
| One RTL test | `verif/rtl/run_xsim.sh lane vectors/corner` | **PASSED** | 16 s |
| Lane out of context | `eval/ooc/run_lane_ooc.sh` | 100/200/250 MHz met; `eval/lane_ooc.md` **identical** | 3 min |
| Blackbox flow, stub | `python hls/bb_stub/bb_build.py --lane stub` | **csim, synth and XSI passed** | 65 s |
| Blackbox flow, real lane | `python hls/bb_stub/bb_build.py --lane rtl --vec vectors/rand1k` | **csim, synth and XSI passed** | 75 s |
| Bring-up kernel | `python board/bringup/bringup_build.py --set rand1k --set perf_small` | **`bringup_build: PASSED`**; perf_small 960,251 cycles, as in the README | 4 min |
| HLS kernel, HLS lane | `python hls/bitap_build.py --sim vitis --lanes 4 --set corner --set rand10k --xsi-set corner --xsi-set rand10k --xsi-set bj:perf_small` | **`bitap_build: PASSED (hls_L4)`**; synthesis estimate 103,710 LUTs, as committed | 9 min |
| HLS kernel, RTL lane | the same command with `--lane rtl` | **`bitap_build: PASSED (rtl_L4)`**; estimate 78,598 LUTs, as committed | 8 min |
| XSI timing and latency | `python hls/timing_sim.py hls_L4 rtl_L4` | `eval/timing_sim.md` **identical** | 0 s |
| Both kernels out of context | `eval/ooc/run_kernel_ooc.sh hls_L4 rtl_L4` | WNS +2.332 / +2.571 ns; `eval/kernel_ooc.md` **identical** | 9 min |
| Software baseline (x86) | `python3 eval/baseline/bitap_baseline.py --pairs 100000` | **`BASELINE: PASS`**; C within 2% of `x86_ecs04.json` (1.646 M against 1.648 M pairs/s at n = 64, K = 0): a timing, so not exact | 28 s |
| HLS lane alone | `python eval/ooc/hls_lane_ooc.py` | `eval/lane_compare.md` **identical** | 4 min |
| Plots | `python eval/make_plots.py` | `baseline.png` **identical**; the other three pixel-identical (another matplotlib encodes them differently) | |
| Evidence | `python eval/collect_evidence.py` | the same numbers; the copied reports differ only in their headers (run date, file paths) | |
| Kernel inside the memory-mapped top | `python board/bitap/mm_build.py --verilog build/hls/rtl_L4/proj/sol/syn/verilog --top bitap_kernel --set corner` | **`mm_build: PASSED`** | 58 s |
| Host code against a simulated board | `python board/bitap/mock_board.py` | **`BOARD BITAP: PASS`** | 2 s |
| Overlay, bring-up kernel | `board/bitap/build_overlay.sh` | XSI gate passes; WNS +3.468 ns, as recorded | 11 min |
| Overlay, RTL-lane kernel | `board/bitap/build_overlay.sh build/hls/rtl_L4/proj/sol/syn/verilog bitap_kernel` | XSI gate passes; WNS +3.727 ns; `eval/board_impl.md` **identical**; the overlay directory passes `mock_board.py` on corner, rand10k and perf | 16 min |
| Board tables | `python board/bitap/report.py results eval/evidence/board/...` | `eval/board_results.md` **identical** | |
| Pipe-cleaner overlay (`board/README.md` §2) | `board/hist_mmqueue/build.sh` | the demo's 6 XSI checks pass; WNS +3.485 ns, as recorded | 9 min |
| On the KV260 | `board/README.md` §5–9 | not rerun: needs the board | |

**Result: every row passes, and every committed table it regenerates is identical**:
- the vectors;
- `eval/lane_ooc.md`, `eval/kernel_ooc.md`, `eval/lane_compare.md` and `eval/timing_sim.md`;
- `eval/board_impl.md` and `eval/board_results.md`;
- the plots.

The only numbers that differ are the x86 baseline's timings, which are measurements of a shared
server.

## What broke, and the fixes (in the same commit as this page)

1. **`pytest model/` needs pytest and edlib**, and the course environment has neither (it has no
   `pip` either). README section 7 said nothing about it. It now gives the command:
   `uv pip install --python ~/hwdesign/.venv/bin/python pytest edlib`.
2. **The software-baseline row wrote a second x86 JSON.** Without `--out`,
   `bitap_baseline.py` writes `eval/baseline/baseline_x86_64_<host>.json` beside the committed
   `x86_ecs04.json`, and `eval/make_plots.py` then plots the Xeon twice. The row now passes
   `--out eval/baseline/x86_ecs04.json`.
3. **`eval/collect_evidence.py` copied the overlay's XSI gate** (`build/mm/bitap_kernel/corner/`)
   as `eval/evidence/xsi/corner.json`, a file nothing cites. It now copies only the kernel
   variants' runs (`<variant>-<set>`).

Nothing in the design or the verification failed.
