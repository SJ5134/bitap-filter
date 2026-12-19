# Bitap edit-distance filter IP for DNA read pairs

ECE-GY 6463 project (Siddh Javeri, Srijan Gupta). The IP is a pre-alignment filter for DNA read
mapping. For each (read, reference window) pair it finds the smallest number of edits that match
the whole read against some substring of the window, capped at a threshold K. Pairs with more
than K edits are rejected before the expensive alignment step. The target is the KV260 (K26 SOM,
`xck26-sfvc784-2LV-c`) with Vitis and Vivado 2026.1.

**Status, Sat 2026-12-19.** The work follows a five-step plan
([plans/execution_plan.md](plans/execution_plan.md)).
- **Done:**
  - the golden model with its edlib test, the vector sets, the message schema and
    `docs/interfaces.md` (step 1, [plans/step1_status.md](plans/step1_status.md));
  - the RTL systolic lane, verified in xsim and implemented on the K26 (step 2);
  - the RTL lane proven as a Vitis HLS blackbox under csim, synthesis and XSI;
  - the four-lane HLS kernel `bitap_kernel` with the HLS lane and the `LANE_RTL` switch, through
    Vitis csim, synthesis and XSI on the corner set and 10k pairs: 17.1 cycles per pair at
    n = 64 and 32.0 at n = 128 (step 3, [plans/step3_status.md](plans/step3_status.md));
  - the whole board path built and checked in simulation: memory-mapped top, block design,
    bitstream and host code. It runs a stand-in kernel with the final external interface
    (step 4).
- **Not yet done:**
  - the kernel with the RTL lane (`LANE_RTL`) under XSI (step 4);
  - runs on the board;
  - the lane comparison and `results.md` (step 5).

Each section below says which parts are built and which are still planned.

**Read first:**
1. This page.
2. [plans/initial_plan.md](plans/initial_plan.md): the IP definition, the full architecture and
   the interface tables.
3. [rtl/README.md](rtl/README.md): the RTL lane.
4. [board/bringup/README.md](board/bringup/README.md): the kernel that runs today.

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
| `s_cmd` | AXI4-Stream, 32-bit | one `BitapCmd` per batch | [bitap_bringup.cpp:136](board/bringup/bitap_bringup.cpp#L136) |
| `m_axi_gmem0` | AXI4 master, bursts, `offset=off` | reads the batch's 64-byte pair records | [bitap_bringup.cpp:137](board/bringup/bitap_bringup.cpp#L137) |
| `m_axi_gmem1` | AXI4 master, bursts, `offset=off` | writes one 32-bit result word per pair | [bitap_bringup.cpp:139](board/bringup/bitap_bringup.cpp#L139) |
| `s_done` | AXI4-Stream, 32-bit | one `BitapResp` per batch, sent after memory has acknowledged the batch's last result word | [bitap_bringup.cpp:141](board/bringup/bitap_bringup.cpp#L141) |
| control | `ap_ctrl_none` | none: the kernel waits on `s_cmd`, and several commands can be queued | [bitap_bringup.cpp:142](board/bringup/bitap_bringup.cpp#L142) |

The links point to the bring-up kernel, which has the final external interface (section 3.3).
Step 3's kernel keeps the same ports.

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

These are declared as Waveflow schemas in
[board/bringup/bitap_schema_bringup.py](board/bringup/bitap_schema_bringup.py) and, without
Waveflow, in [board/bitap_jobs.py](board/bitap_jobs.py). Both are provisional copies of step 1's
`schema/bitap_schema.py`. [bringup_build.py](board/bringup/bringup_build.py) checks that they
serialize to the same words.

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
| Critical path | about `K+1` LUT levels | one LUT level per PE |
| Throughput | 1 base per cycle (if timing closes) | 1 base per cycle for any `K` |
| Code | `STEP` loop in [bitap_bringup.cpp:61-85](board/bringup/bitap_bringup.cpp#L61-L85) (the bring-up kernel's form); step 3's `bitap_lane_hls` | [bitap_pe.sv:89-96](rtl/bitap_pe.sv#L89-L96) (the recurrence), [bitap_array.sv](rtl/bitap_array.sv), [bitap_lane.sv](rtl/bitap_lane.sv) |

The RTL lane comes from the GenASM-N16 systolic array (commit `ab84cfa`), cut down to 128-bit
vectors, 8 PEs and a single pass, with a hit test on every token
([rtl/README.md](rtl/README.md)). [bitap_lane.sv](rtl/bitap_lane.sv) adds HLS FIFO ports and a
16-entry output FIFO. The array never stalls, so the lane reads a token only while the FIFO has
room for every token in flight
([bitap_lane.sv:63-67](rtl/bitap_lane.sv#L63-L67)). The lane enters the kernel as a Vitis HLS RTL
blackbox: [hls/lane_rtl/bitap_lane_rtl.json](hls/lane_rtl/bitap_lane_rtl.json), with
latency 11 and II 1. [hls/lane_rtl/README.md](hls/lane_rtl/README.md) records the rules the
blackbox must follow. The most important one: the blackbox must be the `hls::task` body itself,
because Vitis 2026.1 refuses it when a task function calls it.

### 3.3 What is built today

Two designs exercise these pieces before step 3's kernel exists:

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
| Resources | The whole design (4 lanes, movers, queue shell) fits the K26 PL at 100 MHz: 117,120 CLB LUTs, 234,240 CLB registers, 144 BRAM tiles, 1,248 DSPs | The target board (KV260). The plans set no tighter budget yet (section 9) |
| Correctness | every result word equals the golden model's, on the corner set and 10k random pairs; exactly one response per batch, in order | Execution plan, "What the submission must have" |

## 5. Verification

Each testbench checks every output against the golden model's values, so a missing or extra
output fails. Until step 1's `vectors/` arrive, two generators provide interim vector sets, both
built on the plan's golden model:
- **Lane level:** [verif/rtl/gen_lane_vectors.py](verif/rtl/gen_lane_vectors.py) writes `corner`
  (71 pairs covering the plan's corner list) and `rand1k` (1,000 random pairs) as step tokens and
  per-level `R` dumps. It also checks that the hit words, passed through the tracker's level-m
  rule, give the golden `(dist, start)` for every pair.
- **Kernel level:** [board/bitap_jobs.py](board/bitap_jobs.py) writes batches as the host sends
  them: `corner` (35 batches with 118 result words, refused batches included), `rand1k`, `rand10k`,
  `rand100k`, `perf_small` and `perf`.

| What | Testbench | Checks | Result (date) |
|---|---|---|---|
| RTL array | [verif/rtl/tb_bitap_array.sv](verif/rtl/tb_bitap_array.sv), xsim | every PE's `R` and `oldR` for every `(pair, i, d ≤ dmax)`, and the hit word of every token, with random bubbles | **pass**: corner (4,033 tokens, 18,544 R values) and rand1k (64,202 tokens, 282,860 R values); 4 injected bugs caught (12-17) |
| RTL lane | [verif/rtl/tb_bitap_lane.sv](verif/rtl/tb_bitap_lane.sv), xsim | every hit word in 6 modes: `full` (must read every cycle, latency exactly 11), `bubbles`, `bp50`, `bp90`, `stalls` (output blocked 20–200 cycles), `ce` | **pass**, all modes, both sets; 3 injected bugs caught (12-17) |
| RTL lane as an HLS blackbox | [hls/bb_stub/](hls/bb_stub/) via [bb_build.py](hls/bb_stub/bb_build.py) | csim (the C body), C synthesis, XSI free-running and with random stalls on both AXI4-Streams; every hit word | **pass**: stub; real lane on corner and rand1k (12-17). [Table](hls/lane_rtl/README.md#what-the-blackbox-stub-showed-vitis-hls-20261) |
| Bring-up kernel | [tb_bitap_bringup.cpp](board/bringup/tb_bitap_bringup.cpp) (csim), [tb_xsi_bitap_kernel.cpp](board/bitap/tb_xsi_bitap_kernel.cpp) (XSI) | csim on 35 corner batches, including 5 refused batches and `num_pairs` = 0, 1, 3, 5; XSI on corner, rand1k and perf_small (4 × 2,000 pairs); every result word, untouched memory, one response per batch | **pass** (12-18) |
| Memory-mapped top | [tb_xsi_bitap_mmqueue.cpp](board/bitap/tb_xsi_bitap_mmqueue.cpp) via [mm_build.py](board/bitap/mm_build.py) | the kernel inside [bitap_mmqueue.v](rtl/bitap_mmqueue.v), with a host model on `s_axi`; commands back to back and 2,000 cycles apart | **pass**, same sets (12-18) |
| Host code | [board/bitap/mock_board.py](board/bitap/mock_board.py) | [bitap_host.py](board/bitap_host.py) against a simulated board (queues, SLVERR on empty pop, cache flush): word offsets, queue room, every result; injected faults (wrong result, missing response) must report FAIL without hanging | **pass** (12-18) |
| Batch golden | `python board/bitap_jobs.py --selftest` | the NumPy batch golden against the scalar golden | pass |
| Golden model | [model/test_bitap.py](model/test_bitap.py), `pytest model/` | edlib on 30,000 random pairs and every corner pair (dist, pass, leftmost start); token/hit layouts vs `bitap_pkg.sv` and the schema; packing vs `bitap_jobs.py`; the vector files against each other | **pass** (12-19) |
| HLS lane tasks | `hls/bitap_build.py --through lanecheck` ([tb_lane_tasks.cpp](hls/kernel/tb_lane_tasks.cpp)) | Mask Generator → Step Sequencer → lane → Match Tracker: every token, hit word and result against `tokens.hex`, `rdump.txt`, `expected.hex`; HLS lane and the RTL lane's C model | **pass**, bit-identical, corner, rand1k, rand10k (12-19, g++) |
| HLS kernel, C simulation | [tb_bitap_kernel.cpp](hls/kernel/tb_bitap_kernel.cpp) via `hls/bitap_build.py --through verify_csim` | every result word, untouched memory, one response per batch, all commands queued at once; 1 and 4 lanes, HLS lane and the RTL lane's C model | **pass** on corner, rand1k, rand10k, `bj:corner`, `bj:perf_small` under [hls/host_sim/](hls/host_sim/) (g++, FIFOs at their depths); **pass** under Vitis csim, 4 lanes, corner and rand10k (12-19, ecs04) |
| HLS kernel, synthesis and XSI | `hls/bitap_build.py` (XSI through `board/bitap/mm_build.py`) | as the bring-up kernel's rows: the kernel alone, and inside `bitap_mmqueue.v` with commands back to back and 2,000 cycles apart | **pass**, 4 lanes, HLS lane: corner, rand10k, `bj:perf_small` (12-19) |
| Board | [board/bitap_host.py](board/bitap_host.py) on the KV260 | corner, rand10k, rand100k; pairs/s | **not run yet** ([board/README.md](board/README.md)) |

## 6. Results and comparison with the goals

None of these reports is committed (`build/` is ignored). Each table names the script that
produces it and the report each number comes from.

### 6.1 RTL lane, out of context on the K26 (Vivado 2026.1, post-route)

From [eval/lane_ooc.md](eval/lane_ooc.md), made by [eval/ooc/run_lane_ooc.sh](eval/ooc/run_lane_ooc.sh).
Reports: `build/ooc/<period>ns/`.

| Target | WNS (ns) | Met | fmax (MHz) | CLB LUTs | CLB registers |
|---|---|---|---|---|---|
| 100 MHz | +5.759 | yes | 235.8 | 1,272 (1.1%) | 3,047 (1.3%) |
| 200 MHz | +1.199 | yes | 263.1 | 1,272 | 3,047 |
| 250 MHz | +0.833 | yes | **315.8** | 1,272 | 3,047 |

### 6.2 Implemented designs (Vivado 2026.1, K26, 100 MHz)

| Design | WNS / WHS (ns) | CLB LUTs | CLB registers | BRAM | DSP | Report |
|---|---|---|---|---|---|---|
| Bitap overlay with the bring-up kernel (whole PL) | +3.468 / +0.010 | 13,524 (11.6%) | 9,235 (3.9%) | 0.5 | 0 | `build/board/bitap/bitap_bringup/{timing_summary,utilization}.rpt` ([board/README.md](board/README.md) §5) |
| of which the bring-up kernel | | 10,641 | | | | `utilization_hier.rpt`, same directory |
| Pipe-cleaner: course `hist_mmqueue` overlay | +3.485 / +0.011 | 5,134 | 6,556 | 0.5 | 0 | `build/board/hist_mmqueue/` ([board/README.md](board/README.md) §2) |
| Bring-up kernel, HLS estimate | est. Fmax 137 MHz | 25,253 | 6,038 | 2 | 0 | `build/bringup/proj/sol/syn/report/bitap_bringup_csynth.rpt`, summarized in `build/bringup/results/summary.json` |

The HLS estimate of 25,253 LUTs falls to 10,641 after implementation. The unrolled 128-way mask
builder dominates the estimate.

### 6.3 Throughput in simulation (XSI)

| Design | Set | Cycles | Cycles per pair | Pairs/s at 100 MHz | Source |
|---|---|---|---|---|---|
| Bring-up kernel | perf_small, 2 × 2,000 pairs at `n = 64` and 2 × 2,000 at `n = 128`, `K` = 0 and 7 | 960,251 | **88** at `n = 64`, **152** at `n = 128` (`n + 24`, the same for any `K`) | 1.14 M / 0.66 M | `build/bringup_xsi_more.log`; [board/bringup/README.md](board/bringup/README.md) |
| RTL lane | `full` mode | | 1 token per cycle, latency 11 | | `tb_bitap_lane.sv` |
| **Kernel, 4 lanes, HLS lane** | perf_small, as above | 196,175 | **17.1** at `n = 64`, **32.0** at `n = 128` (K = 0 and 7 alike) | **5.86 M / 3.12 M** | [eval/timing_sim.md](eval/timing_sim.md) |

The bring-up kernel takes `n + 24` cycles per pair, not `n`. Its single compute task runs the
16-cycle `LOAD`, the mask build and the `n`-cycle `STEP` loop one after another for each pair.
The planned task split (section 3.1) overlaps those stages, which is what takes a lane to `n`
cycles per pair.

### 6.4 Against the goals

| Goal | Target | Measured so far | Status |
|---|---|---|---|
| Clock | 100 MHz | the whole overlay closes at 100 MHz (WNS +3.468 ns); the RTL lane alone reaches 315.8 MHz | met for everything built |
| Lane throughput | II = 1 | the RTL lane reads every cycle (`full` mode); the HLS `STEP` loop reaches II = 1 | met |
| Lane latency | ≤ 12 | 11 cycles, fixed | met |
| Kernel throughput | 16 / 32 cycles per pair (`n` = 64 / 128) | 17.1 / 32.0 in XSI (four lanes, HLS lane); the one-task stand-in gives 88 / 152 | `n = 128` met; `n = 64` 7% over (the lanes reach `n`/4 exactly at `n = 128`, so the extra cycle is likely on the read side); board pending |
| Resources | fits the K26 at 100 MHz | one RTL lane is 1,272 LUTs, so four are about 5,100 (an estimate). The stand-in overlay uses 11.6% of LUTs | on track |
| Correctness | corner + 10k, one response per batch | the four-lane kernel passes corner and 10k in Vitis csim and XSI, alone and inside the memory-mapped top; corner and rand1k pass at every other level built | met in simulation; board pending |

## 7. Reproducing the results

You need Vitis and Vivado 2026.1 on `PATH`, and the course's `hwdesign` checkout with its
`.venv` (Waveflow) at `~/hwdesign`. To use other locations, set `HWDESIGN` or `WAVEFLOW_PY`. Run
the Python scripts with that environment's Python. Every script writes only to `build/`.

| What | Command | Pass looks like |
|---|---|---|
| RTL regression (array and lane, corner and rand1k) | `verif/rtl/run_all.sh` | `run_all: PASSED` |
| One RTL test | `verif/rtl/run_xsim.sh lane build/vectors/corner` | |
| Lane out of context, 100/200/250 MHz → `eval/lane_ooc.md` | `eval/ooc/run_lane_ooc.sh` | |
| Blackbox flow: stub, then the real lane | `python hls/bb_stub/bb_build.py --lane stub`<br>`python hls/bb_stub/bb_build.py --lane rtl --vec build/vectors/rand1k` | `results/summary.json` all pass |
| Bring-up kernel: csim, synthesis, XSI | `python board/bringup/bringup_build.py --set rand1k --set perf_small` | `bringup_build: PASSED` |
| Golden model, edlib check, vectors | `pytest model/`; `python model/gen_vectors.py` | `7 passed` |
| HLS kernel: lanecheck, csim, synthesis, XSI | `python hls/bitap_build.py --lanes 4 --set corner --set rand10k` (`--lane rtl` for the RTL lane; `--sim host --through verify_csim` without Vitis) | `bitap_build: PASSED` |
| XSI timing → `eval/timing_sim.md` | `python hls/timing_sim.py hls_L4 rtl_L4` (after XSI with `--xsi-set bj:perf_small`) | |
| Software baseline (A53, x86) | `python3 eval/baseline/bitap_baseline.py --pairs 100000` | `BASELINE: PASS` |
| Kernel inside the memory-mapped top | `python board/bitap/mm_build.py --verilog <syn/verilog> --top <top> --set corner` | `mm_build: PASSED` |
| Host code against a simulated board | `python board/bitap/mock_board.py` | `BOARD BITAP: PASS` |
| Overlay (XSI gate, then bitstream) | `board/bitap/build_overlay.sh [<syn/verilog> <top>]` | timing met |
| On the KV260 | [board/README.md](board/README.md) §5 | `BOARD BITAP: PASS` |

## 8. Repository map

| Path | Contents | Docs |
|---|---|---|
| [plans/](plans/) | [initial plan](plans/initial_plan.md) (IP definition, architecture, interfaces), [execution plan](plans/execution_plan.md) (steps, cut-offs), status of steps [1](plans/step1_status.md), [2](plans/step2_status.md), [3](plans/step3_status.md) and [4](plans/step4_status.md) | |
| [model/](model/) | the golden model, its edlib test, the vector generator | [docs/interfaces.md](docs/interfaces.md) §5 |
| [schema/](schema/) | `bitap_schema.py`: every message as a Waveflow schema | [docs/interfaces.md](docs/interfaces.md) |
| [vectors/](vectors/) | step 1's corner and rand1k sets (rand10k, rand100k regenerated) | [docs/interfaces.md](docs/interfaces.md) §5 |
| [hls/kernel/](hls/kernel/), [hls/bitap_build.py](hls/bitap_build.py) | the HLS kernel `bitap_kernel`: tasks, HLS lane, testbenches; build, csim, synthesis, XSI | [plans/step3_status.md](plans/step3_status.md) |
| [hls/host_sim/](hls/host_sim/) | a g++ model of `hls::stream`/`hls::task` for checking the kernel without Vitis | [hls_stream.h](hls/host_sim/hls_stream.h) |
| [eval/baseline/](eval/baseline/) | the software baseline: C, NumPy and edlib on the board's throughput batches | [bitap_baseline.py](eval/baseline/bitap_baseline.py) |
| [rtl/](rtl/) | the systolic lane (`bitap_pkg.sv`, `bitap_pe.sv`, `bitap_array.sv`, `bitap_lane.sv`), its blackbox wrapper `bitap_lane_rtl.v`, and the board top `bitap_mmqueue.v` | [rtl/README.md](rtl/README.md) |
| [verif/rtl/](verif/rtl/) | xsim testbenches for the array and the lane, the interim vector generator, `run_all.sh` | [rtl/README.md](rtl/README.md#tests-verifrtl-xsim) |
| [hls/lane_rtl/](hls/lane_rtl/) | the RTL lane's HLS blackbox description and C model | [hls/lane_rtl/README.md](hls/lane_rtl/README.md) |
| [hls/bb_stub/](hls/bb_stub/) | the three-task design that proves the blackbox flow | [hls/lane_rtl/README.md](hls/lane_rtl/README.md) |
| [board/bringup/](board/bringup/) | the stand-in kernel with the final external interface | [board/bringup/README.md](board/bringup/README.md) |
| [board/bitap/](board/bitap/) | block design Tcl, overlay build, XSI tests of the kernel and memory-mapped top, mock board, report generator | [board/README.md](board/README.md) |
| [board/](board/) | `bitap_host.py`, `bitap_jobs.py` (packing, commands, batch golden, vector sets), notebook | [board/README.md](board/README.md) |
| [board/hist_mmqueue/](board/hist_mmqueue/) | the course's histogram overlay, rebuilt for the K26 as a board pipe-cleaner | [board/README.md](board/README.md) §2 |
| [eval/](eval/) | out-of-context scripts and [eval/lane_ooc.md](eval/lane_ooc.md) | |
| [slides/](slides/) | the plan presentation and its talking points | |

Planned, from step 5: `results.md`.

## 9. Open items

From [plans/execution_plan.md](plans/execution_plan.md), with its cut-offs:
- **Step 1:** done. The RTL tests should rerun on `vectors/` (`verif/rtl/run_all.sh`).
- **Step 3:** done for the HLS lane (Vitis csim, synthesis, XSI on corner and 10k,
  `eval/timing_sim.md`). Post-synthesis LUT/FF/fmax of the kernel still to record.
- **Step 4:** swap in the RTL lane (`LANE_RTL`) and rerun XSI. Then build the overlay, run it on
  the KV260 for correctness and pairs/s (n ∈ {64, 128}, K ∈ {0, 7}), run the A53 software
  baseline, and write `eval/board_results.md` and `eval/board_impl.md`
  ([plans/step4_status.md](plans/step4_status.md) has the runbook).
- **Step 5:** compare the HLS one-cycle lane with the RTL systolic lane on the K26 (LUT, FF and
  fmax at K = 7), and write `results.md`.
- **Resource budget:** set a per-design number tighter than "fits the K26".

## 10. Credits

- The RTL array is adapted from GenASM-N16 (Srijan Gupta, commit `ab84cfa`). Each file's header
  names its source.
- The array testbench and its scoreboard are adapted from Lixuan Xu's `tb_dc_array`, credited in
  [verif/rtl/bitap_tb_pkg.sv](verif/rtl/bitap_tb_pkg.sv).
- The memory movers and the memory-mapped queues come from the course's Waveflow library. The
  memory-mapped top and the board flow are adapted from the course's histogram demo.
