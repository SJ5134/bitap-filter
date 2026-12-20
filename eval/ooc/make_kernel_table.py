#!/usr/bin/env python3
"""eval/kernel_ooc.md: the kernel's resources and clock, from Vitis HLS and from Vivado out of context.

    python3 eval/ooc/make_kernel_table.py hls_L4 rtl_L4

For each variant (build/hls/<variant>/, made by hls/bitap_build.py) it reads:
  - the HLS estimate: proj/sol/syn/report/bitap_kernel_csynth.rpt (estimated clock, totals, the
    per-task instance table) and every *_csynth.rpt for the loops' initiation intervals;
  - the out-of-context implementation (eval/ooc/run_kernel_ooc.sh): build/ooc/kernel/<variant>/
    summary.txt, post_route_util.rpt and post_route_util_hier.rpt. If a variant has not been
    implemented yet, its post-route columns say so.
"""
from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "eval" / "kernel_ooc.md"
K26 = {"lut": 117120, "ff": 234240, "bram": 144, "dsp": 1248}

# Task groups, in pipeline order; a cell goes to the first group whose test matches (FIFOs first:
# HLS names a FIFO after its variable, and lane_rd0 is a FIFO, not the lane).
GROUPS = [
    ("FIFOs between the tasks", lambda inst, mod: "fifo" in mod),
    ("Control", lambda inst, mod: "control" in inst),
    ("Read mover + `m_axi` gmem0", lambda inst, mod: "mem_r_stream" in inst or "gmem0" in inst),
    ("Pair Dispatcher", lambda inst, mod: "dispatch" in inst),
    ("Mask Generator, × L", lambda inst, mod: "maskgen" in inst),
    ("Step Sequencer, × L", lambda inst, mod: "stepseq" in inst),
    ("Lane, × L", lambda inst, mod: "lane_hls" in inst or "lane_rtl" in inst),
    ("Match Tracker, × L", lambda inst, mod: "tracker" in inst),
    ("Result Collector", lambda inst, mod: "collect" in inst),
    ("Write mover + `m_axi` gmem1", lambda inst, mod: "mem_w_stream" in inst or "gmem1" in inst),
    ("Response", lambda inst, mod: "response" in inst),
    ("Other (top-level glue, AXI4-Stream register slices)", lambda inst, mod: True),
]


def group_of(inst: str, mod: str) -> str:
    inst, mod = inst.lower(), mod.lower()
    return next(name for name, test in GROUPS if test(inst, mod))


def table_rows(text: str, after: str) -> tuple[list[str], list[list[str]]]:
    """The header and body rows of the first '|'-table after the line containing `after`."""
    lines = text.splitlines()
    start = next(k for k, l in enumerate(lines) if after in l)
    rows = []
    for l in lines[start + 1:]:
        s = l.strip()
        if s.startswith("+"):
            if rows:
                rows.append(None)      # a rule: the body ends at the second rule after it starts
            continue
        if not s.startswith("|"):
            if rows:
                break
            continue
        rows.append([c for c in l.split("|")[1:-1]])
    head = rows[0]
    body = [r for r in rows[1:] if r is not None]
    return [c.strip() for c in head], body


# ---------------------------------------------------------------- HLS
def hls(variant: str) -> dict | None:
    rdir = ROOT / "build" / "hls" / variant / "proj" / "sol" / "syn" / "report"
    rpt = rdir / "bitap_kernel_csynth.rpt"
    if not rpt.exists():
        return None
    text = rpt.read_text(errors="replace")
    clk = re.search(r"\|ap_clk\s*\|\s*([\d.]+) ns\|\s*([\d.]+) ns\|", text)
    tot = re.search(r"^\|Total\s*\|\s*(\d+)\|\s*(\d+)\|\s*(\d+)\|\s*(\d+)\|", text, re.M)
    fifo = re.search(r"^\|FIFO\s*\|\s*(\S+)\|\s*(\S+)\|\s*(\S+)\|\s*(\S+)\|", text, re.M)
    out = {"target_ns": float(clk.group(1)), "est_ns": float(clk.group(2)),
           "bram18": int(tot.group(1)), "dsp": int(tot.group(2)), "ff": int(tot.group(3)), "lut": int(tot.group(4)),
           "groups": {}}
    out["fmax"] = 1000.0 / out["est_ns"]
    util = text[text.index("== Utilization Estimates"):]
    head, body = table_rows(util, "* Instance:")
    ci = {h: k for k, h in enumerate(head)}
    for r in body:
        inst, mod = r[ci["Instance"]].strip(), r[ci["Module"]].strip()
        if not inst or inst == "Total":
            continue
        g = out["groups"].setdefault(group_of(inst, mod), {"lut": 0, "ff": 0, "n": 0})
        g["lut"] += int(r[ci["LUT"]])
        g["ff"] += int(r[ci["FF"]])
        g["n"] += 1
    if fifo:
        g = out["groups"].setdefault(GROUPS[0][0], {"lut": 0, "ff": 0, "n": 0})
        g["lut"] += int(fifo.group(4)) if fifo.group(4).isdigit() else 0
        g["ff"] += int(fifo.group(3)) if fifo.group(3).isdigit() else 0
    # loops: |- NAME | lat min | lat max | iteration latency | II achieved | II target | trip | pipelined |
    row = re.compile(r"^\s*\|-\s*(\w+)\s*\|\s*(\S+)\|\s*(\S+)\|\s*(\S+)\|\s*(\S+)\|\s*(\S+)\|([^|]*)\|\s*(\S+)\|", re.M)
    loops = {}
    for r in sorted(rdir.glob("*_csynth.rpt")):
        # bitap_tracker_3_Pipeline_HITS_csynth, mem_w_stream_framed_done_task_32_5_s_csynth -> the task
        task = re.sub(r"_Pipeline_\w+$", "", r.stem[:-len("_csynth")])
        task = re.sub(r"(_\d+)*(_s)?$", "", task)
        for m in row.finditer(r.read_text(errors="replace")):
            key = (task, m.group(1))
            loops.setdefault(key, set()).add((m.group(6), m.group(5), m.group(4), m.group(8)))
    out["loops"] = loops
    return out


# ---------------------------------------------------------------- Vivado
def util_row(text: str, label: str) -> float | None:
    """The 'Used' column of a report_utilization row (a float: BRAM tiles come in halves)."""
    m = re.search(rf"^\|\s*{label}\s*\|\s*([\d.]+)\s*\|", text, re.M)
    return None if not m else float(m.group(1))


def ooc(variant: str) -> dict | None:
    d = ROOT / "build" / "ooc" / "kernel" / variant
    s = d / "summary.txt"
    if not s.exists():
        return None
    kv = dict(f.split("=", 1) for f in s.read_text().strip().splitlines()[-1].split()[1:])
    text = (d / "post_route_util.rpt").read_text(errors="replace")
    out = {"period": float(kv["period_ns"]), "wns": float(kv["wns_ns"]), "whs": float(kv["whs_ns"]),
           "whs_int": float(kv["whs_int_ns"]), "fmax": float(kv["fmax_mhz"]),
           "lut": util_row(text, r"CLB LUTs\*?"), "ff": util_row(text, "CLB Registers"),
           "bram": util_row(text, "Block RAM Tile"), "dsp": util_row(text, "DSPs"), "groups": {}, "lanes": [],
           "tok_fifos": []}
    head, body = table_rows((d / "post_route_util_hier.rpt").read_text(errors="replace"), "Utilization by Hierarchy")
    ci = {h: k for k, h in enumerate(head)}
    for r in body:
        raw = r[ci["Instance"]]
        depth = (len(raw) - len(raw.lstrip(" ")) - 1) // 2
        inst, mod = raw.strip(), r[ci["Module"]].strip()
        if depth != 1:
            continue
        lut, ff = int(r[ci["Total LUTs"]]), int(r[ci["FFs"]])
        g = out["groups"].setdefault(group_of(inst.strip("()"), mod), {"lut": 0, "ff": 0, "n": 0})
        g["lut"] += lut
        g["ff"] += ff
        g["n"] += 1
        if group_of(inst, mod) == "Lane, × L":
            out["lanes"].append((inst, lut, ff))
        if re.fullmatch(r"tok\d+_U", inst):           # Step Sequencer -> lane FIFO
            out["tok_fifos"].append((inst, lut, ff))
    return out


def worst_path(variant: str) -> dict | None:
    """The first path of worst_paths.rpt: slack, source and destination cells (shortened), logic levels."""
    f = ROOT / "build" / "ooc" / "kernel" / variant / "worst_paths.rpt"
    if not f.exists():
        return None
    t = f.read_text(errors="replace")
    g = lambda pat: (re.search(pat, t, re.M) or [None, "?"])[1]
    short = lambda c: re.sub(r"/[^/]*$", "", c)           # drop the pin
    return {"slack": g(r"^Slack \(\w+\) :\s*(\S+)ns"), "src": short(g(r"^\s*Source:\s*(\S+)")),
            "dst": short(g(r"^\s*Destination:\s*(\S+)")), "levels": g(r"^\s*Logic Levels:\s*(.+?)\s*$"),
            "route": g(r"^\s*Data Path Delay:.*route [\d.]+ns \(([\d.]+%)\)")}


# ---------------------------------------------------------------- the page
def pct(x: float | None, of: int) -> str:
    return "–" if x is None else f"{x:,.0f} ({100.0 * x / of:.1f}%)"


def main() -> None:
    variants = sys.argv[1:] or ["hls_L4", "rtl_L4"]
    H = {v: hls(v) for v in variants}
    O = {v: ooc(v) for v in variants}
    missing = [v for v in variants if H[v] is None]
    if missing:
        raise SystemExit(f"no HLS report for {missing}: run hls/bitap_build.py for them first")
    lane = {v: ("RTL systolic lane (blackbox)" if v.startswith("rtl") else "HLS one-cycle lane") for v in variants}
    L = {v: int(v.split("_L")[1]) for v in variants}

    md = ["# The kernel on the K26: HLS estimate and out-of-context implementation", "",
          "The whole kernel `bitap_kernel` (`hls/kernel/`), as Vitis HLS 2026.1 synthesized it "
          "(`hls/bitap_build.py`), then implemented out of context on `xck26-sfvc784-2LV-c` with "
          "Vivado 2026.1 at 100 MHz: synthesis, `opt_design`, `place_design`, `phys_opt_design`, "
          "`route_design` (`eval/ooc/kernel_ooc.tcl`). As for the lane alone (`eval/lane_ooc.md`), every "
          "port has a 0 ns input or output delay against `ap_clk`. The kernel's ports are its AXI4-Stream "
          "and `m_axi` interfaces; the memory-mapped queues, the interconnect and the Zynq are not included "
          "(the board overlay has them: `board/README.md`). Reproduce with `eval/ooc/run_kernel_ooc.sh` "
          "after `hls/bitap_build.py` (reports in `build/hls/<variant>/proj/sol/syn/report/` and "
          "`build/ooc/kernel/<variant>/`). Committed copies, made by `eval/collect_evidence.py`: "
          "`eval/evidence/hls/<variant>/` (the kernel's synthesis report, and one report per loop in "
          "`loops/`) and `eval/evidence/ooc/kernel/<variant>/` (post-route utilization, timing and worst "
          "paths).", "",
          f"Generated {date.today().isoformat()} by `eval/ooc/make_kernel_table.py`.", "",
          "## Whole kernel", "",
          "| Variant | Lane | HLS estimated clock | HLS LUTs | HLS FFs | HLS BRAM_18K | HLS DSP | "
          "Post-route at 100 MHz: WNS (ns) | WHS, reg to reg (ns) | WHS, from inputs (ns) | Met | fmax (MHz) = 1000 / (10 − WNS) | CLB LUTs | CLB registers | BRAM tiles | DSP |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for v in variants:
        h, o = H[v], O[v]
        hc = f"{h['est_ns']:.3f} ns ({h['fmax']:.0f} MHz)"
        if o:
            met = "yes" if o["wns"] >= 0 and o["whs_int"] >= 0 else "**no**"
            oc = (f"{o['wns']:+.3f} | {o['whs_int']:+.3f} | {o['whs']:+.3f} | {met} | {o['fmax']:.1f} | {pct(o['lut'], K26['lut'])} | "
                  f"{pct(o['ff'], K26['ff'])} | {o['bram']:g} | {o['dsp']:g}")
        else:
            oc = "not run | | | | | | | |"
        md.append(f"| {v} | {lane[v]} | {hc} | {h['lut']:,} | {h['ff']:,} | {h['bram18']} | {h['dsp']} | {oc} |")
    md += ["", "K26 PL: 117,120 CLB LUTs, 234,240 CLB registers, 144 BRAM tiles, 1,248 DSPs. "
           "The HLS columns are Vitis's estimate before Vivado; for the RTL lane Vitis does not estimate the "
           "blackbox and adds the figures declared in `hls/lane_rtl/bitap_lane_rtl.json` (1,272 LUTs and "
           "3,047 FFs per lane, from `eval/lane_ooc.md`). \"Met\" is setup and register-to-register hold. "
           "\"WHS, from inputs\" is the worst hold slack overall, which is on a path from an input port: a port's "
           "0 ns input delay has no clock-tree delay behind it, so a small negative slack there is an artifact "
           "of the out-of-context constraints (`eval/lane_ooc.md`).", ""]

    md += ["## Where the logic goes", "",
           "Each group sums all its instances (\"× L\": one per lane). Post-route numbers come from "
           "`post_route_util_hier.rpt`, HLS numbers from the instance table of `bitap_kernel_csynth.rpt` "
           "(its FIFOs from the FIFO row). Vivado synthesizes with its default `-flatten_hierarchy rebuilt`, "
           "which optimizes across task boundaries and then rebuilds the hierarchy, so logic can be counted "
           "in a neighbouring instance (a task's input FIFO, for example). The split between neighbours is "
           "approximate; the totals in the table above are exact.", "",
           "| Task | " + " | ".join(f"{v} LUTs (HLS → post-route) | {v} FFs (HLS → post-route)" for v in variants) + " |",
           "|---|" + "---|---|" * len(variants)]
    for name, _ in GROUPS:
        cells = []
        for v in variants:
            hg = H[v]["groups"].get(name)
            og = O[v]["groups"].get(name) if O[v] else None
            if not hg and not og:
                cells += ["–", "–"]
                continue
            hl = f"{hg['lut']:,}" if hg else "–"
            hf = f"{hg['ff']:,}" if hg else "–"
            ol = f"{og['lut']:,}" if og else "–"
            of = f"{og['ff']:,}" if og else "–"
            cells += [f"{hl} → {ol}", f"{hf} → {of}"]
        if any(c not in ("–", "– → 0") for c in cells):
            md.append(f"| {name} | " + " | ".join(cells) + " |")
    md.append("")

    if any(O[v] and O[v]["lanes"] for v in variants):
        md += ["## One lane inside the kernel (post-route)", "",
               "| Variant | Lane | Lanes | LUTs per lane | FFs per lane | LUTs in each token FIFO (`tok<l>_U`) | "
               "Lane + its token FIFO: LUTs, all lanes (per lane) |", "|---|---|---|---|---|---|---|"]
        for v in variants:
            if not (O[v] and O[v]["lanes"]):
                continue
            ls = O[v]["lanes"]
            luts, ffs = [x[1] for x in ls], [x[2] for x in ls]
            rng = lambda a: f"{min(a):,}" if min(a) == max(a) else f"{min(a):,}–{max(a):,}"
            toks = [x[1] for x in O[v]["tok_fifos"]]
            both = sum(luts) + sum(toks)
            md.append(f"| {v} | {lane[v]} | {len(ls)} | {rng(luts)} | {rng(ffs)} | {rng(toks) if toks else '–'} | "
                      f"{both:,} ({both / len(ls):,.0f}) |")
        md += ["", "The token FIFO is the lane's input FIFO, which the Step Sequencer writes. It is the same "
               "module in both kernels (`fifo_w147_d4_S`), and the Step Sequencer is the same size in both "
               "(previous table). So the extra LUTs that Vivado places in the token FIFOs of the HLS-lane "
               "kernel are the HLS lane's logic, moved across the boundary. The RTL lane latches each token before "
               "any logic (the token register in `rtl/bitap_lane.sv`), and its token FIFO holds only the FIFO. "
               "The lane plus its token FIFO is therefore the fair per-lane comparison. "
               "The RTL lane alone, out of context: 1,272 LUTs and 3,047 registers (`eval/lane_ooc.md`).", ""]
        crit = {v: worst_path(v) for v in variants if O[v]}
        if crit:
            md += ["## Worst path at 100 MHz", "", "From `worst_paths.rpt`:", "",
                   "| Variant | Slack (ns) | From | To | Logic levels | Route share |", "|---|---|---|---|---|---|"]
            for v, c in crit.items():
                if c:
                    md.append(f"| {v} | {c['slack']} | `{c['src']}` | `{c['dst']}` | {c['levels']} | {c['route']} |")
            md.append("")

    md += ["## Loops (Vitis HLS)", "",
           "Every loop in the kernel's tasks, from the `*_csynth.rpt` reports. A row covers all lane copies "
           "of a task; II is the initiation interval in cycles.", "",
           "| Task | Loop | " + " | ".join(f"{v}: II target / achieved, iteration latency" for v in variants) + " |",
           "|---|---|" + "---|" * len(variants)]
    keys = sorted({k for v in variants for k in H[v]["loops"]})
    for k in keys:
        cells = []
        for v in variants:
            s = H[v]["loops"].get(k)
            cells.append("–" if not s else "; ".join(f"{t} / {a}, {d}" for t, a, d, _ in sorted(s)))
        md.append(f"| `{k[0]}` | `{k[1]}` | " + " | ".join(cells) + " |")
    md.append("")
    OUT.write_text("\n".join(md))
    print("\n".join(md))
    print(f"-> {OUT}")


if __name__ == "__main__":
    main()
