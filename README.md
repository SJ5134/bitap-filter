# Bitap edit-distance filter IP for DNA read pairs

ECE-GY 6463 project (Siddh Javeri, Srijan Gupta). The IP is a pre-alignment filter for DNA read
mapping. For each (read, reference window) pair it finds the smallest number of edits that match
the whole read against some substring of the window, capped at a threshold K. Pairs with more
than K edits are rejected before the expensive alignment step. The target is the KV260 (K26 SOM,
`xck26-sfvc784-2LV-c`) with Vitis and Vivado 2026.1.

**Status, Sun 2026-12-20.** The work follows a five-step plan
([plans/execution_plan.md](plans/execution_plan.md)).
- **Done:**
  - the golden model with its edlib test, the vector sets, the message schema and
    `docs/interfaces.md` (step 1, [plans/step1_status.md](plans/step1_status.md));
  - the RTL systolic lane, verified in xsim on step 1's vectors and implemented on the K26
    (step 2, [plans/step2_status.md](plans/step2_status.md));
  - the RTL lane proven as a Vitis HLS blackbox under csim, synthesis and XSI;
  - the four-lane HLS kernel `bitap_kernel` with the HLS lane and the `LANE_RTL` switch, through
    Vitis csim, synthesis and XSI on the corner set and 10k pairs: 17.1 cycles per pair at
    n = 64 and 32.0 at n = 128 (step 3, [plans/step3_status.md](plans/step3_status.md));
  - the same kernel with the **RTL lane** in all four lanes (`LANE_RTL`), through the same csim,
    synthesis and XSI, at the same cycles per pair (step 4,
    [plans/step4_status.md](plans/step4_status.md));
  - both kernels implemented out of context on the K26 at 100 MHz: 23,999 LUTs (20.5%) with the
    RTL lane, 29,587 (25.3%) with the HLS lane ([eval/kernel_ooc.md](eval/kernel_ooc.md));
  - the whole board path built and checked in simulation: memory-mapped top, block design and
    host code (step 4);
  - **the KV260 bitstream with the real kernel** (`rtl_L4`): 100 MHz met (WNS +3.727 ns), 26,899
    LUTs (23.0% of the K26), within the 75% resource budget; its overlay directory passes the
    simulated board ([eval/board_impl.md](eval/board_impl.md), step 4);
  - the lane comparison: both lanes alone at 100, 200 and 250 MHz, and inside the kernel
    ([eval/lane_compare.md](eval/lane_compare.md), step 5);
  - the x86 software baseline, latency per batch, and the stage-by-stage time budget
    ([results.md](results.md), section 3);
  - **the kernel on the KV260** (12-20): correct on corner, 10k and 100k random pairs; 3.90 M
    pairs/s at n = 64 and 2.08 M at n = 128, which is the simulated cycles per pair at an apparent
    66.7 MHz PL clock. The A53 baseline ran on the same board: the kernel is 12× to 37× faster
    ([eval/board_results.md](eval/board_results.md), [results.md](results.md#on-the-board), step 4);
  - [results.md](results.md): the graded summary (interface, design, targets with PASS/FAIL,
    verification, assumptions, open items, run history), with plots in `eval/plots/` and the
    reports behind it in `eval/evidence/` (step 5);
  - the fresh-clone check: every row of section 7 except the KV260 one, rerun from a fresh clone;
    all pass, and every committed table they regenerate is identical
    ([eval/fresh_clone.md](eval/fresh_clone.md), step 5).
- **Not yet done:**
  - reading the board's PL clock, and a rerun at 100 MHz if it was 66.7 MHz (optional; needs the
    board; [board/README.md](board/README.md) §6);
  - the `v1.0` tag (Monday).

Each section below says which parts are built and which are still planned.

**Read first:**
1. [results.md](results.md): the results, each with the file it comes from.
2. This page.
3. [plans/initial_plan.md](plans/initial_plan.md): the IP definition, the full architecture and
   the interface tables.
4. [docs/interfaces.md](docs/interfaces.md): every interface and message, as agreed.
5. [rtl/README.md](rtl/README.md) and [hls/lane_rtl/README.md](hls/lane_rtl/README.md): the RTL
   lane, and how it enters the kernel.

## Contents

1. [What the IP computes](#1-what-the-ip-computes)
2. [Interfaces](#2-interfaces)
3. [Design](#3-design)
4. [Goals](#4-goals)
5. [Verification](#5-verification)
6. [Results and comparison with the goals](#6-results-and-comparison-with-the-goals)
7. [Reproducing the results](#7-reproducing-the-results)
8. [Repository map](#8-repository-map)
9. [Open items](#9-open-items)
10. [Credits](#10-credits)

## 1. What the IP computes

For a read of `m` bases and a reference window of `n` bases (`1 ≤ m, n ≤ 128`) and a threshold
`0 ≤ K ≤ 7`, the IP returns:
- `dist`: the minimum number of substitutions, insertions and deletions needed to match the whole
  read against any substring of the window, or `K+1` if no match has `K` edits or fewer;
- `pass` = (`dist ≤ K`);
- `start`: the leftmost window index where a best match starts.

This is edlib's infix (`HW`) edit distance with the leftmost start. The algorithm is Bitap
(Wu-Manber), a bit-parallel method. It keeps one `m`-bit state vector `R[d]` per edit count
`d = 0..K` and updates every vector once per reference base, using only shifts, AND and OR. The
reference window is scanned from `i = n-1` down to `0`:

```
R[0] = (oldR[0] << 1) | PM[ref[i]]
R[d] = oldR[d-1] & (oldR[d-1] << 1) & (R[d-1] << 1) & ((oldR[d] << 1) | PM[ref[i]])    d ≥ 1
```

`PM[c]` has bit `m-1-j` cleared where `read[j] == c`. Base `i` has a hit at level `d` when bit
`m-1` of `R[d]` is 0. The answer is the smallest such `d`, with ties going to the smaller `i`.

- **Golden model:** [model/bitap_golden.py](model/bitap_golden.py), the initial plan's function
  unchanged. [model/test_bitap.py](model/test_bitap.py) checks it against edlib (infix mode,
  leftmost start) on 30,000 random pairs (`pytest model/`). The interim vector generator
  [verif/rtl/gen_lane_vectors.py](verif/rtl/gen_lane_vectors.py) and the NumPy batch golden in
  [board/bitap_jobs.py](board/bitap_jobs.py) are both checked against it.
- **Why it suits hardware:**
  - each bit of `R[d]` depends on five bits, so it costs one 6-input LUT, and a 128-bit update
    finishes in one cycle;
  - the levels `d` can be skewed into a systolic wavefront;
  - every pair is independent, so lanes replicate freely;
  - each pair takes exactly `n` steps, with no branches that depend on the data.

## 2. Interfaces

### 2.1 Kernel to system

The kernel is free-running (`ap_ctrl_none`) and follows the course's command-response pattern
for shared memory. The data stays in DDR. Only short messages travel on the streams.

| Port | Type | Carries | In the code |
|---|---|---|---|
| `s_cmd` | AXI4-Stream, 32-bit | one `BitapCmd` per batch | [bitap_kernel.cpp:61](hls/kernel/bitap_kernel.cpp#L61) |
| `m_axi_gmem0` | AXI4 master, bursts, `offset=off` | reads the batch's 64-byte pair records | [bitap_kernel.cpp:62](hls/kernel/bitap_kernel.cpp#L62) |
| `m_axi_gmem1` | AXI4 master, bursts, `offset=off` | writes one 32-bit result word per pair | [bitap_kernel.cpp:64](hls/kernel/bitap_kernel.cpp#L64) |
| `s_done` | AXI4-Stream, 32-bit | one `BitapResp` per batch, sent after memory has acknowledged the batch's last result word | [bitap_kernel.cpp:66](hls/kernel/bitap_kernel.cpp#L66) |
| control | `ap_ctrl_none` | none: the kernel waits on `s_cmd`, and several commands can be queued | [bitap_kernel.cpp:67](hls/kernel/bitap_kernel.cpp#L67) |

The bring-up kernel (section 3.4) has the same ports, so the board files take either kernel.

**On the board**, [rtl/bitap_mmqueue.v](rtl/bitap_mmqueue.v) wraps the kernel. It puts Waveflow's
memory-mapped queues in front of `s_cmd` and `s_done` (adapted from the course's
`hist_mmqueue.v`), at base address `0xA000_0000` on `M_AXI_HPM0_FPD`:

| Offset | Access | Meaning |
|---|---|---|
| `0x0000` | write | `qcmd`: a packet `[len, words…]`. The words go onto `s_cmd`; a `BitapCmd` is 5 words |
| `0x0000` | read | free room in `qcmd` |
| `0x0800` | write | `qcmd` interrupt threshold |
| `0x1000` | read | `qresp`: pops one response word (2 per batch). Popping it empty returns SLVERR |
| `0x1800` | read / write | `qresp` occupancy / interrupt threshold. The host reads it before every pop |

`m_axi_gmem0` and `m_axi_gmem1` go to `S_AXI_HP0_FPD` and `S_AXI_HP1_FPD`
([board/bitap/bd_bitap.tcl](board/bitap/bd_bitap.tcl)). Addresses are 32-bit word offsets, so a
command's word offset is the physical address ÷ 4.

### 2.2 Messages

These are declared as Waveflow schemas in [schema/bitap_schema.py](schema/bitap_schema.py) (step 1),
which generates the kernel's C++ headers, and agreed in [docs/interfaces.md](docs/interfaces.md).
The board files keep their own copies:
[board/bringup/bitap_schema_bringup.py](board/bringup/bitap_schema_bringup.py) and, without
Waveflow, [board/bitap_jobs.py](board/bitap_jobs.py). [hls/bitap_build.py](hls/bitap_build.py)
(`gen_include`), `pytest model/` and [bringup_build.py](board/bringup/bringup_build.py) check that
they all serialize to the same words.

| Message | Fields (bits) | On the wire |
|---|---|---|
| `BitapCmd` | `job_id` 32, `pair_addr` 32, `res_addr` 32, `num_pairs` 32, `m` 8, `n` 8, `K` 4 | 5 words: `job_id`, `pair_addr`, `res_addr`, `num_pairs`, `m \| n<<8 \| K<<16` |
| `BitapResp` | `job_id` 32, `status` 1 (`OK` = 0, `BAD_PARAMS` = 1) | 2 words |
| Pair record (DDR) | 16 words: words 0–7 the read, 8–15 the reference, 2 bits per base (`A=00 C=01 G=10 T=11`); base `j` in word `j>>4`, bits `[2(j&15)+1 : 2(j&15)]` | 64 bytes per pair |
| Result word (DDR) | `dist` [3:0], `pass` [4], `start` [14:8] (0 unless `pass`) | 1 word per pair, in pair order |

A batch is refused with `BAD_PARAMS` if `m` or `n` is outside 1..128 or `K > 7`. A refused batch
reads and writes no memory, but still gets exactly one response
([bitap_bringup.cpp:99-131](board/bringup/bitap_bringup.cpp#L99-L131)).

### 2.3 Inside the kernel

The full table of task-to-task FIFOs and their messages (`BitapDesc`, `LaneHdr`, the mask table,
memory commands) is in
[initial_plan.md, "Interfaces"](plans/initial_plan.md#interfaces). The lane's two ports were
widened in [execution_plan.md, "Interfaces"](plans/execution_plan.md#interfaces), and both lane
implementations share them. The layouts are fixed in
[rtl/bitap_pkg.sv:14-26](rtl/bitap_pkg.sv#L14-L26):

| Stream | Width | Layout |
|---|---|---|
| Step token (sequencer → lane) | 147 | `pm` [127:0], `i` [134:128], `first` [135], `last` [136], `msb` = m−1 [143:137], `dmax` = min(K, m−1) [146:144] |
| Hit word (lane → tracker) | 12 | `i` [6:0], `found` [7], `d` [10:8] (0 when not found), `last` [11] |

- **Protocol:** both ports are Vitis HLS FIFOs (`hls::stream<ap_uint<147>>` and
  `hls::stream<ap_uint<12>>`). Each token gives exactly one hit word, in order, at one token per
  cycle, after a fixed latency of at most 12 cycles.
- **The tracker's rule:** the Match Tracker turns a hit word into
  `d_i = found ? d : (K ≥ m ? m : K+1)`. This is the level-m rule: level `m` always hits, so the
  lane only computes levels `0..min(K, m−1)`.

## 3. Design

### 3.1 Architecture (the kernel, step 3: [hls/kernel/](hls/kernel/))

The kernel is a chain of concurrent `hls::task`s joined by FIFOs: load → compute → store
([initial_plan.md, "IP Architecture"](plans/initial_plan.md#ip-architecture)). The four tasks per
lane are replicated `L = 4` times.

```mermaid
flowchart LR
  CMD([s_cmd]) --> CTL[Control]
  CTL -- "read cmd + BitapDesc" --> RD[Read mover<br/>m_axi gmem0]
  RD -- "BitapDesc + record words" --> DSP[Pair Dispatcher]
  subgraph LANES["× L = 4 lanes, pair p to lane p mod L"]
    MG[Mask Generator] -- "LaneHdr + PM table 4×128" --> SS[Step Sequencer]
    SS -- "LaneHdr" --> MT
    SS -- "step token 147 b" --> LN[Lane: 8-PE systolic RTL<br/>or one-cycle HLS]
    LN -- "hit word 12 b" --> MT[Match Tracker]
  end
  DSP -- "LaneHdr + read" --> MG
  DSP -- "ref" --> SS
  DSP -- "BitapDesc" --> COL[Result Collector]
  MT -- "result word" --> COL
  COL -- "write cmd + BitapDesc + results" --> WR[Write mover<br/>m_axi gmem1]
  WR -- "BitapDesc after last ack" --> RSP[Response]
  RSP --> DONE([s_done])
```

| Task | Role | Rate |
|---|---|---|
| Control | checks `m`, `n`, `K`; issues the read command; frames a job descriptor | once per batch |
| Read / write mover | Waveflow's framed movers: AXI4 bursts on `gmem0` / `gmem1` | one word per cycle |
| Pair Dispatcher | assembles a 16-word record into a 256-bit read and a 256-bit reference; deals pairs round-robin to the lanes | 16 cycles per pair (32-bit bus) |
| Mask Generator | the four 128-bit `PM` masks of a read | once per pair |
| Step Sequencer | one token per reference base, `i = n-1..0` | 1 token per cycle |
| Lane | the Bitap recurrence for all levels; one hit word per token | 1 token per cycle |
| Match Tracker | smallest `d`, ties to smaller `i`; one result word per pair | 1 hit per cycle |
| Result Collector | takes results from the lanes in dispatch order, so no reorder buffer is needed | 1 word per cycle |
| Response | `BitapResp` once the write mover confirms the last write | once per batch |

**Why this split:**
- **Load, compute and store are separate tasks.** Reading batch `b+1`, filtering batch `b` and
  writing batch `b−1` overlap, so the slowest stage sets the throughput.
- **The compute stages are split by rate.** Mask generation runs once per pair, the sequencer and
  lane once per base, and the tracker reduces once per pair. Each stage pipelines at its own
  natural rate, and the mask of pair `p+1` is built while pair `p` streams through the lane.
- **Lanes replicate across pairs.** A lane needs `n` cycles per pair, but the 32-bit read mover
  delivers a pair every 16 cycles. Four lanes balance compute and memory at `n = 64`
  (section 4).
- **Each task matches one piece of the golden model**, so each can be tested alone against
  vectors dumped from the model.

### 3.2 The lane: two implementations

The plan compares two designs for the lane
([initial_plan.md, "Alternatives considered"](plans/initial_plan.md#alternatives-considered)).
A compile-time switch, `LANE_RTL`, selects one:

| | (a) HLS one-cycle lane | (c) RTL systolic lane (chosen) |
|---|---|---|
| Structure | all `K+1` levels in one cycle per base: `R[d]` waits on `R[d−1]` in the same cycle | 8 PEs in a chain. PE `d` computes level `d`, one cycle behind PE `d−1`, and forwards `R[d]` and `oldR[d]` to PE `d+1` through registers |
| Critical path | about `K+1` LUT levels in one cycle; at tighter clocks Vitis pipelines it deeper (2 cycles at 100 MHz, 4 at 250 MHz) and keeps II = 1 | one LUT level per PE |
| Throughput | 1 base per cycle: `TOKENS` reaches II = 1, and the kernel closes 100 MHz (section 6.2) | 1 base per cycle for any `K` |
| Code | `TOKENS` loop in [bitap_lane_hls.cpp:19-61](hls/kernel/bitap_lane_hls.cpp#L19-L61) | [bitap_pe.sv:89-96](rtl/bitap_pe.sv#L89-L96) (the recurrence), [bitap_array.sv](rtl/bitap_array.sv), [bitap_lane.sv](rtl/bitap_lane.sv) |
| Alone, out of context, best run (section 6.1) | 323.9 MHz; 2,436 LUTs, 1,577 registers | 315.8 MHz; 1,272 LUTs, 3,047 registers |
| In the kernel | `hls_L4`: 4 lanes, through csim, synthesis and XSI; 2,755 LUTs per lane with its input FIFO | `rtl_L4`: 4 lanes, through csim, synthesis and XSI (step 4); 1,356 LUTs per lane |

The RTL lane comes from the GenASM-N16 systolic array (commit `ab84cfa`), cut down to 128-bit
vectors, 8 PEs and a single pass, with a hit test on every token
([rtl/README.md](rtl/README.md)). [bitap_lane.sv](rtl/bitap_lane.sv) adds HLS FIFO ports and a
16-entry output FIFO. The array never stalls, so the lane reads a token only while the FIFO has
room for every token in flight
([bitap_lane.sv:63-67](rtl/bitap_lane.sv#L63-L67)). The lane enters the kernel as a Vitis HLS RTL
blackbox: [hls/lane_rtl/bitap_lane_rtl.json](hls/lane_rtl/bitap_lane_rtl.json), with
latency 11 and II 1. [hls/lane_rtl/README.md](hls/lane_rtl/README.md) records the rules the
blackbox must follow. Two of them shape the kernel:
- **The blackbox must be the `hls::task` body itself**, because Vitis 2026.1 refuses it when a task
  function calls it. So both lanes have the same two-stream signature, and `LANE_RTL` changes the
  function each lane task runs ([bitap_kernel.cpp:34-38](hls/kernel/bitap_kernel.cpp#L34-L38),
  [line 54](hls/kernel/bitap_kernel.cpp#L54)).
- **Each lane needs its own blackbox**, `bitap_lane_rtl0..3`. Vitis clones a function that
  several tasks run, and C synthesis segfaults on a cloned blackbox. `hls/bitap_build.py` writes
  the four copies from the one description
  ([gen_lane_copies](hls/bitap_build.py)), and [hls/run.tcl](hls/run.tcl) adds one per lane.

### 3.3 Inside each task: pipelining, unrolling, partitioning

The kernel top is a task region. Each `hls::task` is a process, and each FIFO is an `hls::stream`
with an explicit depth ([bitap_kernel.cpp:70-82](hls/kernel/bitap_kernel.cpp#L70-L82); depths in
[bitap_types.h:52-60](hls/kernel/bitap_types.h#L52-L60)). Vitis synthesizes it as one dataflow
region of 22 processes for `L = 4` ("Applying dataflow to function 'bitap_kernel' … 22 process
function(s)", in `build/hls/<variant>/synth.log`). Inside the tasks:

| Task | Directive | Where | What it buys |
|---|---|---|---|
| Pair Dispatcher | `PIPELINE II=1` on `WORDS` | [bitap_job.h:73](hls/kernel/bitap_job.h#L73) | one record word per cycle: a pair every 16 cycles, the memory-side bound |
| Mask Generator | `PIPELINE II=1` on `PAIRS`; `UNROLL` on `REV`, `BITS` and the four-way compare | [bitap_lane_tasks.h:50](hls/kernel/bitap_lane_tasks.h#L50); [lines 24, 31, 35](hls/kernel/bitap_lane_tasks.h#L24-L35) | all four 128-bit masks of a read in one cycle, from one 256-bit shifter |
| Step Sequencer | `PIPELINE II=1` on `STEPS`; `ARRAY_PARTITION complete` on `base[128]`; `UNROLL` on the unpack | [bitap_lane_tasks.h:75](hls/kernel/bitap_lane_tasks.h#L75), [71](hls/kernel/bitap_lane_tasks.h#L71), [81](hls/kernel/bitap_lane_tasks.h#L81) | one token per cycle, also across pair boundaries; every reference base in its own register, so `base[i]` is a multiplexer, not a memory port |
| HLS lane | `PIPELINE II=1` on `TOKENS`; `ARRAY_PARTITION complete` on `R`, `old`, `nr`; `UNROLL` on the level loops | [bitap_lane_hls.cpp:21](hls/kernel/bitap_lane_hls.cpp#L21); [17, 31-32](hls/kernel/bitap_lane_hls.cpp#L17-L32); [34-52](hls/kernel/bitap_lane_hls.cpp#L34-L52) | all eight levels and the hit test in the same cycle: one base per cycle |
| RTL lane | none (RTL) | [bitap_lane.sv](rtl/bitap_lane.sv) | one token per cycle by construction; the blackbox declares latency 11, II 1 |
| Match Tracker | `PIPELINE II=1` on `HITS` | [bitap_lane_tasks.h:112](hls/kernel/bitap_lane_tasks.h#L112) | one hit word per cycle |
| Result Collector | `PIPELINE II=1` on `RESULTS` | [bitap_job.h:107](hls/kernel/bitap_job.h#L107) | one result word per cycle |
| Read / write mover | Waveflow's framed movers (`A2S`, `RELAY`, `S2A`, `BUFF`, `ECHO`) | generated into `build/hls/include/` | AXI4 bursts, one word per cycle |

Every loop reaches II = 1 in both kernels ([eval/kernel_ooc.md](eval/kernel_ooc.md), "Loops"; the
synthesis report of each loop is in [eval/evidence/hls/rtl_L4/loops/](eval/evidence/hls/rtl_L4/loops/)
and [eval/evidence/hls/hls_L4/loops/](eval/evidence/hls/hls_L4/loops/)).
That sets the throughput: each lane takes `n` cycles per pair, four lanes together `n`/4, and the
Dispatcher 16 cycles per pair, so the kernel needs max(`n`/4, 16) cycles per pair (section 4).

### 3.4 Earlier designs

Two smaller designs tested pieces of the kernel before step 3's kernel existed:

- **[hls/bb_stub/bb_top.cpp](hls/bb_stub/bb_top.cpp)** is a three-task `hls::task` design:
  `src → lane → sink`, with the lane as the RTL blackbox
  ([bb_top.cpp:56-60](hls/bb_stub/bb_top.cpp#L56-L60)). It proves the blackbox flow inside a
  free-running task design.
- **[board/bringup/bitap_bringup.cpp](board/bringup/bitap_bringup.cpp)** is a stand-in kernel
  with the final external interface. It has three concurrent tasks: Waveflow's read mover, one
  compute task and the write mover
  ([bitap_bringup.cpp:146-149](board/bringup/bitap_bringup.cpp#L146-L149)), as in the course's
  `hist_simple`. It is **not** the submitted kernel. It exists to test the board path, and it
  shows why the compute must be split (section 6.3). Its HLS directives:

| Directive | Where | Purpose |
|---|---|---|
| `PIPELINE II=1` | `STEP` loop, [line 63](board/bringup/bitap_bringup.cpp#L63) | one reference base per cycle. Achieved II = 1 (`bitap_pair_Pipeline_STEP_csynth.rpt`) |
| `UNROLL` | the level loops inside `STEP`, [lines 68, 73, 79](board/bringup/bitap_bringup.cpp#L68) | all `K+1` levels and the hit test in the same cycle |
| `ARRAY_PARTITION complete` | `R[8]`, [line 54](board/bringup/bitap_bringup.cpp#L54); `pm[4]`, [line 42](board/bringup/bitap_bringup.cpp#L42) | every state vector and mask in its own register, so all can be read in the same cycle |
| `UNROLL` | `MASKS` loop, [lines 45, 48](board/bringup/bitap_bringup.cpp#L45) | all four masks of a read built at once |
| `PIPELINE II=1` | `LOAD` loop, [line 121](board/bringup/bitap_bringup.cpp#L121) | one record word per cycle from the read mover. Achieved II = 1 (`bitap_compute_Pipeline_LOAD_csynth.rpt`) |

## 4. Goals

| Goal | Target | Where it comes from |
|---|---|---|
| Clock | 100 MHz (10 ns) | The initial plan's target. It is also `pl_clk0` in the KV260 block design that the course's `hist_mmqueue` overlay uses, which our block design reuses ([board/README.md](board/README.md) §2) |
| Lane throughput | 1 reference base per cycle (II = 1) for any `K ≤ 7`, so `n` cycles per pair per lane | Initial plan, "Bitap Array" |
| Lane latency | ≤ 12 cycles from token to hit word | Execution plan, "Interfaces" (the ports both lanes share) |
| Kernel throughput, `L = 4` | max(`n`/4, 16) cycles per pair: 16 at `n = 64`, 32 at `n = 128`, which is 6.25 M and 3.1 M pairs/s at 100 MHz | Derived from the initial plan's numbers: four lanes at `n` cycles per pair each, and a read mover that delivers one 16-word record every 16 cycles on the 32-bit bus. At `n = 64` the two balance; at `n = 128` the lanes are the limit |
| Resource budget | The whole design on the board (4 lanes, movers, queue shell) uses at most **75% of each K26 PL resource**: 87,840 of 117,120 CLB LUTs, 175,680 of 234,240 CLB registers, 108 of 144 BRAM tiles, 936 of 1,248 DSPs | Set by the team on 12-20, as a share of the target board's PL (KV260), so that a quarter of each resource stays free for place and route at 100 MHz |
| Correctness | every result word equals the golden model's, on the corner set and 10k random pairs; exactly one response per batch, in order | Execution plan, "What the submission must have" |

## 5. Verification

Each testbench checks every output against the golden model's values, so a missing or extra
output fails. The vectors all come from the golden model
([model/bitap_golden.py](model/bitap_golden.py), checked against edlib):
- **Step 1's sets:** [model/gen_vectors.py](model/gen_vectors.py) writes `vectors/<set>/`: the DDR
  image, the step tokens, per-level `R` dumps with each token's hit word, the result words and the
  batch commands ([docs/interfaces.md](docs/interfaces.md) §5). `corner` (81 batches, 198 pairs,
  12,787 tokens: the plan's corner list, refused batches included) and `rand1k` are committed;
  `rand10k` (500 batches, 10,000 pairs) and `rand100k` are regenerated bit-identically.
- **Board-side sets:** [board/bitap_jobs.py](board/bitap_jobs.py) writes batches as the host sends
  them: `corner` (35 batches with 118 result words), `rand1k`, `rand10k`, `rand100k`, `perf_small`
  and `perf`. The kernel flows run them as `bj:<set>`.
- **Earlier:** before step 1's sets existed, the RTL tests ran on interim sets from
  [verif/rtl/gen_lane_vectors.py](verif/rtl/gen_lane_vectors.py) (12-17).

| What | Testbench | Checks | Result (date) |
|---|---|---|---|
| RTL array | [verif/rtl/tb_bitap_array.sv](verif/rtl/tb_bitap_array.sv), xsim | every PE's `R` and `oldR` for every `(pair, i, d ≤ dmax)`, and the hit word of every token, with random bubbles | **pass** on step 1's `vectors/corner` (12,787 tokens, 56,131 R values) and `vectors/rand1k` (63,620 tokens, 280,550 R values) (12-19); 4 injected bugs caught (12-17). [Counts](rtl/README.md#tests-verifrtl-xsim) |
| RTL lane | [verif/rtl/tb_bitap_lane.sv](verif/rtl/tb_bitap_lane.sv), xsim | every hit word in 6 modes: `full` (must read every cycle, latency exactly 11), `bubbles`, `bp50`, `bp90`, `stalls` (output blocked 20–200 cycles), `ce` | **pass**, all modes, both of step 1's sets (12-19); 3 injected bugs caught (12-17) |
| RTL lane as an HLS blackbox | [hls/bb_stub/](hls/bb_stub/) via [bb_build.py](hls/bb_stub/bb_build.py) | csim (the C body), C synthesis, XSI free-running and with random stalls on both AXI4-Streams; every hit word | **pass**: stub; real lane on corner and rand1k (12-17), and on step 1's corner (12-19). [Table](hls/lane_rtl/README.md#what-the-blackbox-stub-showed-vitis-hls-20261) |
| Bring-up kernel | [tb_bitap_bringup.cpp](board/bringup/tb_bitap_bringup.cpp) (csim), [tb_xsi_bitap_kernel.cpp](board/bitap/tb_xsi_bitap_kernel.cpp) (XSI) | csim on 35 corner batches, including 5 refused batches and `num_pairs` = 0, 1, 3, 5; XSI on corner, rand1k and perf_small (4 × 2,000 pairs); every result word, untouched memory, one response per batch | **pass** (12-18) |
| Memory-mapped top | [tb_xsi_bitap_mmqueue.cpp](board/bitap/tb_xsi_bitap_mmqueue.cpp) via [mm_build.py](board/bitap/mm_build.py) | the kernel inside [bitap_mmqueue.v](rtl/bitap_mmqueue.v), with a host model on `s_axi`; commands back to back and 2,000 cycles apart | **pass**, same sets (12-18) |
| Host code | [board/bitap/mock_board.py](board/bitap/mock_board.py) | [bitap_host.py](board/bitap_host.py) against a simulated board (queues, SLVERR on empty pop, cache flush): word offsets, queue room, every result; injected faults (wrong result, missing response) must report FAIL without hanging | **pass** (12-18) |
| Batch golden | `python board/bitap_jobs.py --selftest` | the NumPy batch golden against the scalar golden | pass |
| Golden model | [model/test_bitap.py](model/test_bitap.py), `pytest model/` | edlib on 30,000 random pairs and every corner pair (dist, pass, leftmost start); token/hit layouts vs `bitap_pkg.sv` and the schema; packing vs `bitap_jobs.py`; the vector files against each other | **pass** (12-19) |
| HLS lane tasks | `hls/bitap_build.py --through lanecheck` ([tb_lane_tasks.cpp](hls/kernel/tb_lane_tasks.cpp)) | Mask Generator → Step Sequencer → lane → Match Tracker: every token, hit word and result against `tokens.hex`, `rdump.txt`, `expected.hex`; HLS lane and the RTL lane's C model | **pass**, bit-identical, corner, rand1k, rand10k (12-19, g++) |
| HLS kernel, C simulation | [tb_bitap_kernel.cpp](hls/kernel/tb_bitap_kernel.cpp) via `hls/bitap_build.py --through verify_csim` | every result word, untouched memory, one response per batch, all commands queued at once; 1 and 4 lanes, HLS lane and the RTL lane's C model | **pass** on corner, rand1k, rand10k, `bj:corner`, `bj:perf_small` under [hls/host_sim/](hls/host_sim/) (g++, FIFOs at their depths); **pass** under Vitis csim, 4 lanes, corner and rand10k (12-19, ecs04) |
| HLS kernel, synthesis and XSI | `hls/bitap_build.py` (XSI through `board/bitap/mm_build.py`) | as the bring-up kernel's rows: the kernel alone, and inside `bitap_mmqueue.v` with commands back to back and 2,000 cycles apart | **pass**, 4 lanes, HLS lane: corner, rand10k, `bj:perf_small` (12-19) |
| **Kernel with the RTL lane** (`LANE_RTL`, step 4) | `hls/bitap_build.py --lane rtl` | the same tests, unchanged: lanecheck and Vitis csim run the lane's C model; XSI runs the RTL lane ([bitap_lane.sv](rtl/bitap_lane.sv)) in all four lanes | **pass**, 4 lanes: lanecheck and Vitis csim on corner and rand10k; XSI on corner, rand10k, `bj:perf_small`, alone and inside `bitap_mmqueue.v` (12-19). [Table](hls/lane_rtl/README.md#results-in-the-kernel-vitisvivado-20261-ecs04-12-19) |
| Board | [board/bitap_host.py](board/bitap_host.py) on the KV260 | the XSI checks on corner, rand10k, rand100k: every result word, untouched memory, one response per batch; pairs/s | **pass**, all three sets, and the pipe-cleaner and bring-up overlay too (12-20). [eval/board_results.md](eval/board_results.md), [board/README.md](board/README.md) §4–8 |

## 6. Results and comparison with the goals

None of these reports is committed (`build/` is ignored). Each table names the script that
produces it and the report each number comes from.

### 6.1 The two lanes alone, out of context on the K26 (Vivado 2026.1, post-route)

The RTL lane: [eval/lane_ooc.md](eval/lane_ooc.md), made by
[eval/ooc/run_lane_ooc.sh](eval/ooc/run_lane_ooc.sh). The HLS lane, synthesized by Vitis at each
clock and then implemented the same way: [eval/lane_compare.md](eval/lane_compare.md), made by
[eval/ooc/hls_lane_ooc.py](eval/ooc/hls_lane_ooc.py). Reports:
[eval/evidence/ooc/rtl_lane/](eval/evidence/ooc/rtl_lane/) and
[eval/evidence/ooc/hls_lane/](eval/evidence/ooc/hls_lane/).

| Target | Lane | WNS (ns) | Met | fmax (MHz) | CLB LUTs | CLB registers |
|---|---|---|---|---|---|---|
| 100 MHz | (c) RTL | +5.759 | yes | 235.8 | 1,272 (1.1%) | 3,047 (1.3%) |
| 100 MHz | (a) HLS | +5.058 | yes | 202.3 | 2,562 | 1,010 |
| 200 MHz | (c) RTL | +1.199 | yes | 263.1 | 1,272 | 3,047 |
| 200 MHz | (a) HLS | +1.051 | yes | 253.2 | 2,036 | 1,435 |
| 250 MHz | (c) RTL | +0.833 | yes | **315.8** | 1,272 | 3,047 |
| 250 MHz | (a) HLS | +0.913 | yes | **323.9** | 2,436 | 1,577 |

Both lanes reach about 320 MHz. The HLS lane gets there because Vitis pipelines it deeper as the
clock tightens (its loop's iteration latency is 2, 3 and 4 cycles at the three targets), so its
register count grows with the clock. The RTL lane is the same circuit at every target. Speed does
not separate the lanes; area does (section 6.2).

### 6.2 Implemented designs (Vivado 2026.1, K26, 100 MHz)

| Design | WNS / WHS (ns) | CLB LUTs | CLB registers | BRAM | DSP | Report |
|---|---|---|---|---|---|---|
| **Kernel, 4 lanes, RTL lane** (`rtl_L4`), out of context | +2.571 / +0.037 (fmax 134.6 MHz) | **23,999 (20.5%)** | 28,616 (12.2%) | 0.5 | 16 | [eval/evidence/ooc/kernel/rtl_L4/](eval/evidence/ooc/kernel/rtl_L4/), in [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| **Kernel, 4 lanes, HLS lane** (`hls_L4`), out of context | +2.332 / +0.041 (fmax 130.4 MHz) | **29,587 (25.3%)** | 20,464 (8.7%) | 0.5 | 16 | [eval/evidence/ooc/kernel/hls_L4/](eval/evidence/ooc/kernel/hls_L4/), in [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| **Bitap overlay with the real kernel** (`rtl_L4`, whole PL) | +3.727 / +0.010 | **26,899 (23.0%)** | 31,777 (13.6%) | 0.5 | 16 | [eval/board_impl.md](eval/board_impl.md); reports in [eval/evidence/board/bitap_kernel/](eval/evidence/board/bitap_kernel/) |
| of which the kernel | | 23,996 | 28,616 | | 16 | `utilization_hier.rpt`, same directory |
| Bitap overlay with the bring-up kernel (whole PL) | +3.468 / +0.010 | 13,524 (11.6%) | 9,235 (3.9%) | 0.5 | 0 | [eval/evidence/board/bitap_bringup/](eval/evidence/board/bitap_bringup/) ([board/README.md](board/README.md) §5) |
| of which the bring-up kernel | | 10,641 | | | | `utilization_hier.rpt`, same directory |
| Pipe-cleaner: course `hist_mmqueue` overlay | +3.485 / +0.011 | 5,134 | 6,556 | 0.5 | 0 | `build/board/hist_mmqueue/` ([board/README.md](board/README.md) §2) |
| Bring-up kernel, HLS estimate | est. Fmax 137 MHz | 25,253 | 6,038 | 2 | 0 | `build/bringup/proj/sol/syn/report/bitap_bringup_csynth.rpt`, summarized in `build/bringup/results/summary.json` |

The two kernels are implemented by [eval/ooc/kernel_ooc.tcl](eval/ooc/kernel_ooc.tcl): the kernel
alone, without the queues and the Zynq, with 0 ns delays on its ports, as for the lane. WHS is
register to register; hold from the input ports is −0.130 ns in both, an artifact of the 0 ns
input delays ([eval/lane_ooc.md](eval/lane_ooc.md) explains it). In the overlay, the kernel
implements in 23,996 LUTs, against 23,999 alone, and the shell around it (PS, SmartConnects,
memory-mapped queues) adds 2,903 LUTs.

HLS overestimates LUTs. Its estimates are 78,598 (`rtl_L4`) and 103,710 (`hls_L4`) for the kernels,
and 25,253 for the bring-up kernel, which implemented in 10,641. The unrolled 128-way mask builder
dominates the estimate: 39,896 LUTs for four Mask Generators, against 5,446 after implementation
([eval/kernel_ooc.md](eval/kernel_ooc.md), "Where the logic goes").

**The two lanes inside the kernel**, post-route at 100 MHz
([eval/kernel_ooc.md](eval/kernel_ooc.md), "One lane inside the kernel"):

| Lane | LUTs per lane | Registers per lane | Lane + its input FIFO, LUTs per lane | Kernel fmax |
|---|---|---|---|---|
| (a) HLS one-cycle lane | 1,811–1,826 | 1,009 | 2,755 | 130.4 MHz |
| (c) RTL systolic lane | 1,272 | 3,047 | 1,356 | 134.6 MHz |

Counting its input FIFO, the RTL lane uses half the LUTs of the HLS lane (1,356 against 2,755)
and three times the registers. Its 8 PEs pipeline the levels, so each PE holds its own `R` and
`oldR`. The input FIFO is the same module in both kernels, yet in the HLS-lane kernel Vivado
places part of the lane's logic in it. That is why the comparison counts it in. **Neither lane
limits the clock:** in both kernels the worst path at 100 MHz is in the Step Sequencer, from
its `i` register through the `base[i]` select into the token FIFO (6 logic levels, 90% routing),
which caps both kernels near 130–135 MHz. Alone, both lanes reach about 320 MHz (section 6.1).
LUTs, not registers, are the scarcer resource (the kernel uses 20.5% of the LUTs and 12.2% of the
registers), so the RTL lane's smaller LUT count is what decides for it.

### 6.3 Throughput in simulation (XSI) and on the board

| Design | Set | Cycles | Cycles per pair | Pairs/s at 100 MHz | Source |
|---|---|---|---|---|---|
| Bring-up kernel | perf_small, 2 × 2,000 pairs at `n = 64` and 2 × 2,000 at `n = 128`, `K` = 0 and 7 | 960,251 | **88** at `n = 64`, **152** at `n = 128` (`n + 24`, the same for any `K`) | 1.14 M / 0.66 M | `build/bringup_xsi_more.log`; [board/bringup/README.md](board/bringup/README.md) |
| RTL lane | `full` mode | | 1 token per cycle, latency 11 | | `tb_bitap_lane.sv` |
| **Kernel, 4 lanes, HLS lane** (`hls_L4`) | perf_small, as above | 196,175 | **17.1** at `n = 64`, **32.0** at `n = 128` (K = 0 and 7 alike) | **5.86 M / 3.12 M** | [eval/timing_sim.md](eval/timing_sim.md) |
| **Kernel, 4 lanes, RTL lane** (`rtl_L4`) | perf_small, as above | 196,185 | **17.1** at `n = 64`, **32.0** at `n = 128` (K = 0 and 7 alike) | **5.86 M / 3.12 M** | [eval/timing_sim.md](eval/timing_sim.md) |
| **The same kernel on the KV260**, measured | perf, 100,000 pairs per point, `K` = 0 and 7 | | 17.1 / 32.1 at the apparent 66.7 MHz clock (256.7 / 481.7 ns per pair) | **3.90 M / 2.08 M** measured | [eval/board_results.md](eval/board_results.md) |
| Bring-up kernel on the KV260, measured | perf, as above | | 88.1 / 152.1 at 66.7 MHz | 0.757 M / 0.438 M measured | [eval/board_results.md](eval/board_results.md) |

The two kernels differ by 10 cycles in total: the RTL lane's latency of 11 cycles, against the HLS
lane's 2, delays the first batch once, and after that tokens stream through either lane at one per
cycle.
- **Where the time goes.** The measured period equals the slowest stage, not the sum of the
  stages: at n = 128 the lanes, at 32 cycles per pair; at n = 64 the read side and the lanes tie
  at 16. The stage-by-stage table, from the loops' II and trip counts, is in
  [results.md](results.md#where-the-time-goes).
- **Latency.** A refused or empty batch takes 45 cycles from command to response, through the
  queues. One pair takes 72 + n cycles with the RTL lane and 62 + n with the HLS lane: 2.0 µs at
  n = 128 ([eval/timing_sim.md](eval/timing_sim.md), "Latency per batch").
- **On the board.** Both kernels run on the KV260 at 1.50–1.51× their XSI time at 100 MHz, at
  every point. That is exactly XSI's cycle counts at 66.67 MHz, so the PL clock appears to have
  been about 66.7 MHz rather than the 100 MHz in the overlay. It was not read on the board
  ([results.md](results.md#on-the-board), [board/README.md](board/README.md) §6).
- **Against a CPU.** Measured on the board, the kernel is 12× to 37× faster than the same
  bit-parallel algorithm in C on one of the board's A53 cores, and 2.4× to 8.4× faster than the
  fastest method on one core of the ecs04 server (Xeon Gold 6338N, 2.2 GHz)
  ([results.md](results.md#against-a-cpu), [eval/baseline/a53.json](eval/baseline/a53.json),
  [eval/baseline/x86_ecs04.json](eval/baseline/x86_ecs04.json)).

The bring-up kernel takes `n + 24` cycles per pair, not `n`. Its single compute task runs the
16-cycle `LOAD`, the mask build and the `n`-cycle `STEP` loop one after another for each pair.
The planned task split (section 3.1) overlaps those stages, which is what takes a lane to `n`
cycles per pair.

### 6.4 Against the goals

| Goal | Target | Measured so far | Status |
|---|---|---|---|
| Clock | 100 MHz | the overlay with the real kernel closes 100 MHz (WNS +3.727 ns); both four-lane kernels close it out of context (WNS +2.571 ns with the RTL lane, +2.332 ns with the HLS lane); both lanes alone reach about 320 MHz. On the board the PL clock appears to have run at 66.7 MHz (section 6.3) | **met** (timing closure) |
| Lane throughput | II = 1 | the RTL lane reads every cycle (`full` mode); the HLS lane's `TOKENS` loop and every other loop in the kernel reach II = 1 ([eval/kernel_ooc.md](eval/kernel_ooc.md)) | met |
| Lane latency | ≤ 12 | 11 cycles, fixed | met |
| Kernel throughput | 16 / 32 cycles per pair (`n` = 64 / 128) | 17.1 / 32.0 in XSI, with either lane (four lanes); the one-task stand-in gives 88 / 152. On the KV260: the same cycles per pair (17.1 / 32.1 at the apparent 66.7 MHz clock), 3.90 M / 2.08 M pairs/s | `n = 128` met; `n = 64` 7% over (the lanes reach `n`/4 exactly at `n = 128`, so the extra cycle is likely on the read side); the board confirms the cycle counts |
| Resource budget | ≤ 75% of each K26 PL resource: 87,840 LUTs, 175,680 registers, 108 BRAM tiles, 936 DSPs | the whole overlay with the real kernel: 26,899 LUTs (23.0%), 31,777 registers (13.6%), 0.5 BRAM tile (0.3%), 16 DSPs (1.3%) ([eval/board_impl.md](eval/board_impl.md)). With the HLS lane instead, the kernel alone is 5,588 LUTs larger | **met**: 31% of the LUT budget, the most used |
| Correctness | corner + 10k, one response per batch | the four-lane kernel passes corner and 10k in Vitis csim and XSI, alone and inside the memory-mapped top, with the HLS lane and with the RTL lane; on the KV260 the RTL-lane kernel passes corner, 10k and 100k; corner and rand1k pass at every other level built | **met**, in simulation and on the board |

## 7. Reproducing the results

You need Vitis and Vivado 2026.1 on `PATH`, and the course's `hwdesign` checkout with its
`.venv` (Waveflow) at `~/hwdesign`. To use other locations, set `HWDESIGN` or `WAVEFLOW_PY`. Run
the Python scripts with that environment's Python. On the ecs servers, also
`export WAVEFLOW_VITIS_PATH=/eda/xilinx/2026.1/Vitis`. `pytest model/` also needs `pytest` and
`edlib`, which the course environment does not have: `uv pip install --python
~/hwdesign/.venv/bin/python pytest edlib` (or `pip install` in another environment). Every script
writes only to `build/`, except the rows that regenerate a committed table or vector file in
`eval/` or `vectors/`, as each row says.

| What | Command | Pass looks like |
|---|---|---|
| RTL regression (array and lane, corner and rand1k) | `verif/rtl/run_all.sh` | `run_all: PASSED` |
| One RTL test | `verif/rtl/run_xsim.sh lane vectors/corner` | |
| Lane out of context, 100/200/250 MHz → `eval/lane_ooc.md` | `eval/ooc/run_lane_ooc.sh` | |
| Blackbox flow: stub, then the real lane | `python hls/bb_stub/bb_build.py --lane stub`<br>`python hls/bb_stub/bb_build.py --lane rtl --vec vectors/rand1k` | `results/summary.json` all pass |
| Bring-up kernel: csim, synthesis, XSI | `python board/bringup/bringup_build.py --set rand1k --set perf_small` | `bringup_build: PASSED` |
| Golden model, edlib check, vectors | `pytest model/`; `python model/gen_vectors.py` | `7 passed` |
| HLS kernel, HLS lane: lanecheck, csim, synthesis, XSI | `python hls/bitap_build.py --sim vitis --lanes 4 --set corner --set rand10k --xsi-set corner --xsi-set rand10k --xsi-set bj:perf_small` (`--sim host --through verify_csim` without Vitis) | `bitap_build: PASSED (hls_L4)` |
| HLS kernel, RTL lane (step 4) | the same command with `--lane rtl` | `bitap_build: PASSED (rtl_L4)` |
| XSI timing and latency → `eval/timing_sim.md` | `python hls/timing_sim.py hls_L4 rtl_L4` (after the two runs above) | |
| Both kernels out of context at 100 MHz → `eval/kernel_ooc.md` | `eval/ooc/run_kernel_ooc.sh hls_L4 rtl_L4` (after the two runs above) | `KERNEL_OOC` lines with WNS ≥ 0 |
| Software baseline (x86; the A53 run is in [board/README.md](board/README.md) §8) | `python3 eval/baseline/bitap_baseline.py --pairs 100000 --out eval/baseline/x86_ecs04.json` (without `--out` it writes a new JSON beside it, and `eval/make_plots.py` would plot both) | `BASELINE: PASS` |
| HLS lane alone vs RTL lane (step 5) | `python eval/ooc/hls_lane_ooc.py` (Vitis + Vivado; 10, 5, 4 ns) | `eval/lane_compare.md` |
| Plots and evidence for `results.md` | `python eval/make_plots.py`; `python eval/collect_evidence.py` | `eval/plots/*.png`; `eval/evidence/` |
| Kernel inside the memory-mapped top | `python board/bitap/mm_build.py --verilog <syn/verilog> --top <top> --set corner` | `mm_build: PASSED` |
| Host code against a simulated board | `python board/bitap/mock_board.py` | `BOARD BITAP: PASS` |
| Overlay (XSI gate, then bitstream) | `board/bitap/build_overlay.sh [<syn/verilog> <top>]` | timing met |
| On the KV260 | [board/README.md](board/README.md): §5 (bring-up kernel), §6 (step 3's kernel, RTL lane), §8 (A53 baseline), §9 (copying the results back and updating the documents) | `BOARD BITAP: PASS`; `BASELINE: PASS` |

**Checked from a fresh clone** on 12-20: every row above except the KV260 one passes, and
every committed table it regenerates comes out identical
([eval/fresh_clone.md](eval/fresh_clone.md), with each row's result and run time).

**How the testing is automated.** Each row above is one command that runs every stage of its flow
and stops at the first failure:
- **Checks against the golden model.** Every testbench compares every output with values from the
  golden model, and a missing or extra output fails.
- **Bounded runs.** Each XSI run is bounded in cycles, so a deadlock shows up as a missing response,
  not a hang.
- **[hls/bitap_build.py](hls/bitap_build.py):** `headers` → `lanecheck` → `csim` → `synth` → `xsi`,
  each gated on the one before. Its XSI step is [board/bitap/mm_build.py](board/bitap/mm_build.py),
  so every kernel is tested alone and behind the memory-mapped queues.
- **Results files.** `bitap_build.py`, [bb_build.py](hls/bb_stub/bb_build.py),
  [bringup_build.py](board/bringup/bringup_build.py) and `mm_build.py` write
  `results/summary.json` in their work directory and end with one status line (`… PASSED` or
  `… FAILED`; `bb_build.py` prints `… passed` and stops with an error otherwise).
- **Exit status.** [verif/rtl/run_all.sh](verif/rtl/run_all.sh) and
  [run_xsim.sh](verif/rtl/run_xsim.sh) exit non-zero unless the testbench log says `TEST PASSED`.
- **Result tables.** [hls/timing_sim.py](hls/timing_sim.py),
  [eval/ooc/make_table.py](eval/ooc/make_table.py) and
  [eval/ooc/make_kernel_table.py](eval/ooc/make_kernel_table.py) write the committed tables in
  `eval/` from the reports.

## 8. Repository map

| Path | Contents | Docs |
|---|---|---|
| [plans/](plans/) | [initial plan](plans/initial_plan.md) (IP definition, architecture, interfaces), [execution plan](plans/execution_plan.md) (steps, cut-offs), status of steps [1](plans/step1_status.md), [2](plans/step2_status.md), [3](plans/step3_status.md) and [4](plans/step4_status.md) | |
| [model/](model/) | the golden model, its edlib test, the vector generator | [docs/interfaces.md](docs/interfaces.md) §5 |
| [schema/](schema/) | `bitap_schema.py`: every message as a Waveflow schema | [docs/interfaces.md](docs/interfaces.md) |
| [vectors/](vectors/) | step 1's corner and rand1k sets (rand10k, rand100k regenerated) | [docs/interfaces.md](docs/interfaces.md) §5 |
| [hls/kernel/](hls/kernel/), [hls/bitap_build.py](hls/bitap_build.py) | the HLS kernel `bitap_kernel`: tasks, HLS lane, testbenches; build, csim, synthesis, XSI | [plans/step3_status.md](plans/step3_status.md) |
| [hls/host_sim/](hls/host_sim/) | a g++ model of `hls::stream`/`hls::task` for checking the kernel without Vitis | [hls_stream.h](hls/host_sim/hls_stream.h) |
| [eval/baseline/](eval/baseline/) | the software baseline: C, NumPy and edlib on the board's throughput batches; the results [x86_ecs04.json](eval/baseline/x86_ecs04.json) and [a53.json](eval/baseline/a53.json) (the KV260's A53) | [bitap_baseline.py](eval/baseline/bitap_baseline.py), [results.md](results.md#against-a-cpu) |
| [rtl/](rtl/) | the systolic lane (`bitap_pkg.sv`, `bitap_pe.sv`, `bitap_array.sv`, `bitap_lane.sv`), its blackbox wrapper `bitap_lane_rtl.v`, and the board top `bitap_mmqueue.v` | [rtl/README.md](rtl/README.md) |
| [verif/rtl/](verif/rtl/) | xsim testbenches for the array and the lane, the interim vector generator, `run_all.sh` | [rtl/README.md](rtl/README.md#tests-verifrtl-xsim) |
| [hls/lane_rtl/](hls/lane_rtl/) | the RTL lane's HLS blackbox description and C model; `hls/bitap_build.py` makes one copy per lane from them | [hls/lane_rtl/README.md](hls/lane_rtl/README.md) |
| [hls/bb_stub/](hls/bb_stub/) | the three-task design that proves the blackbox flow | [hls/lane_rtl/README.md](hls/lane_rtl/README.md) |
| [board/bringup/](board/bringup/) | the stand-in kernel with the final external interface | [board/bringup/README.md](board/bringup/README.md) |
| [board/bitap/](board/bitap/) | block design Tcl, overlay build, XSI tests of the kernel and memory-mapped top, mock board, report generator | [board/README.md](board/README.md) |
| [board/](board/) | `bitap_host.py`, `bitap_jobs.py` (packing, commands, batch golden, vector sets), notebook | [board/README.md](board/README.md) |
| [board/hist_mmqueue/](board/hist_mmqueue/) | the course's histogram overlay, rebuilt for the K26 as a board pipe-cleaner | [board/README.md](board/README.md) §2 |
| [eval/](eval/) | out-of-context scripts ([eval/ooc/](eval/ooc/)) and their tables, [eval/lane_ooc.md](eval/lane_ooc.md) (the RTL lane) and [eval/kernel_ooc.md](eval/kernel_ooc.md) (both kernels, with the HLS estimates and loop IIs); [eval/timing_sim.md](eval/timing_sim.md) (cycles per pair in XSI); [eval/board_impl.md](eval/board_impl.md) and [eval/board_results.md](eval/board_results.md) (the overlay's implementation, and the runs on the KV260); [eval/fresh_clone.md](eval/fresh_clone.md) (the fresh-clone check) | |
| [slides/](slides/) | the plan presentation and its talking points | |

| [results.md](results.md) | the graded summary | |
| [eval/plots/](eval/plots/) | the figures of `results.md`, from the tables in `eval/` | [eval/make_plots.py](eval/make_plots.py) |
| [eval/ooc/hls_lane_ooc.py](eval/ooc/hls_lane_ooc.py) | the HLS lane alone out of context at 10/5/4 ns, against the RTL lane | → [eval/lane_compare.md](eval/lane_compare.md) |
| [eval/evidence/](eval/evidence/) | the raw reports behind `results.md` (summaries, synthesis and post-route reports), copied from `build/` | [eval/collect_evidence.py](eval/collect_evidence.py) |

## 9. Open items

From [plans/execution_plan.md](plans/execution_plan.md), with its cut-offs:
- **Step 1:** done. The RTL tests pass on `vectors/` (12-19).
- **Step 3:** done (Vitis csim, synthesis, XSI on corner and 10k, `eval/timing_sim.md`; HLS and
  post-route LUT/FF/fmax and loop IIs in `eval/kernel_ooc.md`).
- **Step 4:** done. The RTL lane is in the kernel and passes XSI (12-19); the overlay is built
  from `rtl_L4` (12-20); on the KV260 it is correct and measured, and the A53 baseline ran (12-20,
  [plans/step4_status.md](plans/step4_status.md)). Optional, on the board: read the PL clock, which
  appears to have been 66.7 MHz, and rerun the perf sets at 100 MHz
  ([board/README.md](board/README.md) §6).
- **Step 5:** done: `results.md`, its plots, the lane comparison, both baselines, the board
  numbers, the evidence copy and the fresh-clone check
  ([eval/fresh_clone.md](eval/fresh_clone.md)). Left: the `v1.0` tag. Open, optional: the n = 64
  throughput gap ([results.md](results.md), "Open Items").
- **Resource budget:** set on 12-20 at 75% of each K26 PL resource (section 4), and met.

## 10. Credits

- The RTL array is adapted from GenASM-N16 (Srijan Gupta, commit `ab84cfa`). Each file's header
  names its source.
- The array testbench and its scoreboard are adapted from Lixuan Xu's `tb_dc_array`, credited in
  [verif/rtl/bitap_tb_pkg.sv](verif/rtl/bitap_tb_pkg.sv).
- The memory movers and the memory-mapped queues come from the course's Waveflow library. The
  memory-mapped top and the board flow are adapted from the course's histogram demo.
