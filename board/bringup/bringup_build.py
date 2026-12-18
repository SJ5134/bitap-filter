#!/usr/bin/env python3
"""Build and check the bring-up kernel: headers, C simulation, C synthesis, then XSI on its own and
inside rtl/bitap_mmqueue.v (board/bitap/mm_build.py).

    python board/bringup/bringup_build.py                     # corner set: csim, synth, XSI
    python board/bringup/bringup_build.py --set corner --set rand1k --set perf_small

The bring-up kernel (bitap_bringup.cpp) stands in for step 3's kernel so that the board path --
memory-mapped top, block design, bitstream, host code -- can be built and tested now. Its synthesized
RTL is in build/bringup/proj/sol/syn/verilog/, which board/bitap/build_overlay.sh takes.

Checks before anything runs:
  - the provisional BitapCmd/BitapResp (bitap_schema_bringup.py) serialize to the words
    board/bitap_jobs.py packs by hand, and, if step 1's schema/bitap_schema.py exists, to the words
    its BitapCmd/BitapResp give: the bring-up kernel and the real one must read the same commands.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "board"))
sys.path.insert(0, str(ROOT / "board" / "bitap"))
sys.path.insert(0, str(HERE))
import bitap_jobs as bj  # noqa: E402
import bitap_schema_bringup as schema  # noqa: E402

WORK = ROOT / "build" / "bringup"


def check_schema() -> list[str]:
    notes = []
    samples = [dict(job_id=7, pair_addr=0x1234, res_addr=0xBEEF, num_pairs=3, m=100, n=128, K=5),
               dict(job_id=0xFFFFFFFF, pair_addr=0, res_addr=1, num_pairs=0, m=129, n=0, K=8)]
    for c in samples:
        got = [int(w) for w in schema.BitapCmd(**c).serialize(word_bw=32)]
        want = bj.cmd_words(**c)
        if got != want:
            raise SystemExit(f"BitapCmd {c}: Waveflow packs {got}, bitap_jobs packs {want}")
    r = [int(w) for w in schema.BitapResp(job_id=9, status=schema.BitapStatus.BAD_PARAMS).serialize(word_bw=32)]
    if r != [9, bj.STATUS_BAD_PARAMS]:
        raise SystemExit(f"BitapResp packs {r}")
    step1 = ROOT / "schema" / "bitap_schema.py"
    if step1.exists():
        spec = importlib.util.spec_from_file_location("bitap_schema_step1", step1)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for c in samples[:1]:
            got = [int(w) for w in mod.BitapCmd(**c).serialize(word_bw=32)]
            if got != bj.cmd_words(**c):
                raise SystemExit(f"schema/bitap_schema.py packs BitapCmd {c} as {got}, "
                                 f"the bring-up kernel and bitap_jobs as {bj.cmd_words(**c)}")
        notes.append("schema/bitap_schema.py: BitapCmd packs the same words")
    else:
        notes.append("schema/bitap_schema.py not there yet: checked against the plan's field table only")
    return notes


def gen_include() -> Path:
    from waveflow.build.build import BuildConfig, BuildDag
    from waveflow.build.streamutils import MemStreamStep, StreamUtilsStep
    from waveflow.hw.dataschema import DataSchemaStep
    from waveflow.hw.mem_stream import SCHEMA_CLASSES as PLAIN_MOVER_SCHEMAS
    from waveflow.hw.mem_stream import WORD_BW_SUPPORTED as MEM_WORD_BW
    inc = WORK / "include"
    shutil.rmtree(inc, ignore_errors=True)
    dag = BuildDag()
    dag.add(StreamUtilsStep(output_dir="include"))
    dag.add(MemStreamStep(output_dir="include"))
    for cls in PLAIN_MOVER_SCHEMAS:
        dag.add(DataSchemaStep(cls, word_bw_supported=MEM_WORD_BW, include_dir="include"))
    for cls in schema.SCHEMA_CLASSES:
        dag.add(DataSchemaStep(cls, word_bw_supported=schema.WORD_BW_SUPPORTED, include_dir="include"))
    res = dag.run(BuildConfig(root_dir=WORK), force=True)
    bad = [k for k, r in res.items() if not r.success]
    if bad:
        raise SystemExit(f"header generation failed: {bad}")
    return inc


def vitis(stage: str, **env) -> str:
    from waveflow.toolchain import toolchain
    e = {"BU_STAGE": stage, "BU_PROJ": "proj", "BU_INC": str(WORK / "include"), **env}
    try:
        r = toolchain.run_vitis_hls(HERE / "run.tcl", work_dir=WORK, capture_output=True, env=e)
        log = (r.stdout or "") + (r.stderr or "")
    except Exception as exc:
        log = "".join(s if isinstance(s, str) else (s or b"").decode(errors="replace")
                      for s in (getattr(exc, "stdout", ""), getattr(exc, "stderr", "")))
        (WORK / f"{stage}.log").write_text(log)
        raise SystemExit(f"{stage} failed; log {WORK / (stage + '.log')}\n{log[-4000:]}")
    (WORK / f"{stage}.log").write_text(log)
    if "BU_SUCCESS" not in log:
        raise SystemExit(f"{stage} did not finish; log {WORK / (stage + '.log')}\n{log[-4000:]}")
    return log


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", action="append", choices=list(bj.SETS), help="XSI vector sets (default: corner)")
    ap.add_argument("--through", choices=["csim", "synth", "xsi"], default="xsi")
    a = ap.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "results").mkdir(exist_ok=True)
    summary = {"schema": check_schema()}
    print("\n".join(summary["schema"]))

    gen_include()
    # C simulation on the corner set
    jobs = bj.corner_jobs()
    vec = WORK / "csim_vectors"
    mem = bj.save(jobs, vec)
    out = WORK / "csim_out"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    vitis("csim", BU_IN_DIR=str(vec), BU_OUT_DIR=str(out))
    fails = bj.check(jobs, mem, np.fromfile(out / "mem_out.bin", dtype="<u4"),
                     np.fromfile(out / "resp.bin", dtype="<u4").tolist())
    summary["csim"] = {"jobs": len(jobs), "passed": not fails, "failures": fails[:20]}
    print(f"csim (corner, {len(jobs)} jobs): {'PASS' if not fails else 'FAIL'}")
    for f in fails[:10]:
        print("  ", f)
    if fails:
        raise SystemExit(1)
    if a.through == "csim":
        return

    log = vitis("synth")
    rpt = WORK / "proj" / "sol" / "syn" / "report" / "bitap_bringup_csynth.rpt"
    text = rpt.read_text(errors="replace")
    tot = re.search(r"^\|Total\s*\|\s*(\d+)\|\s*(\d+)\|\s*(\d+)\|\s*(\d+)\|", text, re.M)
    fmax = re.search(r"Estimated Fmax: ([\d.]+) MHz", log)
    ii = re.findall(r"\|\s*[-+o]\s+(STEP|LOAD)\s*\|.*", text)
    summary["synth"] = {"fmax_mhz": float(fmax.group(1)) if fmax else None,
                        "bram": int(tot.group(1)) if tot else None, "dsp": int(tot.group(2)) if tot else None,
                        "ff": int(tot.group(3)) if tot else None, "lut": int(tot.group(4)) if tot else None,
                        "loops": [l.strip() for l in ii]}
    shutil.copyfile(rpt, WORK / "results" / rpt.name)
    print(f"synth: {summary['synth']}")
    if a.through == "synth":
        return

    import mm_build
    vdir = WORK / "proj" / "sol" / "syn" / "verilog"
    ok = True
    for s in a.set or ["corner"]:
        r = mm_build.run(vdir, "bitap_bringup", s)
        summary[f"xsi_{s}"] = {k: v for k, v in r.items() if k in ("kernel", "mm", "passed")}
        ok &= r["passed"]
    (WORK / "results" / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print("bringup_build: PASSED" if ok else "bringup_build: FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
