# The RTL lane as a Vitis HLS blackbox (for step 4)

| File | What it is |
|---|---|
| `bitap_lane_rtl.json` | The blackbox description: C function `bitap_lane_rtl`, RTL top `bitap_lane_rtl` (`rtl/bitap_lane_rtl.v`, which wraps `rtl/bitap_lane.sv`), FIFO ports, clock, reset, clock enable, latency 11, II 1 |
| `bitap_lane_rtl.cpp` | The C body that C simulation runs instead of the RTL. It handles one pair per call: it reads tokens up to and including `last`, and writes one hit word per token |

## Using it in the kernel

```cpp
// declare it with the HLS lane's signature
void bitap_lane_rtl(hls::stream<ap_uint<147>>& tok, hls::stream<ap_uint<12>>& hit);

// in the kernel top, one per lane
#ifdef LANE_RTL
    hls_thread_local hls::task t_lane(bitap_lane_rtl, tok, hit);
#else
    hls_thread_local hls::task t_lane(bitap_lane_hls, tok, hit);
#endif
```
```tcl
add_files -blackbox <repo>/hls/lane_rtl/bitap_lane_rtl.json   ;# instead of adding the .cpp
```

The stream element types must be exactly `ap_uint<147>` and `ap_uint<12>`, packed as in
`rtl/bitap_pkg.sv`. If the kernel carries schema structs, pack them with `pack_to_uint()` before the
lane and unpack after it.

## What the blackbox stub showed (Vitis HLS 2026.1)

`hls/bb_stub/` builds a three-task `hls::task` design, `s_in → src → lane → sink → s_out`. It
takes the design through C simulation, C synthesis and XSI, under Waveflow's AXI4-Stream models,
both free-running and with random stalls on both streams. Every hit word is checked.

```bash
python hls/bb_stub/bb_build.py --lane stub                            # the pass-through stub
python hls/bb_stub/bb_build.py --lane rtl --vec build/vectors/rand1k  # the real lane
```

| Run | csim | synth | XSI, free | XSI, stalls |
|---|---|---|---|---|
| stub, 400 random tokens | pass | pass | pass | pass |
| real lane, corner set (4,033 tokens) | pass | pass | pass | pass |
| real lane, 1k set (64,202 tokens) | pass | pass | pass (513,679 cycles) | pass |
| stub called from inside a task body (`--wrap 1`) | pass | **fails**: HLS 200-1918 | – | – |

Rules found on the way, all of which the files here already follow:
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

C simulation runs `bitap_lane_rtl.cpp`, not the RTL, so `verify_csim` with `LANE_RTL` set only
proves the C model. XSI is the test of the RTL lane inside the kernel.
