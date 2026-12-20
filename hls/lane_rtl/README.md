# The RTL lane as a Vitis HLS blackbox

| File | What it is |
|---|---|
| [bitap_lane_rtl.json](bitap_lane_rtl.json) | The blackbox description: C function `bitap_lane_rtl`, RTL top `bitap_lane_rtl` ([rtl/bitap_lane_rtl.v](../../rtl/bitap_lane_rtl.v), which wraps [rtl/bitap_lane.sv](../../rtl/bitap_lane.sv)), FIFO ports, clock, reset, clock enable, latency 11, II 1 |
| [bitap_lane_rtl.cpp](bitap_lane_rtl.cpp) | The C body that C simulation runs instead of the RTL. It handles one pair per call: it reads tokens up to and including `last`, and writes one hit word per token. `BITAP_LANE_RTL_FN` renames the function (default `bitap_lane_rtl`) |

## Using it in the kernel (done, step 4)

The kernel ([hls/kernel/bitap_kernel.cpp](../kernel/bitap_kernel.cpp)) runs one lane task per
lane, and `LANE_RTL` picks the function each one runs. Lane `l` gets **its own copy of the
blackbox, `bitap_lane_rtl<l>`** (rule 6 below):

```cpp
#ifdef LANE_RTL
#define LANE_FN(l) bitap_lane_rtl##l      // bitap_lane_rtl0 .. bitap_lane_rtl3
#else
#define LANE_FN(l) bitap_lane_hls
#endif
    hls_thread_local hls::task t_ln##l(LANE_FN(l), tok##l, hit##l);   // in LANE_TASKS(l)
```

[hls/bitap_build.py](../bitap_build.py) (`gen_lane_copies`, in its `headers` step) writes the
copies to `build/hls/lane_rtl/` from the files here and `rtl/bitap_lane_rtl.v`:

| Generated file | Made from |
|---|---|
| `bitap_lane_rtl<l>.json` | `bitap_lane_rtl.json` with the function and RTL top renamed. Lane 0's lists the four `.sv` files and its wrapper; lanes 1–3 list only their wrapper (rule 7) |
| `bitap_lane_rtl<l>.v` | `rtl/bitap_lane_rtl.v` with the module renamed to `bitap_lane_rtl<l>` (rule 4) |
| `bitap_lane_rtl<l>.cpp` | `#define BITAP_LANE_RTL_FN bitap_lane_rtl<l>`, then `#include` of `bitap_lane_rtl.cpp`. Each copy needs its own file name, because Vitis csim names an object file after its source |

[hls/run.tcl](../run.tcl) adds `bitap_lane_rtl0.json` .. `bitap_lane_rtl<L-1>.json` with
`add_files -blackbox`, in place of `bitap_lane_hls.cpp`. The stream element types must be exactly
`ap_uint<147>` and `ap_uint<12>`, packed as in `rtl/bitap_pkg.sv`.

### Results in the kernel (Vitis/Vivado 2026.1, ecs04, 12-19)

```bash
python hls/bitap_build.py --sim vitis --lane rtl --lanes 4 --set corner --set rand10k \
    --xsi-set corner --xsi-set rand10k --xsi-set bj:perf_small      # -> build/hls/rtl_L4/
```

| Stage | What runs | Result |
|---|---|---|
| lanecheck (g++) | the lane's C model behind the HLS Mask Generator and Step Sequencer, against `tokens.hex`, `rdump.txt`, `expected.hex` | **pass**: corner (12,787 tokens), rand10k (630,160 tokens), bit-identical |
| Vitis csim | the four-lane kernel with the C model; every result word, untouched memory, one response per batch | **pass**: corner (81 batches, 198 pairs), rand10k (500 batches, 10,000 pairs) |
| C synthesis | the kernel, with `bitap_lane_rtl0..3` as blackboxes | **pass**: estimated 7.300 ns (137 MHz); the four wrappers and the lane's `.sv` files are in `syn/verilog/` |
| XSI, kernel alone | the synthesized RTL with this RTL lane | **pass**: corner (6,557 cycles), rand10k (189,646), `bj:perf_small` (196,218) |
| XSI, inside `rtl/bitap_mmqueue.v` | commands back to back, and 2,000 cycles apart | **pass**, every set |
| Cycles per pair | `bj:perf_small` | 17.1 at `n = 64`, 32.0 at `n = 128`, the same as the HLS lane ([eval/timing_sim.md](../../eval/timing_sim.md)) |

Source: `build/hls/rtl_L4/results/summary.json` and `build/mm/bitap_kernel/rtl_L4-*/results/summary.json`,
committed as [eval/evidence/hls/rtl_L4/summary.json](../../eval/evidence/hls/rtl_L4/summary.json) and
[eval/evidence/xsi/](../../eval/evidence/xsi/) (`rtl_L4-*.json`).
The one-lane kernel (`rtl_L1`) also synthesizes (12-19). The four-lane kernel's resources and
timing after implementation are in [eval/kernel_ooc.md](../../eval/kernel_ooc.md).

## What the blackbox stub showed (Vitis HLS 2026.1)

`hls/bb_stub/` builds a three-task `hls::task` design, `s_in → src → lane → sink → s_out`. It
takes the design through C simulation, C synthesis and XSI, under Waveflow's AXI4-Stream models,
both free-running and with random stalls on both streams. Every hit word is checked.

```bash
python hls/bb_stub/bb_build.py --lane stub                            # the pass-through stub
python hls/bb_stub/bb_build.py --lane rtl --vec vectors/rand1k        # the real lane
```

| Run | csim | synth | XSI, free | XSI, stalls |
|---|---|---|---|---|
| stub, 400 random tokens | pass | pass | pass | pass |
| real lane, corner set (4,033 tokens) | pass | pass | pass | pass |
| real lane, 1k set (64,202 tokens) | pass | pass | pass (513,679 cycles) | pass |
| stub called from inside a task body (`--wrap 1`) | pass | **fails**: HLS 200-1918 | – | – |

Rules found on the way, all of which the files here and the kernel follow (6 and 7 were found
when the four-lane kernel was first synthesized with the RTL lane, 12-19):
1. **The blackbox must be the `hls::task` body itself.** If a task function calls it, synthesis
   stops with "Ap_ctrl_none blackbox module … can not be used in sequential region". So the HLS
   lane should be a function with the same two stream arguments, and `LANE_RTL` swaps which
   function the task runs.
2. **`module_clock_enable` must name a real port.** Leaving it empty or out of the JSON fails, at
   C synthesis or already at `add_files`. Both lanes have an `ap_ce` input, and Vitis ties it to
   `1'b1`.
3. **HLS parses the RTL top's ports itself and does not accept a SystemVerilog header**, such as a
   package import before the port list ("Cannot find blackbox RTL port 'module'"). So the top is
   the Verilog-2001 wrapper `rtl/bitap_lane_rtl.v`. The `.sv` files below it are fine.
4. **The generated RTL instantiates the blackbox under its C function's name**, whatever
   `rtl_top_module_name` says. So the wrapper module is named after the C function,
   `bitap_lane_rtl`.
5. **Vitis copies the blackbox RTL into `syn/verilog/`.** An XSI file list therefore needs the
   generated files only, but must pass `-sv` for the `.sv` ones (see `hls/bb_stub/bb_build.py`).
   The reset HLS connects is its internal active-high `ap_rst_n_inv`.
6. **One blackbox per instance.** When several `hls::task`s run the same function, Vitis clones
   it (`bitap_lane_rtl`, `bitap_lane_rtl.10`, `.11`, `.12` for four lanes). A cloned blackbox
   crashes C synthesis: a segmentation fault in `BlackBoxModule::getCommonSignal`, called from
   `CdfgValidator::checkBlackBox` during "CDFG Construction". The one-lane kernel, with a single
   instance, synthesizes. So each lane gets its own function and RTL top, `bitap_lane_rtl<l>`,
   and none is cloned.
7. **Two blackboxes may not list the same RTL file name.** With every copy listing
   `bitap_pkg.sv` and the other `.sv` files, RTL generation stops with "Found multiple blackbox RTL
   file name 'bitap_pkg.sv' that was reused". Lane 0's copy lists them once; Vitis copies them
   into `syn/verilog/` for all four wrappers.

C simulation runs `bitap_lane_rtl.cpp`, not the RTL, so `verify_csim` with `LANE_RTL` set only
proves the C model. XSI is the test of the RTL lane inside the kernel.
