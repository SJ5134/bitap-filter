#!/usr/bin/env python3
"""XSI of a synthesized Bitap kernel, on its own and inside the memory-mapped top, checked batch by batch.

Any HLS kernel with the Bitap kernel's external ports (s_cmd, s_done, m_axi_gmem0, m_axi_gmem1;
32-bit words; ap_ctrl_none) -- the bring-up kernel now, step 3's kernel later:

    python board/bitap/mm_build.py --verilog <proj>/sol/syn/verilog --top <kernel top> --set corner

  kernel   the kernel's RTL alone (tb_xsi_bitap_kernel.cpp): BitapCmds on s_cmd, back to back
  mm       rtl/bitap_mmqueue.v around it (tb_xsi_bitap_mmqueue.cpp): a host model writes the commands
           into qcmd and reads the responses from qresp over s_axi, as the A53 will; back to back,
           and with a gap of 2000 cycles between commands

Every result word, the untouched pair region and refused jobs' result blocks, and exactly one
response per batch are checked with board/bitap_jobs.py (responses matched by job_id). A missing
response fails the check rather than hanging: each run is bounded in cycles.

Work goes to build/mm/<top>/<set>/; results/summary.json there lists each run's cycles and checks,
and each batch's response cycle (from the mm runs). Needs the hwdesign-venv (waveflow) and Vivado.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "board"))
import bitap_jobs as bj  # noqa: E402

ADAPTOR_RTL = ("axi_slave_front.v", "mm_queue_in.v", "mm_queue_out.v", "mm_sync_fifo.v")


def adaptor_rtl() -> list[Path]:
    import waveflow
    d = Path(waveflow.__file__).resolve().parent / "build" / "rtl"
    return [d / f for f in ADAPTOR_RTL]


def kernel_rtl(vdir: Path) -> tuple[list, list[Path]]:
    """The file list for xvlog (Verilog, then -sv and the SystemVerilog files: a blackbox RTL lane
    comes as .sv) and the .dat initializers."""
    v = sorted(vdir.glob("*.v"))
    sv = sorted(vdir.glob("*.sv"), key=lambda p: (p.name != "bitap_pkg.sv", p.name))
    return v + (["-sv"] + sv if sv else []), sorted(vdir.glob("*.dat"))


def cycles_bound(jobs) -> int:
    work = sum(j.num_pairs * (bj.PAIR_WORDS + j.n + 40) for j in jobs if j.ok)
    return 4 * work + 200 * len(jobs) + 20000


def write_vectors(jobs, mem: np.ndarray, d: Path) -> None:
    from waveflow.utils.burst_io import write_burst_bundle
    shutil.rmtree(d, ignore_errors=True)
    write_burst_bundle([mem.astype(np.uint64)], d / "mem_in")
    write_burst_bundle([np.array(j.cmd(), dtype=np.uint64) for j in jobs], d / "s_cmd")


def read_bundle(d: Path) -> np.ndarray:
    from waveflow.utils.burst_io import read_burst_bundle
    parts = read_burst_bundle(d)
    return np.concatenate(parts).astype(np.uint32) if parts else np.zeros(0, np.uint32)


def run_kernel(vdir: Path, top: str, jobs, mem: np.ndarray, work: Path) -> dict:
    from waveflow.build.xsi_workspace import XsiWorkspace
    from waveflow.utils.burst_io import write_run_params
    rtl, dats = kernel_rtl(vdir)
    ws = XsiWorkspace(work / "xsi_kernel", top=top)
    ws.prepare(rtl_files=rtl, tb_name="tb_xsi_bitap_kernel",
               tb_cpp=(HERE / "tb_xsi_bitap_kernel.cpp").read_text().replace("@TOP@", top), init_files=dats)
    vec = work / "xsi_kernel" / "run"
    write_vectors(jobs, mem, vec)
    write_run_params(vec, mem_words=int(mem.size), resp_words=bj.RESP_WORDS * len(jobs),
                     n_cycles=cycles_bound(jobs), cmd_gap=0)
    log = ws.run(vectors_dir=vec)
    line = re.search(r"BITAP_XSI: .*", log)
    if not (vec / "mem_out").exists():
        raise SystemExit(f"kernel XSI wrote no memory:\n{log[-3000:]}")
    mem_out = read_bundle(vec / "mem_out")
    resp = read_bundle(vec / "s_done").tolist()
    fails = bj.check(jobs, mem, mem_out, resp)
    return {"result": line.group(0) if line else None, "passed": not fails, "failures": fails[:20]}


def run_mm(vdir: Path, top: str, jobs, mem: np.ndarray, work: Path, gaps=(0, 2000)) -> dict:
    from waveflow.build.xsi_workspace import XsiWorkspace
    from waveflow.utils.burst_io import write_run_params
    rtl, dats = kernel_rtl(vdir)
    rtl = [f"-d BITAP_KERNEL={top}", ROOT / "rtl" / "bitap_mmqueue.v"] + adaptor_rtl() + rtl
    ws = XsiWorkspace(work / "xsi_mm", top="bitap_mmqueue")
    ws.prepare(rtl_files=rtl, tb_name="tb_xsi_bitap_mmqueue",
               tb_cpp=(HERE / "tb_xsi_bitap_mmqueue.cpp").read_text(), init_files=dats)
    out = {}
    for gap in gaps:
        name = f"gap{gap}"
        vec = work / "xsi_mm" / name
        write_vectors(jobs, mem, vec)
        write_run_params(vec, mem_words=int(mem.size), njobs=len(jobs),
                         n_cycles=cycles_bound(jobs) + gap * len(jobs), cmd_gap=gap)
        log = ws.run(vectors_dir=vec)
        line = re.search(r"BITAP_MM_XSI: .*", log)
        if not (vec / "mem_out").exists():
            raise SystemExit(f"mm XSI ({name}) wrote no memory:\n{log[-3000:]}")
        mem_out = read_bundle(vec / "mem_out")
        resp = read_bundle(vec / "resp").tolist()
        fails = bj.check(jobs, mem, mem_out, resp)
        # the cycle each response's last word was read (resp/cycles.bin, one per word), by job_id
        cyc = {}
        cf = vec / "resp" / "cycles.bin"
        if cf.exists():
            cyc_all = np.fromfile(cf, dtype="<u8").tolist()
            for k in range(0, min(len(resp), len(cyc_all)) - 1, bj.RESP_WORDS):
                cyc[int(resp[k])] = int(cyc_all[k + 1])
        out[name] = {"result": line.group(0) if line else None, "passed": not fails, "failures": fails[:20],
                     "resp_cycle_by_job": cyc}
        (work / "results").mkdir(parents=True, exist_ok=True)
        (work / "results" / f"xsi_mm_{name}.log").write_text(log)
    return out


def run(vdir: Path, top: str, set_name: str, stages=("kernel", "mm")) -> dict:
    work = ROOT / "build" / "mm" / top / set_name
    (work / "results").mkdir(parents=True, exist_ok=True)
    jobs = bj.SETS[set_name]()
    mem = bj.save(jobs, work / "vectors")
    summary = {"top": top, "verilog": str(vdir), "set": set_name, "jobs": len(jobs),
               "pairs": sum(j.num_pairs for j in jobs if j.ok)}
    if "kernel" in stages:
        summary["kernel"] = run_kernel(vdir, top, jobs, mem, work)
        print(f"kernel XSI ({set_name}): {summary['kernel']['result']}: "
              f"{'PASS' if summary['kernel']['passed'] else 'FAIL'}")
        for f in summary["kernel"]["failures"][:5]:
            print("  ", f)
    if "mm" in stages:
        summary["mm"] = run_mm(vdir, top, jobs, mem, work)
        for name, r in summary["mm"].items():
            print(f"mm XSI {name} ({set_name}): {r['result']}: {'PASS' if r['passed'] else 'FAIL'}")
            for f in r["failures"][:5]:
                print("  ", f)
    (work / "results" / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    passed = all(summary[s]["passed"] for s in ("kernel",) if s in summary) and \
        all(r["passed"] for r in summary.get("mm", {}).values())
    summary["passed"] = passed
    (work / "results" / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--verilog", type=Path, required=True, help="the kernel's syn/verilog directory")
    ap.add_argument("--top", required=True, help="the kernel's top module")
    ap.add_argument("--set", action="append", choices=list(bj.SETS), help="vector sets (default: corner)")
    ap.add_argument("--stage", action="append", choices=["kernel", "mm"], help="default: both")
    a = ap.parse_args()
    ok = True
    for s in a.set or ["corner"]:
        ok &= run(a.verilog.resolve(), a.top, s, tuple(a.stage or ("kernel", "mm")))["passed"]
    print("mm_build: PASSED" if ok else "mm_build: FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
