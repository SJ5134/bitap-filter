# Board: the KV260

Everything in this directory runs on the KV260, or builds something that will. Building needs only
the ecs server (Vivado 2026.1); running needs the board, which Srijan has.

## What needs the board

| Step | Task | Needs | Status |
|---|---|---|---|
| 2 | Install the Kria Ubuntu image and Kria-PYNQ | the board, a microSD card, Ethernet (HDMI is optional: the USB-UART console and SSH are enough) | **done**: Ubuntu 22.04.4 LTS, PYNQ 3.0.1 (section 4) |
| 2 | Run the pipe-cleaner: the course's `hist_mmqueue` overlay, five histogram jobs checked against NumPy | the board, plus the overlay from section 2 | **PASS**, 12-20 (section 4) |
| 4 | Run the Bitap overlay with the bring-up kernel: corner and 10k sets, pairs/s | the board, plus the overlay from section 5 | **PASS**, 12-20 (section 7) |
| 4 | Run the Bitap overlay with step 3's kernel: correctness on the corner and 10k sets (100k if there is time), pairs/s for n ∈ {64, 128} and K ∈ {0, 7} with 100k-pair batches | the board, plus the overlay from section 6, built from the kernel with the RTL lane (`rtl_L4`) | **PASS** on corner, rand10k and rand100k; 3.90 M pairs/s at n = 64, 2.08 M at n = 128, 12-20 (section 6) |
| 4 | Run the A53 software baseline (Siddh's script, from the repo) | the board, a clone of the repo on it | **PASS**, 12-20 (section 8) |
| 4 | Copy the results back, make the tables, and update the documents | the ecs server | **done**, 12-20 (section 9) |

All runs took place on Sun 12/20 in the evening (the board's clock, in UTC, reads 12-21 01:47 to
01:49), before the board cut-off. Results: [eval/board_results.md](../eval/board_results.md), from
the JSON files in [eval/evidence/board/](../eval/evidence/board/); the A53 baseline in
[eval/baseline/a53.json](../eval/baseline/a53.json).

Everything else in steps 2 and 4 needs no board, and is done, including the RTL lane inside step 3's
kernel (`plans/step4_status.md`). Building the overlay in section 6 needs only the ecs server.

**Order and cut-offs** (`plans/execution_plan.md`): install (section 1), the pipe-cleaner
(section 3), the bring-up overlay (section 5, optional: it rehearses section 6), the real kernel
(section 6), the A53 baseline (section 8), then section 9. Board work stops at the board cut-off,
Sun 12/20 midnight. The board numbers and this page are due Mon 12/21 10:00, and the code freezes
at noon. Whatever has not run by the cut-off is recorded as missing, with the reason (section 9,
step 5).

## 1. Install (once; most of it runs unattended)

Follow the Kria-PYNQ README (github.com/Xilinx/Kria-PYNQ) for the Ubuntu release it supports on the
KV260. In outline:

1. Write the Kria Ubuntu image that the README names to a microSD card (32 GB or more), for
   example with balenaEtcher.
2. Boot the KV260 from it with Ethernet connected. Log in on the USB-UART console (115200 baud) or
   over SSH as `ubuntu`; the first login asks for a new password. Find the board's address with
   `ip addr`.
   - If the image does not boot, the SOM's boot firmware is probably older than the image needs.
     Update it as the Kria wiki describes for that Ubuntu release, then retry.
3. Install PYNQ. It takes about 30 minutes:
   ```bash
   git clone https://github.com/Xilinx/Kria-PYNQ.git
   cd Kria-PYNQ && sudo bash install.sh -b KV260
   ```
4. Check that it works. JupyterLab should answer at `http://<board-ip>:9090/lab` (the password
   given in the README, `xilinx` at the time of writing), and the README's example notebooks should
   run.

Record the image and Kria-PYNQ versions in section 4.

## 2. Build the pipe-cleaner overlay (ecs server, no board)

```bash
board/hist_mmqueue/build.sh            # ~2 min HLS + XSI, then ~20-30 min Vivado
```

The script works in `build/board/hist_mmqueue/` (needs `~/hwdesign` and its `.venv`; set
`HWDESIGN` or `WAVEFLOW_PY` to use other locations):
1. It copies the course demo `demos/histogram`, unchanged. Then it runs the demo's own build for
   the `mmqueue` design with `HIST_PART=xck26-sfvc784-2LV-c`: C synthesis of `hist_simple`, and the
   demo's XSI checks of `hist_mmqueue`, which must pass.
2. It exports the demo's five jobs for the board (`export_vectors.py`, using the demo's own golden).
3. It builds the block design and the bitstream (`bd_hist_mmqueue.tcl`):
   - the PS with the `kv260_som` preset, and `pl_clk0` at 100 MHz;
   - `hist_mmqueue` as a module reference;
   - `M_AXI_HPM0_FPD` (32-bit) → SmartConnect → `s_axi`, at **0xA000_0000**;
   - `m_axi_gmem0` → SmartConnect → `S_AXI_HP0_FPD`;
   - `m_axi_gmem1` → SmartConnect → `S_AXI_HP1_FPD`;
   - both kernel masters see DDR at its physical addresses from 0, so **a command's word offset is
     the physical address ÷ 4**.
4. It collects what the board needs in `build/board/hist_mmqueue/overlay/`: `hist_mmqueue.bit`,
   `hist_mmqueue.hwh`, `mem_in.bin`, `jobs.json`, `hist_mmqueue_host.py` and `hist_mmqueue.ipynb`.

Build of 2026-12-17: the demo's XSI checks pass for the K26-synthesized kernel (back to back and
isolated). Timing is met at 100 MHz (WNS +3.485 ns, WHS +0.011 ns), using 5,134 CLB LUTs, 6,556
CLB registers and 0.5 BRAM tile. The `.hwh` places `hist_mmqueue_0` at 0xA000_0000 (64 KB), and
`pl_clk0` at 99.999 MHz.

## 3. Run it on the board

Copy the overlay directory to the board (through your laptop if the ecs server cannot reach it):

```bash
scp -r build/board/hist_mmqueue/overlay ubuntu@<board-ip>:~/hist_mmqueue
```

Then either run the script as root, inside PYNQ's virtual environment:

```bash
ssh ubuntu@<board-ip>
sudo su
source /etc/profile.d/pynq_venv.sh
cd /home/ubuntu/hist_mmqueue && python3 hist_mmqueue_host.py
```

or copy the directory under `$PYNQ_JUPYTER_NOTEBOOKS` (`/home/root/jupyter_notebooks`) and run
`hist_mmqueue.ipynb` from JupyterLab.

What the script does (`hist_mmqueue_host.py`):
1. It loads the overlay and allocates one buffer holding the demo's memory image.
2. It flushes the buffer, then writes each job's command into `qcmd` as `[len | job_id, data_addr,
   n, cnt_addr, shift]`, with the addresses offset by the buffer's physical address ÷ 4.
3. It polls `qresp`'s occupancy at +0x1800 before every pop at +0x1000. A pop from an empty queue
   returns SLVERR, which the A53 takes as an external abort.
4. It invalidates the buffer and checks the results against NumPy on the board:
   - every count of the four accepted jobs;
   - the refused job's sentinel, still in its count block;
   - the untouched samples;
   - one response per job, with its status.

A pass ends with `BOARD HIST: PASS`, and the script's exit status is 0.

If it fails:

| Symptom | Likely cause |
|---|---|
| `Overlay(...)` fails | `.bit` and `.hwh` must share a basename and sit side by side; look at `dmesg` |
| timeout, no responses | the PL clock or reset. At idle, a read of `+0x0000` (qcmd room) should return 64 and `+0x1800` should return 0 |
| counts all zero, or stale | cache handling (the `flush` before, the `invalidate` after) or the word offset (physical address ÷ 4) |
| bus error or abort on a read | a pop from an empty `qresp`, or the wrong base address (expected `0xA000_0000`) |

## 4. Record

| | |
|---|---|
| Overlay build (server), 2026-12-17 | built; 100 MHz met (WNS +3.485 ns); 5,134 LUTs, 6,556 FFs, 0.5 BRAM; Vivado 2026.1, `kv260_som` 2.0 |
| Image and Kria-PYNQ versions | Ubuntu 22.04.4 LTS, Linux 5.15.0-1027-xilinx-zynqmp (aarch64); PYNQ 3.0.1, NumPy 1.26.4, gcc 11.4.0 |
| `hist_mmqueue_host.py` result | **BOARD HIST: PASS**, 12-20: 5 jobs, 5 responses in 0.50 ms; job 4 refused (status 1), as designed |
| Buffer physical address / word offset | `0x379b0000` / `0xde6c000`; queues at `0xa0000000` |
| Fixes needed | none |

Step 4's Bitap overlay (sections 5 and 6) reuses this block design, as `board/bitap/bd_bitap.tcl`,
with the Bitap kernel's memory-mapped top in place of `hist_mmqueue`, and the same host pattern:
queues, flush and invalidate, and word offsets. So a pass here also clears the Bitap overlay's
addressing and cache handling.

## 5. The Bitap overlay with the bring-up kernel (step 4)

The board path was built and tested before step 3's kernel existed, around a stand-in with the same
external interface (`board/bringup/README.md`). Running this overlay first on the board tests the
host code and the overlay's address map before the real kernel goes on. The same scripts build the
overlay with the real kernel (section 6).

**Build (ecs server, no board).**

```bash
board/bitap/build_overlay.sh                  # ~2 min XSI gate, then ~20-30 min Vivado
```

1. It runs an XSI gate: the kernel alone, and inside `rtl/bitap_mmqueue.v` with a host model on
   `s_axi`, on the corner set (`board/bitap/mm_build.py`).
2. It builds the block design and the bitstream (`board/bitap/bd_bitap.tcl`). This is step 2's
   block design with `bitap_mmqueue` in place of `hist_mmqueue`: the queues at **0xA000_0000**,
   `m_axi_gmem0` on `S_AXI_HP0_FPD`, `m_axi_gmem1` on `S_AXI_HP1_FPD`, and 100 MHz.
3. It writes `build/board/bitap/bitap_bringup/overlay/`, with:
   - `bitap.bit`, `bitap.hwh`;
   - `bitap_host.py`, `bitap_jobs.py`, `bitap_host.ipynb`;
   - `KERNEL`, which names the kernel inside;
   - `vectors/` with the corner, rand10k, rand100k and perf sets. Their expected results come from
     the golden model on the server.

Build of 2026-12-18:
- The XSI gate passes.
- Timing is met at 100 MHz (WNS +3.468 ns, WHS +0.010 ns).
- The whole design uses 13,524 CLB LUTs, 9,235 CLB registers and 0.5 BRAM tile; the bring-up kernel
  is 10,641 LUTs of that.
- The `.hwh` places `bitap_mmqueue_0` at 0xA000_0000 (64 KB).
- The overlay directory as built, with its own copies of the host code and its `vectors/`, passes
  `board/bitap/mock_board.py --overlay-dir build/board/bitap/bitap_bringup/overlay` on the corner,
  rand10k and perf sets.

**Run (board).**

```bash
scp -r build/board/bitap/bitap_bringup/overlay ubuntu@<board-ip>:~/bitap_bringup
ssh ubuntu@<board-ip>
sudo su
source /etc/profile.d/pynq_venv.sh
cd /home/ubuntu/bitap_bringup && python3 bitap_host.py        # corner, rand10k, perf
python3 bitap_host.py --set rand100k --json bitap_results_rand100k.json   # if there is time
```

Or run `bitap_host.ipynb` from JupyterLab after copying the directory under
`$PYNQ_JUPYTER_NOTEBOOKS`. `bitap_host.py` does the following:
1. It queues every batch of a set through `qcmd` as room allows, pops responses from `qresp`
   (after reading its occupancy), and checks every result word, the untouched pair region and
   refused batches' blocks, and one response per batch.
2. It times each perf batch (100k pairs) alone, three times, and keeps the median.
3. It writes `bitap_results.json` and ends with `BOARD BITAP: PASS` and exit status 0.

What to expect from the bring-up kernel: XSI measured about n + 24 cycles per pair, so about
1.1 M pairs/s at n = 64 and 0.66 M pairs/s at n = 128 at 100 MHz (`board/bringup/README.md`).
- If the board measures close to that, the host's timing method is sound.
- If it measures far below, the time is going to the host's polling or to the buffer handling, not
  to the kernel.

Measured on 12-20: 0.757 M pairs/s at n = 64 and 0.438 M at n = 128, two thirds of that. Step 3's
kernel shows the same ratio at every point, which points to the PL clock (about 66.7 MHz), not to
the host: section 6 has the analysis.

A failure on the board that the server can't show usually comes from addressing or caches,
exactly as for the pipe-cleaner (section 3's table). `board/bitap/mock_board.py` runs the same host
code against a simulated board on the server. Use it to tell a host bug from a hardware one.

**Record.** As in section 9: copy `bitap_results.json` (and `bitap_results_rand100k.json`, if it
ran) back to the repo, then run `python board/bitap/report.py results <files>`, which writes
`eval/board_results.md`.

## 6. The Bitap overlay with step 3's kernel

Step 3's kernel `bitap_kernel` passes XSI with both lanes, alone and inside `rtl/bitap_mmqueue.v`
(12-19; `plans/step4_status.md`, `hls/lane_rtl/README.md`). The plan chose the RTL systolic lane,
so the overlay is built from the four-lane RTL-lane kernel, `rtl_L4`.

**Build (ecs server, no board).**

```bash
# only if build/hls/rtl_L4/ is missing: the kernel, through csim, synthesis and XSI (~9 min)
python hls/bitap_build.py --sim vitis --lane rtl --lanes 4 --set corner --set rand10k \
    --xsi-set corner --xsi-set rand10k --xsi-set bj:perf_small
board/bitap/build_overlay.sh build/hls/rtl_L4/proj/sol/syn/verilog bitap_kernel   # XSI gate, then ~20-30 min Vivado
python board/bitap/report.py impl build/board/bitap/bitap_kernel                  # -> eval/board_impl.md
```

- **Behind the queues already:** `bitap_build.py`'s XSI step already runs `mm_build.py` (the
  kernel alone and inside `bitap_mmqueue.v`) on corner, rand10k and perf_small, and
  `build_overlay.sh` repeats that on corner as its gate.
- **The lane's files:** `bd_bitap.tcl` adds every `.v` and `.sv` file in the `syn/verilog`
  directory. That covers the four lane wrappers (`bitap_lane_rtl0..3.v`) and the lane's
  SystemVerilog, which Vitis copies there.
- **One output directory:** both kernels (HLS lane, `hls_L4`; RTL lane, `rtl_L4`) have the top
  `bitap_kernel`, so both overlays go to `build/board/bitap/bitap_kernel/`. Building the second
  overwrites the first.

Build of 2026-12-20 (`eval/board_impl.md`, from `report.py impl`):
- The XSI gate passes.
- Timing is met at 100 MHz (WNS +3.727 ns, WHS +0.010 ns).
- The whole design uses 26,899 CLB LUTs (23.0%), 31,777 CLB registers, 0.5 BRAM tile and 16 DSPs,
  within the 75% resource budget (README section 4). The kernel is 23,996 LUTs of that, the same
  as out of context (23,999).
- `KERNEL` in the overlay directory says `bitap_kernel`.
- The overlay directory as built passes
  `board/bitap/mock_board.py --overlay-dir build/board/bitap/bitap_kernel/overlay --set corner --set rand10k --set perf`
  (`BOARD BITAP: PASS`).

What to expect on the board: XSI gives 17.1 cycles per pair at n = 64 and 32.0 at n = 128, which
is 5.86 M and 3.12 M pairs/s at 100 MHz (`eval/timing_sim.md`). As in section 5, a board
measurement far below that points to the host's polling or buffer handling.

**On the board, 12-20** ([eval/board_results.md](../eval/board_results.md)):
- **Correctness:** `BOARD BITAP: PASS` on corner (35 batches, 118 pairs), rand10k (100 batches,
  10,000 pairs) and rand100k (100 batches, 100,000 pairs). Every result word, the untouched memory
  and one response per batch were checked.
- **Throughput:** 3.896 M pairs/s at n = 64 and 2.076 M at n = 128, the same for K = 0 and 7
  (100,000-pair batches, median of three runs).

These are two thirds of the XSI figures at 100 MHz. The ratio is the same at every point, and for
both kernels:

| Kernel | n | Board, ns per pair | XSI, cycles per pair | Board ÷ (XSI cycles at 100 MHz) | Board time in cycles at 66.67 MHz |
|---|---|---|---|---|---|
| step 3's (`rtl_L4`) | 64 | 256.7 | 17.1 | 1.50 | 17.1 |
| step 3's (`rtl_L4`) | 128 | 481.7 | 32.0 | 1.50 | 32.1 |
| bring-up | 64 | 1,321.7 | 88 | 1.50 | 88.1 |
| bring-up | 128 | 2,281.7 | 152 | 1.50 | 152.1 |

The memory side cannot cause a ratio that is the same for a memory-bound kernel (step 3's at
n = 64) and for compute-bound ones (step 3's at n = 128, the bring-up kernel). So the hardware ran
exactly the cycles XSI predicts, but at about 66.7 MHz instead of the 100 MHz in the overlay's
`.hwh` (`PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ` = 100). **This is an inference: the PL clock was not
read on the board.** To check it, and to rerun at 100 MHz, as root in PYNQ's environment:

```bash
python3 -c "from pynq import Overlay, Clocks; Overlay('/home/ubuntu/bitap_kernel/bitap.bit'); print(Clocks.fclk0_mhz)"
python3 -c "from pynq import Overlay, Clocks; Overlay('/home/ubuntu/bitap_kernel/bitap.bit'); Clocks.fclk0_mhz = 100; print(Clocks.fclk0_mhz)"
```

`bitap_host.py` loads the overlay itself, which may set the clock again. A rerun at 100 MHz needs
the clock set after that load.

**Run (board).** Copy `build/board/bitap/bitap_kernel/overlay` to the board and run it as in
section 5:

```bash
scp -r build/board/bitap/bitap_kernel/overlay ubuntu@<board-ip>:~/bitap_kernel
ssh ubuntu@<board-ip>
sudo su
source /etc/profile.d/pynq_venv.sh
cd /home/ubuntu/bitap_kernel && python3 bitap_host.py        # corner, rand10k, perf
python3 bitap_host.py --set rand100k --json bitap_results_rand100k.json   # if there is time
```

`cat KERNEL` in the overlay directory names the kernel inside. The rand100k run gets its own JSON,
because `bitap_host.py` writes `bitap_results.json` by default and a second run would overwrite
the first. Then record as in section 9.

## 7. Record (step 4)

| | |
|---|---|
| Bitap overlay, bring-up kernel, build of 2026-12-18 | built; 100 MHz met (WNS +3.468 ns); 13,524 LUTs, 9,235 FFs, 0.5 BRAM; passes the mock board |
| Bring-up overlay on the board (`bitap_host.py`), 12-20 | **PASS**: corner, rand10k; 0.757 M pairs/s at n = 64, 0.438 M at n = 128 (88.1 and 152.1 cycles per pair at 66.67 MHz; XSI: 88 and 152) |
| Step 3's kernel with the RTL lane (`rtl_L4`), server, 2026-12-19 | passes XSI alone and inside `bitap_mmqueue.v`; out of context 100 MHz met (WNS +2.571 ns), 23,999 LUTs, 28,616 FFs (`eval/kernel_ooc.md`) |
| Bitap overlay, step 3's kernel (`rtl_L4`), build of 2026-12-20 | built; 100 MHz met (WNS +3.727 ns); 26,899 LUTs, 31,777 FFs, 0.5 BRAM, 16 DSPs; passes the mock board (`eval/board_impl.md`) |
| Step 3's kernel on the board (`bitap_host.py`), 12-20 | **PASS**: corner, rand10k, rand100k; 3.896 M pairs/s at n = 64, 2.076 M at n = 128, for K = 0 and 7 (section 6: the PL clock appears to have run at 66.7 MHz) |
| A53 baseline (`eval/baseline/a53.json`), 12-20 | **BASELINE: PASS**: C on one A53 core, 0.314 M pairs/s (n = 64, K = 0) down to 0.056 M (n = 128, K = 7); the kernel on the board is 12× to 37× faster. edlib was not installed |

## 8. The A53 software baseline (board)

`eval/baseline/bitap_baseline.py` filters the same batches as section 6's throughput runs
(100,000 pairs per point; n ∈ {64, 128}, K ∈ {0, 7}, m = n) on one A53 core: the bit-parallel
algorithm in C (`eval/baseline/bitap_cpu.c`, compiled on the board with `-O3`), the NumPy batch
golden, and edlib if it is installed. It checks every result against the golden model. The x86
run on ecs04 is already committed (`eval/baseline/x86_ecs04.json`).

1. Get the repository onto the board. The script needs `board/bitap_jobs.py` and
   `eval/baseline/`, so clone the whole repository (or copy it with `scp -r` if the board has no
   internet):
   ```bash
   ssh ubuntu@<board-ip>
   git clone https://github.com/SJ5134/bitap-filter.git ~/bitap-filter
   ```
2. Check the tools. The C baseline needs `gcc`, and the script needs NumPy, which PYNQ's virtual
   environment has. edlib is optional: the script skips it if it is missing.
   ```bash
   gcc --version || sudo apt install -y build-essential
   source /etc/profile.d/pynq_venv.sh
   python3 -c "import numpy; print(numpy.__version__)"
   pip install edlib            # optional; if it fails to build, go on without it
   ```
3. Run it, first small, then at full size. Run nothing else heavy on the board at the same time,
   such as `bitap_host.py`'s perf timing: both are timing measurements.
   ```bash
   cd ~/bitap-filter
   python3 eval/baseline/bitap_baseline.py --pairs 2000 --out /tmp/a53_quick.json   # quick check
   python3 eval/baseline/bitap_baseline.py --pairs 100000 --out eval/baseline/a53.json
   ```
   A pass ends with `BASELINE: PASS -> eval/baseline/a53.json`. The full run takes much longer on
   the A53 than on the server, mostly in the NumPy method.
4. If `BASELINE: FAIL` appears, a method disagrees with the golden model. Keep the JSON (it names
   the failing points), and record it in section 7.

## 9. After the board runs: record and update the documents

Done on 12-20 for the runs in sections 4 to 8. The steps below stay as the procedure for any rerun,
such as one at 100 MHz (section 6).

On the ecs server, in the repository, on a new branch (`git switch -c step4-board-results`).

1. **Copy the results back.** Put the raw files beside the overlay reports already committed, so
   every board number has its source in the repository:
   ```bash
   scp ubuntu@<board-ip>:~/bitap_kernel/bitap_results.json   eval/evidence/board/bitap_kernel/bitap_results.json
   scp ubuntu@<board-ip>:~/bitap_kernel/bitap_results_rand100k.json eval/evidence/board/bitap_kernel/   # if it ran
   scp ubuntu@<board-ip>:~/bitap_bringup/bitap_results.json  eval/evidence/board/bitap_bringup/bitap_results.json   # if section 5 ran
   scp ubuntu@<board-ip>:~/bitap-filter/eval/baseline/a53.json eval/baseline/a53.json
   ```
   The pipe-cleaner writes no file: copy its printed result into section 4's table.
2. **Make the tables and plots.**
   ```bash
   python board/bitap/report.py results eval/evidence/board/bitap_kernel/bitap_results*.json \
       [eval/evidence/board/bitap_bringup/bitap_results.json]               # -> eval/board_results.md
   python eval/make_plots.py                                                # baseline.png gains the A53
   ```
3. **Update the documents.** Each number names `eval/board_results.md` or `eval/baseline/a53.json`
   as its source:
   - **This page:** the status table at the top; section 4's table (image and Kria-PYNQ versions,
     `hist_mmqueue_host.py` result, buffer address); section 7's rows (bring-up overlay, step 3's
     kernel and the A53 baseline on the board).
   - **`results.md`:**
     - the summary paragraph: the board's pairs/s;
     - section 3, Targets: the "On the board" row, with PASS or FAIL and the board's pairs/s
       against XSI's 5.86 M (n = 64) and 3.12 M (n = 128);
     - section 3, "Against a CPU": an A53 column and "Kernel ÷ A53";
     - section 4, the "Board" row;
     - section 5, Assumptions: "board pairs/s are pending";
     - section 6, Open Items: the "Board runs" row;
     - section 7, Run History: a row for the date.
   - **`README.md`:**
     - the status block;
     - section 5's "Board" row;
     - section 6.3: a row for the board's pairs/s;
     - section 6.4: "board pending" in the kernel throughput and correctness rows;
     - section 8: `eval/board_results.md`;
     - section 9, "Step 4".
   - **`plans/step4_status.md`:** runbook items 4 and 5, and "Needs the board".
   - **`plans/step2_status.md`:** the unchecked "Done when" box (the histogram jobs on the board).
4. **Check before committing.**
   - Every relative link in the changed pages points to a file in the commit.
   - `git status` shows nothing from `build/` or the overlay's `vectors/`. The board outputs to
     commit are the small JSON files from step 1, and `eval/board_results.md` and the plots from
     step 2.
   - `grep -n -i "pending\|to be filled in" README.md results.md board/README.md` lists only what
     really did not run.
5. **If something did not run** by the cut-off, or failed on the board, say so in the same places,
   with the reason and what was tried: section 7 here, `results.md`'s Targets row and Open Items,
   and the README's section 9. The plan's step 4 is done "with its numbers, or with a recorded
   reason it is missing".
6. Commit, push, and open the pull request before the Mon 12/21 10:00 deadline.
