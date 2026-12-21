#!/usr/bin/env python3
"""Copy the raw evidence behind results.md from build/ (not committed) into eval/evidence/ (committed).

    python eval/collect_evidence.py            # whatever exists in this checkout's build/

The grader reads results.md and opens the files it cites, so each number there has a small, committed
report behind it. This copies only reports and summaries (no Vitis projects, no bulky logs):

  build/hls/<variant>/results/summary.json            -> eval/evidence/hls/<variant>/summary.json
      hls/bitap_build.py's record: csim per set (pass/fail, pairs), synthesis, XSI per set
  build/hls/<variant>/proj/sol/syn/report/bitap_kernel_csynth.rpt
                                                       -> eval/evidence/hls/<variant>/
  build/hls/<variant>/proj/sol/syn/report/*_Pipeline_*_csynth.rpt, bitap_lane_hls_csynth.rpt
                                                       -> eval/evidence/hls/<variant>/loops/
      each loop's II, iteration latency and trip count; one copy per task (lane l's copies of a
      per-lane task, bitap_stepseq_2_..., are identical and skipped)
  build/mm/bitap_kernel/<variant>-<set>/results/summary.json
                                                       -> eval/evidence/xsi/<variant>-<set>.json
      board/bitap/mm_build.py's XSI record: kernel alone and inside bitap_mmqueue.v, response cycles
  build/ooc/kernel/<variant>/{summary.txt,post_route_util*.rpt,worst_paths.rpt,post_route_timing.rpt}
                                                       -> eval/evidence/ooc/kernel/<variant>/
  build/ooc/<p>ns/ (the RTL lane alone)                -> eval/evidence/ooc/rtl_lane/<p>ns/
  build/ooc/hls_lane/<p>ns/ and the HLS lane's csynth report
                                                       -> eval/evidence/ooc/hls_lane/<p>ns/
  build/board/bitap/<top>/{utilization,utilization_hier,timing_summary}.rpt (an overlay build)
                                                       -> eval/evidence/board/<top>/

Builds made in different accounts (each of us ran some variants) each run this in their own
checkout. Where both checkouts hold the same variant (both built hls_L4), the second run overwrites
the first's copy: check `git diff eval/evidence` and keep the copy the documents cite.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
B, E = ROOT / "build", ROOT / "eval" / "evidence"
OOC_FILES = ("summary.txt", "post_route_util.rpt", "post_route_util_hier.rpt", "worst_paths.rpt",
             "post_route_timing.rpt")


def put(src: Path, dst: Path, copied: list) -> None:
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        copied.append(dst)


def main() -> None:
    copied: list[Path] = []
    for v in sorted(p.name for p in (B / "hls").glob("*_L*") if p.is_dir()):
        put(B / "hls" / v / "results" / "summary.json", E / "hls" / v / "summary.json", copied)
        rdir = B / "hls" / v / "proj" / "sol" / "syn" / "report"
        put(rdir / "bitap_kernel_csynth.rpt", E / "hls" / v / "bitap_kernel_csynth.rpt", copied)
        for r in sorted(rdir.glob("*_csynth.rpt")):
            loop = "_Pipeline_" in r.name or r.name == "bitap_lane_hls_csynth.rpt"
            if loop and not re.match(r"bitap_\w+?_\d+_(Pipeline_|csynth)", r.name):
                put(r, E / "hls" / v / "loops" / r.name, copied)
    for d in sorted((B / "mm" / "bitap_kernel").glob("*_L*-*")):   # <variant>-<set>; not the overlay's
        put(d / "results" / "summary.json", E / "xsi" / f"{d.name}.json", copied)   # XSI gate (corner/)
    for d in sorted((B / "ooc" / "kernel").glob("*")):
        for f in OOC_FILES:
            put(d / f, E / "ooc" / "kernel" / d.name / f, copied)
    for d in sorted((B / "ooc").glob("*ns")):
        for f in OOC_FILES:
            put(d / f, E / "ooc" / "rtl_lane" / d.name / f, copied)
    for d in sorted((B / "ooc" / "hls_lane").glob("*ns")):
        for f in OOC_FILES:
            put(d / f, E / "ooc" / "hls_lane" / d.name / f, copied)
        put(B / "hls" / f"lane_hls_{d.name}" / "proj" / "sol" / "syn" / "report" / "bitap_lane_hls_csynth.rpt",
            E / "ooc" / "hls_lane" / d.name / "bitap_lane_hls_csynth.rpt", copied)
    for d in sorted((B / "board" / "bitap").glob("*")):
        for f in ("utilization.rpt", "utilization_hier.rpt", "timing_summary.rpt"):
            put(d / f, E / "board" / d.name / f, copied)
    size = sum(p.stat().st_size for p in copied)
    for p in copied:
        print(p.relative_to(ROOT))
    print(f"{len(copied)} files, {size / 1024:.0f} KB -> {E.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
