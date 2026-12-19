# RTL systolic lane

The Bitap lane in RTL: an 8-PE systolic array behind Vitis HLS FIFO ports, so it can replace the
HLS lane inside the kernel as an RTL blackbox (step 4).

| File | What it is |
|---|---|
| `bitap_pkg.sv` | Parameters (WORD = 128, NUM_PE = 8, PASSES = 1) and the step-token and hit-word bit layouts |
| `bitap_pe.sv` | One PE: level d = X of the recurrence, and the hit test of level d-1 on every token |
| `bitap_array.sv` | 8 PEs in a chain, plus the hit test of the last level: one result per token, 9 cycles after it enters |
| `bitap_lane.sv` | The array, `i`/`last` carried alongside it, a 16-entry output FIFO and the credit count; HLS FIFO ports |
| `bitap_lane_rtl.v` | A Verilog-2001 wrapper with the same ports: the top of the HLS blackbox (`hls/lane_rtl/`). In the four-lane kernel each lane has a renamed copy, `bitap_lane_rtl0..3`, which `hls/bitap_build.py` writes ([hls/lane_rtl/README.md](../hls/lane_rtl/README.md), rule 6) |
| `bitap_mmqueue.v` | The board top (step 4): a Bitap kernel behind memory-mapped command and response queues, adapted from the course's `hist_mmqueue.v`; the kernel's module name is the define `BITAP_KERNEL` (`board/bitap/`, `plans/step4_status.md`) |

## Where it comes from

`bitap_pkg.sv`, `bitap_pe.sv` and `bitap_array.sv` are adapted from GenASM-N16 (`rtl/pkg/genasm_pkg.sv`,
`rtl/dc/dc_pe.sv`, `rtl/dc/dc_array.sv`, commit `ab84cfa`). Each file's header names its source and
lists what changed:
- 128-bit vectors and 8 PEs, in one pass;
- the multi-pass logic and the window mode are removed;
- `in_last` is removed from the hit test, so there is a result for every token.

Nothing comes from `/ip/tsmc` or from the SRAM, pad and PLL wrappers. The testbench package and the
array testbench (`verif/rtl/`) are adapted from Lixuan Xu's `tb_dc_array` and DC scoreboard, which
are credited in their headers.

## Ports and timing

The bit layouts are in `bitap_pkg.sv`. Fields are packed LSB-first in the order of the execution
plan's table. That is the order Waveflow's `pack_to_uint()` uses for a `DataList` whose elements are
declared in that order:

| Message | Layout |
|---|---|
| Step token, 147 bits | `pm` [127:0], `i` [134:128], `first` [135], `last` [136], `msb` = m-1 [143:137], `dmax` = min(K, m-1) [146:144] |
| Hit word, 12 bits | `i` [6:0], `found` [7], `d` [10:8] (0 when `found` = 0), `last` [11] |

- **Input** (`tok_dout`, `tok_empty_n`, `tok_read`): the read side of an HLS FIFO. It is show-ahead,
  and a token is popped when `tok_read` = 1.
- **Output** (`hit_din`, `hit_full_n`, `hit_write`): the write side of an HLS FIFO.
- **Clock and reset:** `ap_clk`. `ap_rst` is synchronous and active high, which is the reset HLS
  gives a blackbox.
- **`ap_ce`:** a clock enable that Vitis requires and ties to 1. While it is low, no handshake
  happens.
- **Throughput and latency:** one hit word per token, in order. With no backpressure the lane takes
  one token per cycle, and each hit word is written exactly **11 cycles** after its token was read.
  The plan allows at most 12.
- **Flow control:** the array never stalls. The lane counts the tokens it has read but not yet
  written out, and stops reading at 16 (the output FIFO's depth), so backpressure can never
  overflow it.

## Tests (`verif/rtl/`, xsim)

```bash
verif/rtl/run_all.sh                                   # array + lane, corner set + 1k set
verif/rtl/run_xsim.sh array vectors/corner             # one test on one vector set
verif/rtl/run_xsim.sh lane  vectors/corner +MODES=fs   # step 1's vectors, some modes only
```

- **`tb_bitap_array.sv`** checks each PE's registers for every `(pair, i, d ≤ dmax)`, `R` and
  `oldR` on bits m-1..0, and the result of every token. Tokens are sent with random bubbles.
  Values that differ, appear twice or never appear are all errors.
- **`tb_bitap_lane.sv`** plays the whole set once per mode:
  - `full`: no bubbles and no backpressure. The lane must read every cycle, and the latency must be
    exactly 11.
  - `bubbles`: the input FIFO is empty at random.
  - `bp50` and `bp90`: random backpressure, 50% and 90%.
  - `stalls`: the output is blocked for 20–200 cycles at a time.
  - `ce`: `ap_ce` drops at random.

  In every mode, every hit word is compared.

`run_all.sh` replays step 1's `vectors/corner` and `vectors/rand1k`, written by
`model/gen_vectors.py` from `model/bitap_golden.py` (checked against edlib). Before those existed it
used interim sets from `verif/rtl/gen_lane_vectors.py` in `build/vectors/`, and it still falls back to
them if `vectors/` is missing.

Results:

| Date | Vectors | Array testbench | Lane testbench, all 6 modes |
|---|---|---|---|
| 12-19 | step 1's `vectors/corner`: 198 pairs, 12,787 tokens, 56,131 R values | **pass**: 125,052 checks, 0 errors | **pass**: 76,753 checks, 0 errors; `full` latency 11..11 |
| 12-19 | step 1's `vectors/rand1k`: 1,000 pairs, 63,620 tokens, 280,550 R values | **pass**: 624,723 checks, 0 errors | **pass**: 381,751 checks, 0 errors; `full` latency 11..11 |
| 12-17 | interim `corner` (71 pairs, 4,033 tokens) and `rand1k` (64,202 tokens) | pass | pass |

The counts are the testbenches' own summary lines (`build/xsim/<tb>/xsim.log`, from
`verif/rtl/run_all.sh`). Four injected bugs in the PE and array, and three in the lane, are each
caught (12-17).

## In the kernel

The kernel `bitap_kernel` (step 3, `hls/kernel/`) with `LANE_RTL` runs this lane in each of its four
lanes, as Vitis HLS RTL blackboxes. It passes Vitis csim (the lane's C model), synthesis and XSI
(this RTL). See [hls/lane_rtl/README.md](../hls/lane_rtl/README.md) for the results and the rules
the blackbox follows, and [plans/step4_status.md](../plans/step4_status.md).

## Agreed with step 1

These were proposed here on 12-17, and [docs/interfaces.md](../docs/interfaces.md) section 4
adopts them as they stand, so `bitap_pkg.sv` did not change. `pytest model/` checks the
`bitap_pkg.sv` constants against the golden model and `schema/bitap_schema.py`.
- The bit order above. A `StepToken` and a `HitWord` declared in `schema/bitap_schema.py` with
  their fields in the table's order give the same layout.
- `d` = 0 in a hit word with `found` = 0. The RTL guarantees it, and the testbenches compare all
  12 bits.
- The exact `rdump.txt` text that `verif/rtl/bitap_tb_pkg.sv` reads (`model/gen_vectors.py`
  writes it; `#` lines are comments, which the testbench skips):
  - a header line per pair: `pair <p> m <m> n <n> K <K> dmax <dmax>`;
  - then one line per base, `i` from n-1 down to 0: `<i> <R[0]> .. <R[dmax]> <hit>`, where `i` is
    decimal, each R is 32 hex digits and the hit word is 3 hex digits.
- The format of `tokens.hex`: one 37-hex-digit token per line.
