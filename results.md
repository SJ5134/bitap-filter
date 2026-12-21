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
with RTL lanes uses **23,999 LUTs (20.5% of the K26)**. **On the KV260** every result is correct on
the corner set, 10,000 and 100,000 random pairs. It filters **3.90 M pairs/s at n = 64 and 2.08 M
at n = 128**, exactly the simulated cycles per pair at what appears to be a 66.7 MHz PL clock
(section 3, "On the board"). Measured on the board, that is **12× to 37× faster** than the same
bit-parallel algorithm in C on one of the board's A53 cores, and 2.4× to 8.4× faster than one core
of a 2.2 GHz Xeon (section 3, "Against a CPU"). Every result here rebuilds from a fresh clone with the
README's commands ([eval/fresh_clone.md](eval/fresh_clone.md)).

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
| Latency, token to hit word | 2 cycles at 100 MHz (Vitis pipelines it to 4 at 250 MHz) | 11 cycles | [eval/lane_compare.md](eval/lane_compare.md), [rtl/README.md](rtl/README.md) |
| fmax alone, out of context (best run, 4 ns target) | **323.9 MHz** | 315.8 MHz | [eval/lane_compare.md](eval/lane_compare.md), [eval/lane_ooc.md](eval/lane_ooc.md) |
| LUTs / registers alone, same run | 2,436 / 1,577 | **1,272** / 3,047 | [eval/lane_compare.md](eval/lane_compare.md) |

![The two lanes](eval/plots/lanes.png)

**Speed does not separate the two lanes; area does.**
- **Speed.** Alone, both reach about 320 MHz: 323.9 MHz for the HLS lane and 315.8 MHz for the RTL
  lane. The "one-cycle" HLS lane is not one cycle at a tight clock: Vitis pipelines it deeper as the
  target tightens (2 cycles at 100 MHz, 4 at 250 MHz), while keeping II = 1.
- **The kernel's clock.** At the kernel's 100 MHz both lanes give the same throughput, and neither
  limits the clock. In both kernels the worst path is in the Step Sequencer, which caps the kernel
  near 130 MHz.
- **Area.** The RTL lane does the same work with half the LUTs in the kernel (1,356 against 2,755
  per lane, counting its input FIFO), at the cost of three times the registers (each PE holds its
  own R and old R). LUTs are the scarcer resource here: the kernel uses 20.5% of the K26's LUTs and
  12.2% of its registers. So the RTL lane leaves more room for more lanes.

**The board overlay uses the RTL lane (`rtl_L4`).**

![Where the kernel's LUTs go](eval/plots/kernel_luts.png)

## 3. Targets

Targets from [README](README.md) section 4 (from the initial and execution plans).

| Target | Spec | Measured | Verdict | Source |
|---|---|---|---|---|
| Correctness | every result word equals the golden model's on the corner set and 10k random pairs; one response per batch, in order | bit-exact on corner (81 batches, 198 pairs) and rand10k (500 batches, 10,000 pairs) for both kernels, in Vitis csim and XSI, alone and inside the memory-mapped shell; on the KV260, the RTL-lane kernel on corner, rand10k and rand100k | **PASS** (simulation and board) | [eval/evidence/hls/](eval/evidence/hls/), [eval/evidence/xsi/](eval/evidence/xsi/), [hls/lane_rtl/README.md](hls/lane_rtl/README.md) |
| Clock | 100 MHz on the K26 | the KV260 overlay with the RTL-lane kernel: WNS +3.727 ns, WHS +0.010 ns. The kernels alone, out of context: WNS +2.571 ns (RTL lane), +2.332 ns (HLS lane). On the board the PL clock appears to have run at 66.7 MHz (section 3, "On the board") | **PASS** (timing closure) | [eval/board_impl.md](eval/board_impl.md), [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| Lane throughput | 1 base per cycle (II = 1), any K ≤ 7 | RTL lane reads every cycle; HLS lane's `TOKENS` and every other loop II = 1 | **PASS** | [rtl/README.md](rtl/README.md), [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| Lane latency | ≤ 12 cycles | RTL 11 (fixed), HLS 2 | **PASS** | [rtl/README.md](rtl/README.md), [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| Kernel throughput, n = 128 | ≤ 32 cycles per pair (3.12 M pairs/s) | 32.0 (3.12 M pairs/s) | **PASS** | [eval/timing_sim.md](eval/timing_sim.md) |
| Kernel throughput, n = 64 | ≤ 16 cycles per pair (6.25 M pairs/s) | 17.1 (5.86 M pairs/s) | **FAIL** (7% over; Open Items) | [eval/timing_sim.md](eval/timing_sim.md) |
| Resource budget | the whole design on the board uses ≤ 75% of each K26 PL resource: 87,840 LUTs, 175,680 registers, 108 BRAM tiles, 936 DSPs (team budget, set 12-20, so a quarter of each resource stays free for place and route) | the overlay: 26,899 LUTs (23.0%), 31,777 registers (13.6%), 0.5 BRAM tile, 16 DSPs; the kernel inside it is 23,996 LUTs | **PASS** (31% of the LUT budget) | [eval/board_impl.md](eval/board_impl.md), [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| Design options | HLS lane against RTL lane: LUTs, registers, fmax | both lanes alone at 10, 5 and 4 ns, and inside the four-lane kernel: fmax 323.9 against 315.8 MHz; 2,755 against 1,356 LUTs per lane in the kernel | **DONE** | [eval/lane_compare.md](eval/lane_compare.md), [eval/kernel_ooc.md](eval/kernel_ooc.md) |
| On the board | correctness and pairs/s on the KV260; A53 baseline | correct on corner, rand10k and rand100k; 3.90 M pairs/s (n = 64) and 2.08 M (n = 128), which is XSI's cycles per pair at about 66.7 MHz; A53 baseline run | **PASS** (correctness, cycles per pair); pairs/s at the board's apparent 66.7 MHz, not 100 MHz | [eval/board_results.md](eval/board_results.md), [board/README.md](board/README.md) §6 |

### Where the time goes

Each stage's steady-state cost in cycles per pair of the whole kernel. A per-lane stage serves one
pair in four, so it counts n/4. The rates are the loops' II and trip counts from the synthesis
reports ([eval/evidence/hls/rtl_L4/loops/](eval/evidence/hls/rtl_L4/loops/), summarized in
[eval/kernel_ooc.md](eval/kernel_ooc.md), "Loops"). The measured period is from XSI
([eval/timing_sim.md](eval/timing_sim.md)).

| Stage | Work per pair | Loop, II | n = 64 | n = 128 |
|---|---|---|---|---|
| Read mover (`gmem0`) | 16 record words | `A2S`, II 1 | 16 | 16 |
| Pair Dispatcher | 16 record words in, a read and a reference out | `WORDS`, II 1 | 16 | 16 |
| Mask Generator, × 4 | one mask table | `PAIRS`, II 1 | 0.25 | 0.25 |
| Step Sequencer, × 4 | n step tokens | `STEPS`, II 1 | 16 | 32 |
| Lane, × 4 | n tokens in, n hit words out | one token per cycle (HLS: `TOKENS`, II 1) | 16 | 32 |
| Match Tracker, × 4 | n hit words | `HITS`, II 1 | 16 | 32 |
| Result Collector | one result word | `RESULTS`, II 1 | 1 | 1 |
| Write mover (`gmem1`) | one result word | `S2A`, II 1 | 1 | 1 |
| Control, Response | once per batch of 2,000 pairs | – | ≈ 0 | ≈ 0 |
| **Slowest stage** | | | **16** (read side and lanes tie) | **32** (lanes) |
| Sum of all stages | | | 82 | 130 |
| **Measured period** (XSI, `perf_small`) | | | **17.1** | **32.0** |

The measured period matches the slowest stage, not the sum of the stages, so the stages overlap.
At n = 128 the lanes are the bottleneck, and the kernel runs at exactly their rate. At n = 64 the
read side and the lanes both need 16 cycles per pair, and the measured 17.1 is 7% over. With two
stages at the limit, a bubble on either side costs throughput (Open Items). The one change most
likely to raise throughput at n = 64 is a wider read path: a 64-bit `gmem0` and Dispatcher, at 8
cycles per pair. That would leave the lanes (n/4) as the only bound.

### Latency

Cycles from the host writing a command into the queue to the host reading its response, in XSI
with commands 2,000 cycles apart, so each batch runs alone ([eval/timing_sim.md](eval/timing_sim.md)).
m and K do not change it.

| Batch | HLS lane (`hls_L4`) | RTL lane (`rtl_L4`) |
|---|---|---|
| refused, or empty | 45 | 45 |
| 1 pair, n = 64 | 126 | 136 |
| 1 pair, n = 128 | 190 | 200 |
| 5 pairs, n = 128 | 319 | 329 |
| 17 pairs, n = 96 | 543 | 553 |

- **One pair** takes 62 + n cycles with the HLS lane and 72 + n with the RTL lane, on every
  one-pair batch of the corner set. That is 2.0 µs at n = 128 and 100 MHz.
- **The RTL lane's 10 extra cycles** are its deeper pipeline (11 cycles against 2). They are paid
  once per batch, not per pair: both kernels have the same cycles per pair (section 2).
- **Pairs of one lane** follow each other: 5 pairs at n = 128 put two pairs in lane 0, so they take
  about 2n more than the fixed part.

### On the board

The KV260, Ubuntu 22.04.4 and PYNQ 3.0.1, on Sun 12/20 (runs and records:
[board/README.md](board/README.md) sections 4 to 8; tables: [eval/board_results.md](eval/board_results.md),
from [eval/evidence/board/](eval/evidence/board/)):
- **Pipe-cleaner (the course's `hist_mmqueue`):** `BOARD HIST: PASS`.
- **Bring-up overlay:** `BOARD BITAP: PASS` on corner and rand10k.
- **The RTL-lane kernel:** `BOARD BITAP: PASS` on corner (35 batches), rand10k (100 batches,
  10,000 pairs) and rand100k (100 batches, 100,000 pairs). Every result word, the untouched memory
  and one response per batch were checked.

Throughput, one 100,000-pair batch at a time (median of three runs), against XSI:

| Kernel | n | Board: M pairs/s | Board: ns per pair | XSI: cycles per pair | Board ÷ (XSI cycles at 100 MHz) | Board time in cycles at 66.67 MHz |
|---|---|---|---|---|---|---|
| `rtl_L4` | 64 | **3.896** | 256.7 | 17.1 | 1.50 | 17.1 |
| `rtl_L4` | 128 | **2.076** | 481.7 | 32.0 | 1.50 | 32.1 |
| bring-up | 64 | 0.757 | 1,321.7 | 88 | 1.50 | 88.1 |
| bring-up | 128 | 0.438 | 2,281.7 | 152 | 1.50 | 152.1 |

K = 0 and K = 7 give the same times on the board, as in XSI. The board is 1.50–1.51× slower than
XSI at 100 MHz at all eight points, for both kernels:
- **Not the memory side.** A memory limit would slow the memory-bound point (`rtl_L4` at n = 64)
  much more than the compute-bound ones (`rtl_L4` at n = 128, the bring-up kernel).
- **The clock.** The board's times are XSI's cycle counts at 66.67 MHz, within 1%.
- **So** the hardware ran exactly the cycles the simulation predicts, but the PL clock appears to
  have been about 66.7 MHz, not the 100 MHz in the overlay's `.hwh`. **The clock was not read on the
  board, so this is an inference.** [board/README.md](board/README.md) §6 gives the commands to read
  it and to set 100 MHz. At 100 MHz the board should reach XSI's 5.86 M and 3.12 M pairs/s.

### Against a CPU

The board's throughput batches (100,000 pairs per point, m = n), filtered on one CPU core by
[eval/baseline/bitap_baseline.py](eval/baseline/bitap_baseline.py):
- one of the KV260's own Arm Cortex-A53 cores ([eval/baseline/a53.json](eval/baseline/a53.json));
- one core of the ecs04 server, an Intel Xeon Gold 6338N at 2.2 GHz
  ([eval/baseline/x86_ecs04.json](eval/baseline/x86_ecs04.json)).

Every result of every method is checked against the golden model. The kernel's column is measured
on the KV260 ([eval/board_results.md](eval/board_results.md)). At the simulated 100 MHz
([eval/timing_sim.md](eval/timing_sim.md)) every kernel figure, and every ratio, would be 1.5× higher.

| n | K | Kernel on the KV260 | A53: C, 1 core | Xeon: C, 1 core | Xeon: edlib (infix), 1 core | Kernel ÷ A53 | Kernel ÷ fastest Xeon method |
|---|---|---|---|---|---|---|---|
| 64 | 0 | 3.90 M pairs/s | 0.31 M | 1.65 M | 0.38 M | **12.4×** | **2.4×** |
| 64 | 7 | 3.90 M | 0.11 M | 0.47 M | 0.37 M | **35.3×** | **8.3×** |
| 128 | 0 | 2.08 M | 0.16 M | 0.84 M | 0.26 M | **13.0×** | **2.5×** |
| 128 | 7 | 2.08 M | 0.056 M | 0.23 M | 0.25 M | **37.3×** | **8.4×** |

![Kernel against the CPU](eval/plots/baseline.png)

The kernel's rate does not depend on K, because each lane computes all eight levels at every base.
The C code computes K + 1 levels per base, so its rate falls as K grows. At n = 128 and K = 7,
edlib overtakes it on the Xeon (0.25 M against 0.23 M pairs/s). edlib was not installed on the
board, and NumPy is slower than C on both CPUs (the JSON files). This compares one kernel with one
CPU core; the C baseline is single-threaded.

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
| Host code | `mock_board.py` | `bitap_host.py` against a simulated board; injected faults reported as FAIL without hanging. Also the built overlay directory for `rtl_L4`, with its own host code and vectors | **PASS**; the `rtl_L4` overlay on corner, rand10k and perf (4 × 100,000 pairs), 12-20 | [board/README.md](board/README.md) §6 |
| Board | `bitap_host.py` on the KV260 | the same checks as XSI on corner, rand10k and rand100k: every result word, untouched memory, one response per batch; pairs/s | **PASS**, all three sets (12-20); the pipe-cleaner and the bring-up overlay pass too | [eval/board_results.md](eval/board_results.md), [board/README.md](board/README.md) |

Before the Vitis runs, the task network was also checked with g++ against a threaded model of
`hls::task` whose FIFOs block at their declared depth ([hls/host_sim/](hls/host_sim/)), with three
injected bugs (wrong tie-break, a dropped response, a mis-dealt pair), each caught.

## 5. Assumptions

- Reads and windows are 1–128 bases over {A, C, G, T} (2 bits per base; no `N`), and K ≤ 7. A batch
  has one (m, n, K); the host groups pairs by length.
- Addresses in commands are 32-bit word offsets; the host flushes its caches around each batch
  ([board/bitap_host.py](board/bitap_host.py)).
- `start` is the leftmost start of a best match, as in edlib's infix mode; `dist` saturates at K+1.
- The cycles-per-pair targets are judged in XSI, with Waveflow's memory model. On the KV260 the
  kernel takes the same cycles per pair, at a PL clock that appears to be 66.7 MHz (section 3,
  "On the board").
- Out-of-context runs put 0 ns delays on every port. The small negative hold slack from input ports
  (−0.130 ns) is an artifact of those constraints, not of the design ([eval/lane_ooc.md](eval/lane_ooc.md)).
- HLS resource estimates overstate LUTs (103,710 estimated against 29,587 after implementation for
  the HLS-lane kernel); every resource number quoted above is post-route.

## 6. Open Items

| Item | Why it matters | Next step | Owner |
|---|---|---|---|
| n = 64 throughput: 17.1 cycles per pair, target 16 | the one FAIL in Targets | the lanes reach n/4 exactly at n = 128, so the extra cycle is on the read side. `gmem0`'s longest read burst is 16 beats (the Vitis default, `MAX_READ_BURST_LENGTH = 16` in the generated RTL), exactly one pair record, and 17.0–17.1 cycles per pair is 16 plus one: consistent with one idle cycle per burst (not yet seen in a waveform). Next: `max_read_burst_length=256` on `gmem0` ([bitap_kernel.cpp:62](hls/kernel/bitap_kernel.cpp#L62)) and rerun XSI, or widen the read bus to 64 bits | Siddh |
| The board's PL clock | the board ran at about 66.7 MHz (inferred), so its pairs/s are two thirds of what the design does at its 100 MHz timing | on the board, read `Clocks.fclk0_mhz` after loading the overlay; set it to 100 and rerun the perf sets ([board/README.md](board/README.md) §6) | Srijan (needs the board) |
| Step Sequencer path caps both kernels at ~130 MHz | limits clock headroom | register the `base[i]` select before the token FIFO | open |
| `v1.0` tag | the submitted version | tag main once this page's commit is merged; the fresh-clone check is done ([eval/fresh_clone.md](eval/fresh_clone.md)) | both, Mon 12/21 |

## 7. Run History

| Date | What |
|---|---|
| 12-17 | RTL systolic lane: array and lane testbenches pass on interim vectors; lane out of context 315.8 MHz, 1,272 LUTs; RTL lane runs as a Vitis HLS blackbox (csim, synthesis, XSI) |
| 12-18 | Board path built with a stand-in kernel: memory-mapped shell, XSI host-model test, block design and bitstream, host code, mock board |
| 12-19 | Golden model and edlib test; vector sets; schema; `docs/interfaces.md`. HLS kernel written and checked with g++; Vitis csim passed; synthesis first stopped on stream arrays in the task region (HLS 214-389) and passed with named per-lane FIFOs; XSI passed with the HLS lane (17.1 / 32.0 cycles per pair) |
| 12-19 | RTL lane swapped into all four lanes; four-lane synthesis needed one blackbox copy per lane; XSI passed, same cycles per pair; both kernels implemented out of context at 100 MHz |
| 12-20 | Lane comparison script, plots and this page; HLS lane alone at 10, 5 and 4 ns; x86 baseline |
| 12-20 | Committed evidence for the RTL-lane kernel; latency per batch and the stage time budget; resource budget set at 75% of the K26; KV260 overlay built from `rtl_L4` (WNS +3.727 ns, 26,899 LUTs), passes the simulated board |
| 12-20 | On the KV260: the pipe-cleaner, the bring-up overlay and the RTL-lane kernel pass (corner, rand10k, rand100k); 3.90 M and 2.08 M pairs/s, XSI's cycles per pair at an apparent 66.7 MHz PL clock; A53 baseline: the kernel is 12× to 37× faster |
| 12-20 | Fresh-clone check: every README section 7 row except the KV260 one rerun from a clone of `f6c08df`; all pass, and every committed table they regenerate is identical. Three documentation and script gaps fixed ([eval/fresh_clone.md](eval/fresh_clone.md)) |
