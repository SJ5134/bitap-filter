# Board: the KV260

Everything in this directory runs on the KV260, or builds something that will. Building needs only
the ecs server (Vivado 2026.1); running needs the board, which Srijan has.

## What needs the board

| Step | Task | Needs | Status |
|---|---|---|---|
| 2 | Install the Kria Ubuntu image and Kria-PYNQ | the board, a microSD card, Ethernet | **to do** (section 1) |
| 2 | Run the pipe-cleaner: the course's `hist_mmqueue` overlay, five histogram jobs checked against NumPy | the board, plus the overlay from section 2 | **to do** (section 3); the overlay is built |
| 4 | Run the Bitap kernel overlay: correctness on the corner and 10k sets, pairs/s for n ∈ {64, 128} and K ∈ {0, 7} | the board, plus the step 4 bitstream | later |
| 4 | Run the A53 software baseline (Siddh's script, from the repo) | the board | later |

The rest of step 2 needs no board, and it is done:
- the blackbox stub (`hls/bb_stub/`);
- the array, the lane and their tests (`rtl/`, `verif/rtl/`);
- the out-of-context numbers (`eval/lane_ooc.md`);
- the blackbox description of the real lane (`hls/lane_rtl/`);
- the pipe-cleaner bitstream itself.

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
| Image and Kria-PYNQ versions | to be filled in on the board |
| `hist_mmqueue_host.py` result | to be filled in on the board |
| Buffer physical address / word offset | to be filled in on the board |
| Fixes needed | to be filled in |

Once this passes, step 4's Bitap overlay reuses `bd_hist_mmqueue.tcl` with the Bitap kernel's
memory-mapped top in place of `hist_mmqueue`, and the same host pattern: queues, flush and
invalidate, and word offsets.
