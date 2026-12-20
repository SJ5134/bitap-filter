#!/usr/bin/env python3
"""Step 5's design option: the HLS one-cycle lane alone, out of context on the K26, against the RTL
systolic lane alone. Writes eval/lane_compare.md.

    python eval/ooc/hls_lane_ooc.py                  # 10, 5 and 4 ns: Vitis, Vivado, the table
    python eval/ooc/hls_lane_ooc.py 4                # chosen periods (ns)
    python eval/ooc/hls_lane_ooc.py --table-only     # the table again, from the reports in build/

For each clock period:
  1. Vitis HLS synthesizes bitap_lane_hls alone at that clock (hls/run.tcl, stage lane_synth), so
     HLS schedules the lane for the clock it will be timed at; build/hls/lane_hls_<p>ns/.
  2. Vivado implements its Verilog out of context with eval/ooc/kernel_ooc.tcl -- the same flow,
     part and constraints as the RTL lane's eval/ooc/lane_ooc.tcl (synthesis, opt, place,
     phys_opt, route; ap_clk at the period, 0 ns delays on every other port);
     build/ooc/hls_lane/<p>ns/. The periods run in parallel.
The RTL lane's numbers are read from eval/lane_ooc.md (eval/ooc/run_lane_ooc.sh), and each lane's
numbers inside the four-lane kernel from eval/kernel_ooc.md.

Both lanes are built for K <= 7 (eight levels); K is a run-time input, so "at K = 7" is the
hardware both always are. Needs Vitis and Vivado 2026.1 (on the ECS servers: module load
/home/shared/modules/xilinx; export WAVEFLOW_VITIS_PATH=/eda/xilinx/2026.1/Vitis), and the venv
with Waveflow.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "hls"), str(ROOT / "eval" / "ooc")]
OUT = ROOT / "eval" / "lane_compare.md"
TOP = "bitap_lane_hls"
K26_LUT, K26_FF = 117120, 234240
LOOP_ROW = re.compile(r"^\s*\|-\s*(\w+)\s*\|\s*(\S+)\|\s*(\S+)\|\s*(\S+)\|\s*(\S+)\|\s*(\S+)\|([^|]*)\|\s*(\S+)\|", re.M)


def hls_dir(p: str) -> Path:
    return ROOT / "build" / "hls" / f"lane_hls_{p}ns"


def ooc_dir(p: str) -> Path:
    return ROOT / "build" / "ooc" / "hls_lane" / f"{p}ns"


# ---------------------------------------------------------------- running
def run_vitis(periods: list[str]) -> None:
    import bitap_build as bb
    bb.gen_include()
    for p in periods:
        work = hls_dir(p)
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        print(f"Vitis HLS: {TOP} at {p} ns ...", flush=True)
        bb.vitis(work, "lane_synth", "hls", 1, BK_PERIOD=p)
        h = hls_report(p)
        print(f"  estimated clock {h['est_ns']} ns, {h['lut']} LUTs, {h['ff']} FFs (HLS); "
              f"TOKENS II {h['ii']} (target {h['ii_target']}), iteration latency {h['iter_lat']}")


def vivado_bin() -> str:
    v = shutil.which("vivado")
    if v:
        return v
    for base in (os.environ.get("XILINX_VIVADO"), "/eda/xilinx/2026.1/Vivado"):
        if base and (Path(base) / "bin" / "vivado").exists():
            return str(Path(base) / "bin" / "vivado")
    raise SystemExit("vivado not found: module load /home/shared/modules/xilinx (or set XILINX_VIVADO)")


def run_vivado(periods: list[str]) -> None:
    viv, procs = vivado_bin(), []
    for p in periods:
        vdir = hls_dir(p) / "proj" / "sol" / "syn" / "verilog"
        if not vdir.is_dir():
            raise SystemExit(f"{vdir} missing: the Vitis step for {p} ns did not run")
        d = ooc_dir(p)
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        log = open(d / "vivado.log", "w")
        procs.append((p, log, subprocess.Popen(
            [viv, "-mode", "batch", "-nojournal", "-nolog", "-source", str(ROOT / "eval" / "ooc" / "kernel_ooc.tcl"),
             "-tclargs", str(vdir), TOP, p, str(d)], cwd=d, stdout=log, stderr=subprocess.STDOUT)))
        print(f"Vivado out of context at {p} ns: started (log {d / 'vivado.log'})", flush=True)
    for p, log, pr in procs:
        rc = pr.wait()
        log.close()
        s = ooc_dir(p) / "summary.txt"
        print(f"  {p} ns: exit {rc}; " + (s.read_text().strip() if s.exists() else "no summary.txt"))


# ---------------------------------------------------------------- reading the reports
def hls_report(p: str) -> dict | None:
    rdir = hls_dir(p) / "proj" / "sol" / "syn" / "report"
    rpt = rdir / f"{TOP}_csynth.rpt"
    if not rpt.exists():
        return None
    text = rpt.read_text(errors="replace")
    clk = re.search(r"\|ap_clk\s*\|\s*([\d.]+) ns\|\s*([\d.]+) ns\|", text)
    tot = re.search(r"^\s*\|Total\s*\|\s*(\d+)\|\s*(\d+)\|\s*(\d+)\|\s*(\d+)\|", text, re.M)
    out = {"target_ns": float(clk.group(1)), "est_ns": float(clk.group(2)),
           "ff": int(tot.group(3)), "lut": int(tot.group(4)), "ii": "?", "ii_target": "?", "iter_lat": "?"}
    for r in sorted(rdir.glob("*_csynth.rpt")):
        for m in LOOP_ROW.finditer(r.read_text(errors="replace")):
            if m.group(1) == "TOKENS":
                out.update(ii=m.group(5), ii_target=m.group(6), iter_lat=m.group(4))
    return out


def util_row(text: str, label: str) -> float | None:
    m = re.search(rf"^\|\s*{label}\s*\|\s*([\d.]+)\s*\|", text, re.M)
    return None if not m else float(m.group(1))


def ooc_report(p: str) -> dict | None:
    d = ooc_dir(p)
    s = d / "summary.txt"
    if not s.exists():
        return None
    kv = dict(f.split("=", 1) for f in s.read_text().strip().splitlines()[-1].split()[1:])
    util = (d / "post_route_util.rpt").read_text(errors="replace")
    wp = (d / "worst_paths.rpt").read_text(errors="replace") if (d / "worst_paths.rpt").exists() else ""
    g = lambda pat: (re.search(pat, wp, re.M) or [None, "?"])[1]
    return {"period": float(kv["period_ns"]), "wns": float(kv["wns_ns"]), "whs_int": float(kv["whs_int_ns"]),
            "fmax": float(kv["fmax_mhz"]), "lut": util_row(util, r"CLB LUTs\*?"),
            "lutmem": util_row(util, "LUT as Memory"), "ff": util_row(util, "CLB Registers"),
            "levels": g(r"^\s*Logic Levels:\s*(.+?)\s*$"),
            "route": g(r"^\s*Data Path Delay:.*route [\d.]+ns \(([\d.]+%)\)")}


def rtl_lane() -> dict:
    """The RTL lane's runs, from eval/lane_ooc.md: {period: row}."""
    rows = {}
    pat = re.compile(r"^\| (\d+) \| ([\d.]+) \| ([+-][\d.]+) \| ([+-][\d.]+) \| (\S+) \| (\S+) \| ([\d.]+) \| "
                     r"(\d+) \| (\d+) \| (\d+) \|", re.M)
    for m in pat.finditer((ROOT / "eval" / "lane_ooc.md").read_text()):
        rows[m.group(2)] = {"wns": float(m.group(3)), "whs_int": float(m.group(4)), "met": m.group(6),
                            "fmax": float(m.group(7)), "lut": int(m.group(8)), "lutmem": int(m.group(9)),
                            "ff": int(m.group(10))}
    return rows


def in_kernel() -> dict:
    """Each lane inside the four-lane kernel, and the kernels' fmax, from eval/kernel_ooc.md."""
    text = (ROOT / "eval" / "kernel_ooc.md").read_text()
    out = {}
    for v in ("hls_L4", "rtl_L4"):
        rows = [[c.strip() for c in l.split("|")[1:-1]] for l in text.splitlines() if l.startswith(f"| {v} |")]
        whole = next((r for r in rows if len(r) >= 16), None)
        lane = next((r for r in rows if len(r) == 7), None)
        out[v] = {"kernel_fmax": whole[11] if whole else "?", "kernel_lut": whole[12] if whole else "?",
                  "lane_lut": lane[3] if lane else "?", "lane_ff": lane[4] if lane else "?",
                  "lane_plus_fifo": lane[6] if lane else "?"}
    return out


# ---------------------------------------------------------------- the page
def fnum(x, fmt="{:,.0f}"):
    return "–" if x is None else fmt.format(x)


def write_table(periods: list[str]) -> None:
    R, K = rtl_lane(), in_kernel()
    H = {p: hls_report(p) for p in periods}
    O = {p: ooc_report(p) for p in periods}
    md = ["# Design option: the HLS one-cycle lane against the RTL systolic lane", "",
          "The plan's design-option comparison (execution plan, step 5): LUTs, registers and fmax of each "
          "lane on the K26 (`xck26-sfvc784-2LV-c`), Vivado 2026.1, post-route. Both lanes are built for "
          "K ≤ 7 (eight levels; K is a run-time input), have the same ports (`docs/interfaces.md` §4) and "
          "give the same hit words on every vector.", "",
          "- **(a) HLS one-cycle lane** (`hls/kernel/bitap_lane_hls.cpp`): all eight levels of the "
          "recurrence in one cycle per base. Vitis HLS synthesizes it alone at each clock "
          "(`hls/run.tcl`, stage `lane_synth`), then Vivado implements it out of context with "
          "`eval/ooc/kernel_ooc.tcl`.",
          "- **(c) RTL systolic lane** (`rtl/bitap_lane.sv`): eight PEs, one level each, pipelined; "
          "with its 16-entry output FIFO and credit counter. From `eval/lane_ooc.md` "
          "(`eval/ooc/lane_ooc.tcl`).", "",
          "Both flows are the same: synthesis, `opt_design`, `place_design`, `phys_opt_design`, "
          "`route_design`; `ap_clk` at the period, 0 ns input and output delays on every other port. The "
          "HLS lane alone has no FIFOs (its ports are `ap_fifo` handshakes), so these numbers slightly "
          "favour it; the in-kernel table below counts each lane with its input FIFO.", "",
          f"Generated {date.today().isoformat()} by `eval/ooc/hls_lane_ooc.py`. Reports: "
          "`build/hls/lane_hls_<p>ns/proj/sol/syn/report/`, `build/ooc/hls_lane/<p>ns/` and `build/ooc/<p>ns/`.", "",
          "## Each lane alone, out of context", "",
          "| Target | Lane | HLS: estimated clock | HLS: `TOKENS` II | Iteration latency (cycles) | WNS (ns) | Met | "
          "fmax (MHz) = 1000 / (period − WNS) | M tokens/s at fmax | CLB LUTs | of which LUT as memory | CLB registers |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    best_h = best_r = None
    for p in sorted(periods, key=lambda x: -float(x)):
        mhz = f"{1000 / float(p):.0f} MHz ({p} ns)"
        h, o, r = H[p], O[p], R.get(f"{float(p):g}")
        if h and o:
            met = "yes" if o["wns"] >= 0 and o["whs_int"] >= 0 else "**no**"
            ii = int(h["ii"]) if str(h["ii"]).isdigit() else 1
            md.append(f"| {mhz} | (a) HLS | {h['est_ns']:.3f} ns | {h['ii']} | {h['iter_lat']} | {o['wns']:+.3f} | {met} | "
                      f"{o['fmax']:.1f} | {o['fmax'] / ii:.1f} | {fnum(o['lut'])} | {fnum(o['lutmem'])} | {fnum(o['ff'])} |")
            if best_h is None or o["fmax"] / ii > best_h[0]:
                best_h = (o["fmax"] / ii, o["fmax"], ii, p, o)
        elif h:
            md.append(f"| {mhz} | (a) HLS | {h['est_ns']:.3f} ns | {h['ii']} | {h['iter_lat']} | (Vivado not run: "
                      f"`build/ooc/hls_lane/{p}ns/vivado.log`) | | | | | | |")
        else:
            md.append(f"| {mhz} | (a) HLS | (not run) | | | | | | | | | |")
        if r:
            md.append(f"| {mhz} | (c) RTL | – | 1 | 11 | {r['wns']:+.3f} | {r['met']} | {r['fmax']:.1f} | "
                      f"{r['fmax']:.1f} | {r['lut']:,} | {r['lutmem']:,} | {r['ff']:,} |")
            if best_r is None or r["fmax"] > best_r[0]:
                best_r = (r["fmax"], r)
    md += ["", "\"M tokens/s at fmax\" is fmax / II: one reference base per token. The RTL lane's latency is "
           "11 cycles from token to hit word; the HLS lane's is its loop's iteration latency. Vivado works "
           "hardest on the tightest target, so each lane's best fmax is the one to quote.", ""]

    md += ["## Each lane inside the four-lane kernel (post-route, 100 MHz)", "",
           "From `eval/kernel_ooc.md`. Vivado moves part of the HLS lane's logic into its input FIFO, so the "
           "fair per-lane count is the lane plus its token FIFO.", "",
           "| Kernel | Lane LUTs | Lane registers | Lane + token FIFO, LUTs (all 4 lanes, per lane) | Kernel CLB LUTs | Kernel fmax (MHz) |",
           "|---|---|---|---|---|---|"]
    for v, name in (("hls_L4", "(a) HLS lane"), ("rtl_L4", "(c) RTL lane")):
        k = K[v]
        md.append(f"| `{v}`, {name} | {k['lane_lut']} | {k['lane_ff']} | {k['lane_plus_fifo']} | {k['kernel_lut']} | {k['kernel_fmax']} |")
    md += ["", "Both kernels give the same cycles per pair in XSI (`eval/timing_sim.md`): at 100 MHz neither "
           "lane is the bottleneck, and in both kernels the worst path is in the Step Sequencer, which caps "
           "the kernel near 130 MHz.", ""]

    md += ["## Reading", ""]
    if best_h and best_r:
        fh, fr = best_h[0], best_r[0]
        oh, rr = best_h[4], best_r[1]
        faster = (f"the RTL lane is {fr / fh:.2f}× faster per lane" if fr >= fh
                  else f"the HLS lane is {fh / fr:.2f}× faster per lane")
        md += [f"- **Speed:** the RTL lane reaches {fr:.1f} MHz alone; the HLS lane {best_h[1]:.1f} MHz "
               f"(at {best_h[3]} ns, II {best_h[2]}), so {fh:.1f} M tokens/s against {fr:.1f} M: {faster}.",
               f"- **Area alone:** {fnum(oh['lut'])} LUTs and {fnum(oh['ff'])} registers (HLS) against "
               f"{rr['lut']:,} and {rr['ff']:,} (RTL): {oh['lut'] / rr['lut']:.2f}× the LUTs, "
               f"{oh['ff'] / rr['ff']:.2f}× the registers. In the kernel, with each lane's input FIFO: "
               f"{K['hls_L4']['lane_plus_fifo']} against {K['rtl_L4']['lane_plus_fifo']} LUTs.",
               f"- **Why:** the HLS lane computes all eight levels in one cycle (R[d] needs R[d−1] of the same "
               f"base), then the 128:1 hit select; its worst path at {best_h[3]} ns has {oh['levels']} logic "
               f"levels ({oh['route']} routing; `build/ooc/hls_lane/{best_h[3]}ns/worst_paths.rpt`). The RTL "
               "lane puts one level in each PE and pipelines the bases through them, which shortens the path "
               "to one level and costs registers (each PE keeps its own R and old R).",
               "- **Choice:** at the kernel's 100 MHz both lanes give the same throughput; the RTL lane does it "
               "with fewer LUTs and with the clock headroom to go faster once the Step Sequencer path is "
               "pipelined. The board overlay uses the RTL lane (`rtl_L4`)."]
    else:
        md += ["Not complete: run `python eval/ooc/hls_lane_ooc.py` on a machine with Vitis and Vivado."]
    OUT.write_text("\n".join(md) + "\n")
    print("\n".join(md))
    print(f"-> {OUT}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("periods", nargs="*", default=["10", "5", "4"], help="clock periods in ns (default 10 5 4)")
    ap.add_argument("--table-only", action="store_true", help="only rebuild eval/lane_compare.md")
    ap.add_argument("--skip-vitis", action="store_true", help="reuse build/hls/lane_hls_<p>ns/")
    a = ap.parse_args()
    periods = [f"{float(p):g}" for p in a.periods]
    if not a.table_only:
        if not a.skip_vitis:
            run_vitis(periods)
        run_vivado(periods)
    write_table(periods)


if __name__ == "__main__":
    main()
