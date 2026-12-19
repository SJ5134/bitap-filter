# Step 3 status: HLS kernel, verified in simulation

As of Sat 12/19, evening. Kernel top **`bitap_kernel`**, in `hls/kernel/`; build and checks in
`hls/bitap_build.py`. Its RTL will be in **`build/hls/<lane>_L<lanes>/proj/sol/syn/verilog/`**
(`hls_L4`, `rtl_L4`, `hls_L1`, `rtl_L1`).

## What is built

| Plan item | Where | Notes |
|---|---|---|
| Control and Response (parameter check, refused jobs) | `hls/kernel/bitap_job.h` | a refused or empty batch carries `num_pairs = 0`: no memory traffic, one response |
| Pair Dispatcher and Result Collector (pair order across L lanes) | `hls/kernel/bitap_job.h` | pair p to lane p mod L; the Collector reads lanes in the same order |
| Mask Generator and Step Sequencer (one token per cycle) | `hls/kernel/bitap_lane_tasks.h` | one 256-bit shifter for all four masks; the sequencer loops over all of a lane's pairs in a batch, so it keeps one token per cycle across pair boundaries |
| Match Tracker (golden rule + level-m rule) | `hls/kernel/bitap_lane_tasks.h` | |
| The HLS lane, same ports as the RTL lane | `hls/kernel/bitap_lane_hls.cpp` | `void bitap_lane_hls(hls::stream<ap_uint<147>>&, hls::stream<ap_uint<12>>&)`, the `hls::task` body itself; all 8 levels in one cycle (option (a)) |
| `LANE_RTL` switch | `hls/kernel/bitap_kernel.cpp`, `hls/run.tcl` | swaps the function each lane task runs to `bitap_lane_rtl` and adds `hls/lane_rtl/bitap_lane_rtl.json` as a blackbox. Exactly the form `hls/lane_rtl/README.md` asks for |
| L lanes | `BITAP_L` (1..4, default 4) | |
| Movers | Waveflow's framed movers, as in `hist_pipeline` | the descriptor rides in front of the data, so batches overlap |
| XSI testbench | `board/bitap/tb_xsi_bitap_kernel.cpp` and `tb_xsi_bitap_mmqueue.cpp`, through `mm_build.py` | Srijan's, already adapted from the course's XSI testbenches, and generic in the top name; reused unchanged |
| Timing from XSI | `hls/timing_sim.py` → `eval/timing_sim.md` | ready; needs the XSI runs |

## Verified here (no Vitis: g++ with `hls/host_sim/`)

`hls/host_sim/` compiles the kernel and its testbench with g++, the open-source `ap_int` headers and
Waveflow's generated headers. Each `hls::task` is a thread that fires its body forever, and every
FIFO blocks its writer at its declared depth, so a depth that deadlocks the network deadlocks here.
A testbench read that waits 60 s aborts. This is not Vitis csim, and says nothing about synthesis.

| Run | Result |
|---|---|
| lanecheck, HLS lane and RTL lane's C model: corner, rand1k, rand10k | every token, hit word and result bit-identical to step 1's files |
| csim, `hls_L1`, `hls_L4`, `rtl_L1`, `rtl_L4` (rtl = the RTL lane's C model): corner (81 batches), rand1k, rand10k (500 batches), `bj:corner` (35), `bj:perf_small` (4 × 2,000 pairs) | **pass**, every variant, every set: every result word, untouched pair region and refused result blocks, one response per batch. All commands queued at once |
| Injected bugs: ties to the larger i; one response dropped; a pair dealt to the wrong lane | each caught (wrong results; timeout; deadlock) |

## Still to do (needs Vitis/Vivado on the ecs server)

```bash
python hls/bitap_build.py --lanes 1 --through verify_csim          # Vitis csim, one lane (Sat noon item)
python hls/bitap_build.py --lanes 4 --set corner --set rand10k --xsi-set corner --xsi-set rand10k --xsi-set bj:perf_small
python hls/bitap_build.py --lane rtl --lanes 4 --set corner --set rand10k --xsi-set corner --xsi-set rand10k --xsi-set bj:perf_small
python hls/timing_sim.py hls_L4 rtl_L4                               # eval/timing_sim.md
```

1. Vitis csim (one lane, then four): **passes** (12-19, ecs04, 4 lanes, corner and rand10k).
   Synthesis first stopped at HLS 214-389 ("hls::task should be launched only in dataflow region"):
   the top built arrays of `hls::stream`. Every per-lane FIFO is now a separately named variable,
   expanded for lanes 0..L-1 by `LANES(X)`, as `hist_pipeline` declares its FIFOs.
2. Synthesis: check every loop reaches II = 1 (`WORDS`, `PAIRS`, `STEPS`, `TOKENS`, `HITS`,
   `RESULTS`); the HLS lane's `TOKENS` is the long path (8 levels in a cycle).
3. XSI on corner and rand10k (the plan's 10k), refused jobs and queued jobs come with the sets;
   then `eval/timing_sim.md`.
4. Known cost: the HLS lane fires once per pair, so it adds a few cycles of loop entry per pair. The
   RTL lane is free-running and does not.
