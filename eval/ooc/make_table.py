#!/usr/bin/env python3
"""eval/lane_ooc.md from the lane's out-of-context runs (eval/ooc/run_lane_ooc.sh).

    python3 eval/ooc/make_table.py build/ooc eval/lane_ooc.md

Reads each build/ooc/<period>ns/summary.txt (the LANE_OOC line lane_ooc.tcl writes) and the
post-route utilization report beside it.
"""
from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path


def util(rpt: Path) -> dict:
    """CLB LUTs, CLB Registers and CARRY8 from a report_utilization file."""
    out = {}
    if not rpt.exists():
        return out
    text = rpt.read_text(errors="replace")
    for key, label in (("clb_luts", r"CLB LUTs\*?"), ("luts_logic", r"LUT as Logic"),
                       ("luts_mem", r"LUT as Memory"), ("clb_regs", r"CLB Registers"),
                       ("carry8", r"CARRY8"), ("clbs", r"CLB")):
        m = re.search(rf"^\|\s*{label}\s*\|\s*(\d+)\s*\|.*?\|\s*(\d+)\s*\|\s*([\d.<]+)\s*\|", text, re.M)
        if m:
            out[key] = (int(m.group(1)), int(m.group(2)), m.group(3))
    return out


def main() -> None:
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    runs = []
    for d in sorted(src.glob("*ns"), key=lambda p: -float(p.name[:-2])):
        s = d / "summary.txt"
        if not s.exists():
            runs.append({"period_ns": float(d.name[:-2]), "missing": True})
            continue
        line = s.read_text().strip().splitlines()[-1]
        kv = dict(x.split("=", 1) for x in line.split()[1:])
        kv["util"] = util(d / "post_route_util.rpt")
        runs.append(kv)

    rows = []
    for r in runs:
        if r.get("missing"):
            rows.append(f"| {1000 / r['period_ns']:.0f} | {r['period_ns']:g} | (no result: see build/ooc/"
                        f"{r['period_ns']:g}ns/vivado.log) | | | | | | | |")
            continue
        p = float(r["period_ns"])
        wns = float(r["wns_ns"])
        u = r["util"]
        lut = u.get("clb_luts", (int(r["lut"]),))[0]
        reg = u.get("clb_regs", (int(r["ff"]),))[0]
        lmem = u.get("luts_mem", (0,))[0]
        whs_int = float(r.get("whs_int_ns", r["whs_ns"]))
        whs_in = r.get("whs_in_ns", "-")
        met = "yes" if wns >= 0 and whs_int >= 0 else "**no**"
        rows.append(f"| {1000 / p:.0f} | {p:g} | {wns:+.3f} | {whs_int:+.3f} | {whs_in} | {met} | {r['fmax_mhz']} "
                    f"| {lut} | {lmem} | {reg} |")

    best = [r for r in runs if not r.get("missing")]
    fmax = max((float(r["fmax_mhz"]) for r in best), default=None)
    text = f"""# RTL lane, out of context on the K26

One `bitap_lane` (rtl/bitap_lane.sv: 8-PE array, 128-bit vectors, i/last delay line, 16-entry
output FIFO and credit counter), implemented out of context on `xck26-sfvc784-2LV-c` with Vivado
2026.1: synthesis, `opt_design`, `place_design`, `phys_opt_design`, `route_design`. One clock,
`ap_clk`; every port has a 0 ns input or output delay against it, so port-to-register paths are
timed against the full period. Reproduce with `eval/ooc/run_lane_ooc.sh` (reports and routed
checkpoints in `build/ooc/<period>ns/`; the reports are committed in
`eval/evidence/ooc/rtl_lane/<period>ns/` by `eval/collect_evidence.py`).

Generated {date.today().isoformat()} by `eval/ooc/make_table.py`.

| target MHz | period (ns) | setup WNS (ns) | hold WHS, reg to reg (ns) | hold WHS, from inputs (ns) | met | fmax (MHz) = 1000 / (period - WNS) | CLB LUTs | of which LUT as memory | CLB registers |
|---|---|---|---|---|---|---|---|---|---|
""" + "\n".join(rows) + f"""

"Met" is setup and register-to-register hold. Hold from the input ports is listed apart: a
port's 0 ns input delay has no clock-tree delay behind it, so a small negative slack there is an
artifact of the out-of-context constraints. In the kernel the lane's inputs come from HLS FIFO
registers on the same clock tree.

fmax is taken from each run's worst setup path; the highest across the runs is
{f'{fmax:.1f} MHz' if fmax else 'not available'}. The run closest to that frequency is the
one to quote, because Vivado works harder on a tighter target.

Utilization is the post-route `report_utilization` (K26: 117,120 CLB LUTs and 234,240 CLB
registers). Where the lane uses its logic: `build/ooc/<period>ns/post_route_util_hier.rpt`. The
worst paths: `build/ooc/<period>ns/worst_paths.rpt`.
"""
    dst.write_text(text)
    print(f"wrote {dst}")


if __name__ == "__main__":
    main()
