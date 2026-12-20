# Results: Bitap edit-distance filter IP on the KV260

ECE-GY 6463 project, Siddh Javeri and Srijan Gupta. This page is the summary for grading: what the IP
is, how it is built, what was measured, and the file behind each number. The [README](README.md) has
the full design description and the commands to reproduce everything (section 7).

**In one paragraph.** The IP is a pre-alignment filter for DNA read mapping. For each (read, reference
window) pair, up to 128 bases each, it computes the smallest edit distance of the whole read against
any substring of the window, capped at a threshold K ≤ 7, and the leftmost start of a best match. It is
a free-running Vitis HLS kernel, `bitap_kernel`, with four parallel lanes. Each lane evaluates the
bit-parallel Bitap recurrence for all K+1 distances at one reference base per cycle. Two lane designs
were built and measured: (a) an HLS lane that computes all levels in one cycle, and (c) an RTL systolic
lane with one level per processing element. In simulation at 100 MHz the four-lane kernel filters
**3.12 M pairs/s at n = 128** (target met) and **5.86 M pairs/s at n = 64** (target 6.25 M: 6% short).
Every result word is bit-exact against the golden model on the corner set and 10,000 random pairs, at
every level from the RTL array up to the kernel inside its memory-mapped shell. The four-lane kernel
with RTL lanes uses **23,999 LUTs (20.5% of the K26)**. Board runs are pending (Open Items).

![Kernel throughput](eval/plots/throughput.png)

## 1. Interface

**Boundary.** The host (the KV260's A53, or a read mapper's seeding stage) packs read and window pairs
into DDR, sends one command per batch, and reads back one 32-bit result word per pair. The IP does
only the filtering: per pair it reads 64 bytes, writes 4 bytes, and does n × (K+1) 128-bit bit-vector
steps. That is a compute-bound kernel with tiny I/O, a good fit for a streaming FPGA datapath. Batching
amortizes command overhead, and because the kernel is free-running behind queues, the host can keep
several batches in flight. Full tables: [docs/interfaces.md](docs/interfaces.md) (agreed and frozen);
message layouts are generated from [schema/bitap_schema.py](schema/bitap_schema.py).

| Port | Type | Carries |
|---|---|---|
| `s_cmd` | AXI4-Stream, 32-bit | `BitapCmd`, 5 words: `job_id`, `pair_addr`, `res_addr`, `num_pairs`, `m \| n<<8 \| K<<16` |
| `m_axi gmem0` | AXI4 master | reads pair records: 16 words each, 2 bits per base, read then window |
| `m_axi gmem1` | AXI4 master | writes one result word per pair: `dist` [3:0], `pass` [4], `start` [14:8] |
| `s_done` | AXI4-Stream, 32-bit | `BitapResp`, 2 words: `job_id`, `status` (`OK` / `BAD_PARAMS`), sent after the batch's last result is in memory |
| control | `ap_ctrl_none` | free-running; responses in command order |

A batch with m or n outside 1..128, or K > 7, is refused: no memory traffic and one `BAD_PARAMS`
response. On the board, [rtl/bitap_mmqueue.v](rtl/bitap_mmqueue.v) puts Waveflow's memory-mapped
queues in front of `s_cmd`/`s_done`, and [board/bitap_host.py](board/bitap_host.py) drives them from
Python ([board/README.md](board/README.md)).

## 2. Design

```
s_cmd → Control → read mover (gmem0) → Pair Dispatcher ─┬→ lane 0 ┐
                                                         ├→ lane 1 ├→ Result Collector → write mover (gmem1) → Response → s_done
            descriptor, framed behind each command ─────┼→ lane 2 │
                                                         └→ lane 3 ┘
   lane l:  Mask Generator → Step Sequencer → lane (HLS or RTL) → Match Tracker
```

Concurrent `hls::task`s joined by FIFOs, in the course's `hist_pipeline` pattern
([hls/kernel/](hls/kernel/), [README](README.md) section 3). The design choices that matter:

- **Overlapped batches.** A descriptor travels in front of each batch through Waveflow's framed
  memory movers, so reading batch b+1, filtering b and writing b−1 overlap. Refused and empty
  batches take the same path with zero pairs, so responses stay in order with no special cases.
- **Four lanes, round robin.** Pair p goes to lane p mod 4 and its result is collected in the same
  order, so no reorder buffer is needed. With 16-word records on a 32-bit bus, four lanes balance the
  read rate at n = 64.
- **One token per cycle across pair boundaries.** The Step Sequencer and Match Tracker each loop over
  all of a lane's pairs in a batch as one flattened loop, so every loop in the kernel reaches II = 1
  ([eval/kernel_ooc.md](eval/kernel_ooc.md), "Loops").
- **Cheap masks.** One 256-bit shifter builds all four pattern masks per read (the read reversed and
  shifted down by 128 − m bases), instead of four variable-width shifts.
- **The level-m rule.** Level m always matches, so a lane computes only levels 0..min(K, m−1) and the
  tracker fills in the rest. This keeps the per-token message small and lets short reads skip levels.

### Design option measured: the two lanes

Both lanes have the same ports and produce identical hit words on every vector; `LANE_RTL` selects
which one each lane task runs.

| | (a) HLS one-cycle lane | (c) RTL systolic lane | Source |
|---|---|---|---|
| How | all 8 levels in one cycle per base | 8 PEs, one level each, pipelined | [bitap_lane_hls.cpp](hls/kernel/bitap_lane_hls.cpp), [rtl/bitap_lane.sv](rtl/bitap_lane.sv) |
| LUTs per lane, in the kernel with its input FIFO | 2,755 | **1,356** | [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| Registers per lane, in the kernel | **1,009** | 3,047 | [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| Four-lane kernel, post-route at 100 MHz | 29,587 LUTs, fmax 130.4 MHz | **23,999 LUTs**, fmax 134.6 MHz | [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| Cycles per pair in the kernel (n = 64 / 128) | 17.1 / 32.0 | 17.1 / 32.0 | [eval/timing_sim.md](eval/timing_sim.md) |
| Latency, token to hit word | 2 cycles | 11 cycles | [eval/kernel_ooc.md](eval/kernel_ooc.md), [rtl/README.md](rtl/README.md) |
| fmax alone, out of context (best run) | **pending** | **315.8 MHz** | [eval/lane_compare.md](eval/lane_compare.md), [eval/lane_ooc.md](eval/lane_ooc.md) |

![The two lanes](eval/plots/lanes.png)

At the kernel's 100 MHz both lanes give the same throughput, and neither limits the clock. In both
kernels the worst path is in the Step Sequencer and caps the kernel near 130 MHz. The RTL lane does
the same work with half the LUTs, at the cost of three times the registers (each PE holds its own R and
old R), and it has the clock headroom to go faster once the sequencer path is pipelined. **The board
overlay uses the RTL lane (`rtl_L4`).**

![Where the kernel's LUTs go](eval/plots/kernel_luts.png)

## 3. Targets

Targets from [README](README.md) section 4 (from the initial and execution plans).

| Target | Spec | Measured | Verdict | Source |
|---|---|---|---|---|
| Correctness | every result word equals the golden model's on the corner set and 10k random pairs; one response per batch, in order | bit-exact on corner (81 batches, 198 pairs) and rand10k (500 batches, 10,000 pairs) for both kernels, in Vitis csim and XSI, alone and inside the memory-mapped shell | **PASS** (simulation) | [eval/evidence/hls/](eval/evidence/hls/), [eval/evidence/xsi/](eval/evidence/xsi/), [hls/lane_rtl/README.md](hls/lane_rtl/README.md) |
| Clock | 100 MHz on the K26 | both four-lane kernels close timing out of context: WNS +2.571 ns (RTL lane), +2.332 ns (HLS lane) | **PASS** (kernel); full overlay pending | [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| Lane throughput | 1 base per cycle (II = 1), any K ≤ 7 | RTL lane reads every cycle; HLS lane's `TOKENS` and every other loop II = 1 | **PASS** | [rtl/README.md](rtl/README.md), [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| Lane latency | ≤ 12 cycles | RTL 11 (fixed), HLS 2 | **PASS** | [rtl/README.md](rtl/README.md), [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| Kernel throughput, n = 128 | ≤ 32 cycles per pair (3.12 M pairs/s) | 32.0 (3.12 M pairs/s) | **PASS** | [eval/timing_sim.md](eval/timing_sim.md) |
| Kernel throughput, n = 64 | ≤ 16 cycles per pair (6.25 M pairs/s) | 17.1 (5.86 M pairs/s) | **FAIL** (7% over; Open Items) | [eval/timing_sim.md](eval/timing_sim.md) |
| Resources | fits the K26 at 100 MHz | 23,999 LUTs (20.5%), 28,616 registers (12.2%), 0.5 BRAM, 16 DSP | **PASS** | [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| Design options | HLS lane against RTL lane: LUTs, registers, fmax | in-kernel LUTs and registers measured; HLS lane's fmax alone pending | **PARTIAL** | [eval/kernel_ooc.md](eval/kernel_ooc.md), [eval/lane_compare.md](eval/lane_compare.md) |
| On the board | correctness and pairs/s on the KV260; A53 baseline | not run yet | **PENDING** | [plans/step4_status.md](plans/step4_status.md) |

## 4. Verification

Every testbench compares every output against values from the golden model, so a missing, extra or
wrong output fails. The golden model ([model/bitap_golden.py](model/bitap_golden.py)) is checked
against edlib's infix edit distance and leftmost start on 30,000 random pairs. The vectors
([model/gen_vectors.py](model/gen_vectors.py), [vectors/](vectors/)) include the plan's corner list:
m = 1, n = 1, m = n = 128, n < m, K = 0 and 7, m ≤ K, exact matches, no match, ties between starts,
refused batches (m or n = 0 or 129, K = 8), empty batches and every 16-base word boundary.

| Level | Testbench | What it checks | Result | Source |
|---|---|---|---|---|
| Golden model | `pytest model/` | edlib on 30,000 pairs + every corner pair; token/hit layouts against `bitap_pkg.sv` and the schema; packing against the board host's | **PASS**, 7 tests | [model/test_bitap.py](model/test_bitap.py), [plans/step1_status.md](plans/step1_status.md) |
| RTL array | `tb_bitap_array.sv`, xsim | every PE's R and old R for every (pair, base, level), every hit word, random bubbles | **PASS**, corner + rand1k (336,681 R values); 4 injected bugs caught | [rtl/README.md](rtl/README.md) |
| RTL lane | `tb_bitap_lane.sv`, xsim | every hit word in 6 modes: full rate (latency exactly 11), bubbles, 50%/90% backpressure, long stalls, clock enable | **PASS**, all modes, both sets; 3 injected bugs caught | [rtl/README.md](rtl/README.md) |
| Lane tasks (HLS) | `tb_lane_tasks.cpp` (`--through lanecheck`) | Mask Generator → Step Sequencer → lane → Tracker: every token, hit word and result | **PASS**, bit-identical on corner, rand1k, rand10k (630,160 tokens), both lanes | [plans/step3_status.md](plans/step3_status.md) |
| Kernel, C sim | `tb_bitap_kernel.cpp`, Vitis csim | every result word, untouched memory, one response per batch, all commands queued at once | **PASS**, both kernels, corner + rand10k | [eval/evidence/hls/](eval/evidence/hls/) |
| Kernel, RTL | XSI (`tb_xsi_bitap_kernel.cpp`) | the synthesized RTL, same checks | **PASS**, both kernels, corner, rand10k, perf_small | [eval/evidence/xsi/](eval/evidence/xsi/) |
| Kernel in its shell | XSI (`tb_xsi_bitap_mmqueue.cpp`) | inside `bitap_mmqueue.v` with a host model; commands back to back and 2,000 cycles apart | **PASS**, both kernels, every set | [eval/evidence/xsi/](eval/evidence/xsi/), [plans/step4_status.md](plans/step4_status.md) |
| Host code | `mock_board.py` | `bitap_host.py` against a simulated board; injected faults reported as FAIL without hanging | **PASS** | [board/README.md](board/README.md) |
| Board | `bitap_host.py` on the KV260 | corner, rand10k, rand100k; pairs/s | **PENDING** | [plans/step4_status.md](plans/step4_status.md) |

Before the Vitis runs, the task network was also checked with g++ against a threaded model of
`hls::task` whose FIFOs block at their declared depth ([hls/host_sim/](hls/host_sim/)), with three
injected bugs (wrong tie-break, a dropped response, a mis-dealt pair), each caught.

## 5. Assumptions

- Reads and windows are 1–128 bases over {A, C, G, T} (2 bits per base; no `N`), and K ≤ 7. A batch
  has one (m, n, K); the host groups pairs by length.
- Addresses in commands are 32-bit word offsets; the host flushes its caches around each batch
  ([board/bitap_host.py](board/bitap_host.py)).
- `start` is the leftmost start of a best match, as in edlib's infix mode; `dist` saturates at K+1.
- Throughput numbers come from XSI with Waveflow's memory model, not the KV260's DDR; board pairs/s
  are pending.
- Out-of-context runs put 0 ns delays on every port. The small negative hold slack from input ports
  (−0.130 ns) is an artifact of those constraints, not of the design ([eval/lane_ooc.md](eval/lane_ooc.md)).
- HLS resource estimates overstate LUTs (103,710 estimated against 29,587 after implementation for
  the HLS-lane kernel); every resource number quoted above is post-route.

## 6. Open Items

| Item | Why it matters | Next step | Owner |
|---|---|---|---|
| n = 64 throughput: 17.1 cycles per pair, target 16 | the one FAIL in Targets | the lanes reach n/4 exactly at n = 128, so the extra cycle is likely in the read mover's bursts; check the XSI waveform at the record boundaries, then widen the read bus to 64 bits or lengthen bursts | Siddh |
| HLS lane's fmax alone | completes the design-option comparison | `python eval/ooc/hls_lane_ooc.py` (Vitis + Vivado, 10/5/4 ns) → [eval/lane_compare.md](eval/lane_compare.md) | Siddh |
| Board runs | correctness and pairs/s on hardware, A53 baseline | overlay from `rtl_L4`, then `bitap_host.py` and `eval/baseline/bitap_baseline.py` on the KV260 ([plans/step4_status.md](plans/step4_status.md)) | Srijan |
| Step Sequencer path caps both kernels at ~130 MHz | limits clock headroom | register the `base[i]` select before the token FIFO | open |

## 7. Run History

| Date | What |
|---|---|
| 12-17 | RTL systolic lane: array and lane testbenches pass on interim vectors; lane out of context 315.8 MHz, 1,272 LUTs; RTL lane runs as a Vitis HLS blackbox (csim, synthesis, XSI) |
| 12-18 | Board path built with a stand-in kernel: memory-mapped shell, XSI host-model test, block design and bitstream, host code, mock board |
| 12-19 | Golden model and edlib test; vector sets; schema; `docs/interfaces.md`. HLS kernel written and checked with g++; Vitis csim passed; synthesis first stopped on stream arrays in the task region (HLS 214-389) and passed with named per-lane FIFOs; XSI passed with the HLS lane (17.1 / 32.0 cycles per pair) |
| 12-19 | RTL lane swapped into all four lanes; four-lane synthesis needed one blackbox copy per lane; XSI passed, same cycles per pair; both kernels implemented out of context at 100 MHz |
| 12-20 | Lane comparison script, plots and this page |
