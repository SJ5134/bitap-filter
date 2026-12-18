# Execution Plan: Bitap Edit-Distance Filter IP

**Due Monday 12/21/2026** (taken as end of day). We start Thursday 12/17, so we have four and a
half days, weekend included. Five steps, each with one owner:

| Step | Owner | When | Needs |
|---|---|---|---|
| 1. Model, test vectors and interfaces | Siddh | Thu 12/17 → Fri 12/18 noon | nothing |
| 2. RTL systolic lane, and the board flow | Srijan | Thu 12/17 → Sat 12/19 noon | step 1's interfaces (Thu night) and corner vectors (Fri 10:00) |
| 3. HLS kernel, verified in simulation | Siddh | Fri 12/18 → Sun 12/20 noon | step 1 |
| 4. RTL lane in the kernel, and the kernel on the board | Srijan | Sat 12/19 noon → Mon 12/21 10:00 | steps 2 and 3 |
| 5. Evaluation and write-up | Siddh | Sun 12/20 → Mon 12/21 | steps 3 and 4 |

**Srijan has the KV260**, so every board task is Srijan's. Srijan also wrote the GenASM-N16 RTL
the systolic array comes from.

## What the submission must have

**Must have.** If everything else fails, we submit this:
- the golden model, checked against edlib, and the test vectors;
- the HLS kernel, with at least one lane, passing C simulation and RTL simulation (XSI) on the
  corner set and 10k random pairs, with its synthesis report and its cycle timing from XSI;
- the RTL systolic lane, verified on its own, with its area and fmax on the K26;
- the design-option comparison: the HLS one-cycle lane against the RTL systolic lane;
- a `README.md` that reproduces all of this, and `results.md`.

**Should have**, in this order:
1. four lanes;
2. the RTL lane inside the kernel;
3. the kernel on the KV260, with correctness and pairs/s;
4. the A53 software baseline.

The course lists board deployment as optional (course intro, slide 10), so the must-have list is
a complete submission. The board is the first thing beyond it.

## Cut-offs

| When | If this isn't working | Then |
|---|---|---|
| Fri 12/18 morning | the RTL blackbox stub (step 2) | the kernel keeps the HLS lane; step 4 skips the swap and goes straight to the board |
| Sat 12/19 midnight | the kernel with the RTL lane, under XSI | the submitted kernel keeps the HLS lane; the RTL lane is reported on its own |
| Sun 12/20 noon | four lanes, under XSI | we submit one lane |
| Sun 12/20 midnight | the board | board work stops; `results.md` reports what ran |
| Mon 12/21 noon | anything | code freeze: documentation only after this |

## Checkpoints

A short call at each one; whoever is late says so then, not later.

| When | What should be true |
|---|---|
| Thu 12/17 night | interfaces agreed and committed; KV260 install started; blackbox stub tried |
| Fri 12/18 10:00 | corner set and 1k vectors with Srijan |
| Fri 12/18 night | array testbench passing; histogram demo running on the board; Siddh's tasks in csim |
| Sat 12/19 noon | the kernel with one lane passes csim, so Srijan can start the swap |
| Sat 12/19 midnight | RTL lane in the kernel: in or out |
| Sun 12/20 noon | XSI passes (four lanes, or one); host code ready for the board |
| Sun 12/20 16:00 | baseline script committed |
| Sun 12/20 midnight | board: in or out |
| Mon 12/21 10:00 | board numbers and `board/README.md` committed |
| Mon 12/21 noon | code freeze; fresh-clone check starts |
| Mon 12/21 evening | `v1.0` tagged, repo URL submitted |

## The steps

### Step 1. Model, test vectors and interfaces (Siddh, Thu 12/17 → Fri 12/18 noon)

**Thursday night**
- Set up `hwdesign-venv` with Waveflow on the ecs server and build the histogram demo's `pipeline`
  design with the 2026.1 tools. It is the template for step 3.
- A 30-minute call with Srijan to agree the [interfaces](#interfaces), then commit
  `docs/interfaces.md`.
- `model/bitap_golden.py`, the golden model from the initial plan, with the edlib check (infix
  mode, leftmost start, 30,000 random pairs) as a test.

**Friday morning**
- `model/gen_vectors.py` writing the vector files. The corner set covers:
  - m = 1; n = 1; m = n = 128; n < m;
  - K = 0; K = 7; m ≤ K (the level-m rule);
  - exact match; no match within K; several equal best starts;
  - refused jobs (m = 0 or 129, n = 0 or 129, K = 8);
  - num_pairs = 0, 1, 3, 5.
- `schema/bitap_schema.py` and its generated headers.

**Done when:** the interfaces are committed Thursday night; the corner set and a 1k random set are
with Srijan by Fri 12/18 10:00; the 10k and 100k sets and `pytest model/` pass by Friday noon.

### Step 2. RTL systolic lane, and the board flow (Srijan, Thu 12/17 → Sat 12/19 noon)

**Thursday night**
- Start the KV260 install: the Kria Ubuntu image, then Kria-PYNQ. Most of it runs unattended.
- **Blackbox stub, 1–2 hours.** Put a pass-through RTL stub with the lane ports into a small
  `hls::task` design as a Vitis HLS RTL blackbox, and take it through csim, synthesis and XSI.
  Tell Siddh the result Friday morning; a failure triggers the first cut-off.
- **Array into `rtl/`.**
  - `bitap_pkg.sv` with WORD = 128, NUM_PE = 8, PASSES = 1; drop the multi-pass and window-mode
    logic.
  - Test for a hit on every token: remove `in_last` from the PE's `chk` and from the array's
    `chk_last`, and emit a result per token.
  - Each copied file keeps a header naming its source and the GenASM-N16 commit (`ab84cfa`).
    Nothing comes over from `/ip/tsmc` or the SRAM, pad and PLL wrappers.

**Friday**
- **Array testbench** in xsim, adapted from Lixuan Xu's `tb_dc_array` and scoreboard (credited):
  play `tokens.hex` with random bubbles, and check every (i, d) `R` and every hit word against
  `rdump.txt`.
- **`rtl/bitap_lane.sv`.** The array, `i` carried alongside it, and FIFO-style ports. The array
  never stalls, so the lane reads a token only while its output FIFO has room for every token in
  flight. Test it with random backpressure.
- **Board pipe-cleaner.** Run the course's `hist_mmqueue`, unchanged, on the KV260:
  - its top is a module reference in a block design built from the `kv260_som` preset;
  - `m_axi_gmem0/1` go on `S_AXI_HP0/HP1_FPD` and its slave on `M_AXI_HPM0_FPD`;
  - a notebook writes commands into `qcmd`, polls `qresp` and checks the counts against NumPy.

  This settles addressing (word offset = physical address ÷ 4, `m_axi` offset off) and cache
  flush and invalidate before our kernel exists.
- **Friday night:** out-of-context implementation of one lane on the K26 at 100, 200 and 250 MHz,
  left running overnight.

**Saturday morning**
- The blackbox description of the real lane, ready for step 4.
- LUT, FF and fmax in `eval/lane_ooc.md`.

**Done when** (Sat 12/19 noon):
- the array testbench passes the corner set and the 1k set;
- the lane passes its backpressure test;
- the histogram jobs are correct on the board;
- the out-of-context numbers are recorded.

### Step 3. HLS kernel, verified in simulation (Siddh, Fri 12/18 → Sun 12/20 noon)

Start from a copy of the histogram `pipeline` design.

**Friday to Saturday morning**
- **Tasks:**
  - Control and Response (parameter check, refused jobs);
  - Pair Dispatcher and Result Collector (pair order across L lanes);
  - Mask Generator and Step Sequencer (one token per cycle);
  - Match Tracker (the golden model's rule, with the level-m rule below);
  - **the HLS lane**, with the same ports as the RTL lane. It computes all K+1 distances in one
    cycle per base: option (a) of the initial plan, and the comparison point for step 5.
- A compile-time switch `LANE_RTL` selects the lane. C simulation always uses the HLS lane.
- **By Sat 12/19 noon:** the kernel with one lane passes csim on the corner set. Srijan starts
  step 4 from it.

**Saturday afternoon and night**
- Four lanes, synthesis, and the XSI testbench (adapted from `tb_xsi_hist_pipeline.cpp`).
- Run the corner set, 10k random pairs, refused jobs and five jobs queued at once.
- Every result must match, and every job gets exactly one response, in order. A missing
  response is a failure; that is how a deadlock shows up.

**Sunday morning**
- Timing from the XSI waveforms (adapt `hist_timing.py`): cycles per pair against n, and the
  overlap of consecutive jobs, in `eval/timing_sim.md`.

**Done when** (Sun 12/20 noon): `verify_csim` and `verify_xsi` pass with four lanes (or one,
under the cut-off), and the timing is recorded.

### Step 4. RTL lane in the kernel, and the kernel on the board (Srijan, Sat 12/19 noon → Mon 12/21 10:00)

**Saturday afternoon and night**
- Build Siddh's kernel with `LANE_RTL` and run Siddh's XSI tests on it, unchanged. The cut-off is
  midnight.

**Sunday**
- **Memory-mapped top** around whichever kernel passed (adapt `hist_mmqueue.v`), with a host-model
  XSI test (adapt `tb_xsi_hist_mmqueue.cpp`).
- **Bitstream.** Put the top into the step 2 block design on a 100 MHz `pl_clk0`, and build it
  with four lanes (or one). Keep the block design as Tcl in `board/`.
- **Host code.** `board/bitap_host.py` and a notebook. They reuse the packing in
  `model/gen_vectors.py` and check every result against the golden model.
- **On the board:**
  - the corner set and the 10k set (the 100k set if there is time);
  - pairs/s for n ∈ {64, 128}, K ∈ {0, 7} and 100k-pair batches;
  - Siddh's baseline script on the A53.
- The cut-off is midnight.

**Monday by 10:00**
- `board/README.md`, plus the board numbers and post-implementation utilization in `eval/`.

**Done when** (Mon 12/21 10:00), all of this is committed with its numbers, or with a recorded
reason it is missing:
- the kernel with the RTL lane passing XSI;
- board correctness;
- pairs/s on the board;
- the A53 baseline.

### Step 5. Evaluation and write-up (Siddh, Sun 12/20 → Mon 12/21)

**Sunday**
- **Baseline script by 16:00**, so Srijan can run it on the A53. It runs edlib and the NumPy model
  on the same pairs. Also run it on the ecs server as an x86 reference.
- **Design options.** The HLS one-cycle lane against the RTL systolic lane: LUT, FF and fmax on
  the K26 at K = 7. The HLS numbers come from an out-of-context run of the synthesized lane; the
  RTL numbers from step 2.
- Drafts of `README.md` and `results.md`.

**Monday**
- Merge Srijan's board results.
- Finish `results.md` in the structure the course's command-response lab asks for (Interface,
  Design, Targets, Verification, Assumptions, Open Items, Run History), with plots.
- **Noon:** from a fresh clone, rerun everything the README lists and fix what breaks.
- Tag `v1.0` and submit the repo URL by Monday evening.

**Done when:** the tag is pushed and the URL submitted on Mon 12/21.

## Interfaces

Agreed Thursday night. After that a change needs both of us.

**Messages.** `BitapCmd`, `BitapDesc`, `LaneHdr`, `BitapResp` and the result word as in the
[initial plan](initial_plan.md), declared in `schema/bitap_schema.py`. Two messages change,
because the chip's PE needs the extra fields on every token:

| Message | Fields (bits) | Change from the initial plan |
|---|---|---|
| Step token (sequencer → lane) | `pm` 128, `i` 7, `first` 1, `last` 1, `msb` 7 (= m−1), `dmax` 3 (= min(K, m−1)) | adds `msb` and `dmax` |
| Hit word (lane → tracker) | `i` 7, `found` 1, `d` 3, `last` 1 | `found`/`d` instead of `d_i` |

The Match Tracker turns a hit word into `d_i = found ? d : (K >= m ? m : K+1)`. This is the chip's
level-m rule: level m always hits, so the lane only computes levels 0 .. min(K, m−1). Ties keep the
smaller `i`, as in the golden model.

**Lane ports.** Both lanes take one stream of step tokens and return one stream of hit words
(`hls::stream`; in RTL, FIFO-style ports). There is one hit word per token, in order, after a fixed
latency of at most 12 cycles, at one token per cycle. The bit layout is written down once, and one
shared vector checks that the HLS packing and the RTL unpacking agree.

**Vector files**, in `vectors/<set>/`:

| File | Content |
|---|---|
| `pairs.hex` | the DDR image: 16 words per pair, packed as in the initial plan |
| `tokens.hex` | every pair's step tokens, in the lane layout |
| `rdump.txt` | per pair, per base `i` (n−1 down to 0), per level `d` (0 .. dmax): `R[d]` as 32 hex digits, then that base's expected hit word |
| `expected.hex` | one result word per pair |
| `jobs.json` | the set's batch commands, refused ones included |

## Repository layout

```
model/      golden model, edlib check, vector generator     step 1, Siddh
schema/     bitap_schema.py                                 step 1, Siddh
hls/        tasks, HLS lane, kernel top, testbenches,       step 3, Siddh
            run.tcl, bitap_build.py
rtl/        bitap_pkg.sv, bitap_pe.sv, bitap_array.sv,      steps 2 and 4, Srijan
            bitap_lane.sv, the memory-mapped top
verif/rtl/  array and lane testbenches                      step 2, Srijan
board/      block design Tcl, bitap_host.py, notebooks,     steps 2 and 4, Srijan
            README
eval/       timing, measurements, baselines, comparisons    steps 2–5
docs/       interfaces.md                                   step 1
```

## How we work

- Vitis and Vivado 2026.1 on the ecs servers, with the K26 part (`xck26-sfvc784-2LV-c`) and the
  `kv260_som` board files.
- A branch per piece of work. The other person reviews within two hours, or the author merges and
  the review happens after; four days leave no room for waiting.
- `main` always passes `bitap_build.py --through verify_csim` and the array testbench.
- Siddh never needs the board: steps 1, 3 and 5 run on the ecs server. The A53 baseline is a
  script Siddh commits and Srijan runs from the repo.
