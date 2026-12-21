#!/usr/bin/env python3
"""The board numbers for eval/: post-implementation utilization and timing of an overlay build, and
the board run's results.

    python board/bitap/report.py impl build/board/bitap/<top>          # -> eval/board_impl.md
    python board/bitap/report.py results <bitap_results.json> [...]    # -> eval/board_results.md

`impl` reads utilization.rpt, utilization_hier.rpt and timing_summary.rpt that bd_bitap.tcl writes
next to the overlay. `results` reads the JSON bitap_host.py writes on the board (copy it back first);
several files (e.g. one per kernel) make one table each.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _util_rows(text: str) -> dict:
    """label -> (used, available, util %) from report_utilization's tables (Used | Fixed | Prohibited
    | Available | Util%); the first table that has the label wins."""
    want = ("CLB LUTs", "LUT as Logic", "LUT as Memory", "CLB Registers", "CARRY8", "Block RAM Tile",
            "URAM", "DSPs")
    out = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.split("|")[1:-1]]
        if len(cells) >= 5:
            label = cells[0].rstrip("*").strip()
            if label in want and label not in out:
                out[label] = (cells[1], cells[-2], cells[-1])
    return out


def impl(work: Path) -> str:
    util = _util_rows((work / "utilization.rpt").read_text(errors="replace"))
    tim = (work / "timing_summary.rpt").read_text(errors="replace")
    m = re.search(r"WNS\(ns\)\s+TNS\(ns\).*?\n\s*-+.*?\n\s*([-\d.]+)\s+([-\d.]+)\s+\d+\s+\d+\s+([-\d.]+)", tim, re.S)
    wns, whs = (m.group(1), m.group(3)) if m else ("?", "?")
    hier = (work / "utilization_hier.rpt").read_text(errors="replace") if (work / "utilization_hier.rpt").exists() else ""
    kern = [l for l in hier.splitlines() if re.match(r"^\|\s+u_kernel\s", l) or re.match(r"^\|\s+bitap_mmqueue_0\s", l)]
    top = (work / "overlay" / "KERNEL").read_text().strip() if (work / "overlay" / "KERNEL").exists() else work.name
    rows = "\n".join(f"| {k} | {v[0]} | {v[1]} | {v[2]} |" for k, v in util.items())
    hier_txt = ("\n\nFrom `utilization_hier.rpt` (the memory-mapped top, and the kernel inside it):\n\n```\n"
                + "\n".join(kern) + "\n```") if kern else ""
    return f"""# Bitap overlay, post-implementation (kernel `{top}`)

`board/bitap/build_overlay.sh`: `rtl/bitap_mmqueue.v` around the kernel, in the KV260 block design
(`board/bitap/bd_bitap.tcl`), Vivado 2026.1, `pl_clk0` = 100 MHz. Whole design (PS, SmartConnects,
adaptor and kernel). Timing: WNS {wns} ns, WHS {whs} ns. Reports: `utilization.rpt`,
`utilization_hier.rpt` and `timing_summary.rpt` in `build/board/bitap/{work.name}/`, committed in
`eval/evidence/board/{work.name}/` by `eval/collect_evidence.py`.

| Resource | Used | Available | % |
|---|---|---|---|
{rows}{hier_txt}
"""


def results(files: list[Path]) -> str:
    out = ["# Bitap overlay on the KV260: board results", ""]
    for f in files:
        r = json.loads(f.read_text())
        src = f.resolve().relative_to(ROOT) if f.resolve().is_relative_to(ROOT) else f
        out += [f"## {r.get('overlay', f.name)} ({r.get('date', '')})", "",
                f"Overall: {'PASS' if r.get('passed') else 'FAIL'}. Queues at {r.get('base')}. Source: `{src}`.", "",
                "| Set | Batches | Pairs | Time (ms) | Result |", "|---|---|---|---|---|"]
        perf = None
        for name, s in r["sets"].items():
            if isinstance(s, list):
                perf = (name, s)
                continue
            out.append(f"| {name} | {s['jobs']} | {s['pairs']} | {s['seconds'] * 1e3:.1f} | "
                       f"{'PASS' if s['passed'] else 'FAIL: ' + '; '.join(s['failures'][:2])} |")
        if perf:
            out += ["", f"Throughput ({perf[0]}): one batch alone in the kernel, wall time from the first "
                    "command word to its response, median of the runs.", "",
                    "| m | n | K | Pairs | Time (ms) | ns per pair | M pairs/s | Result |", "|---|---|---|---|---|---|---|---|"]
            for row in perf[1]:
                out.append(f"| {row['m']} | {row['n']} | {row['K']} | {row['pairs']} | {row['seconds'] * 1e3:.2f} | "
                           f"{row['seconds'] * 1e9 / row['pairs']:.1f} | "
                           f"{row['pairs_per_s'] / 1e6:.3f} | {'PASS' if row['passed'] else 'FAIL'} |")
        out.append("")
    return "\n".join(out)


def main() -> None:
    if len(sys.argv) < 3 or sys.argv[1] not in ("impl", "results"):
        print(__doc__)
        sys.exit(2)
    if sys.argv[1] == "impl":
        text, dst = impl(Path(sys.argv[2]).resolve()), ROOT / "eval" / "board_impl.md"
    else:
        text, dst = results([Path(p) for p in sys.argv[2:]]), ROOT / "eval" / "board_results.md"
    dst.write_text(text)
    print(f"wrote {dst}")


if __name__ == "__main__":
    main()
