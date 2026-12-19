#!/usr/bin/env python3
"""Build and check the Bitap kernel (step 3): headers, C simulation, C synthesis, XSI.

    python hls/bitap_build.py --through verify_csim                  # L=4, HLS lane, corner + rand1k
    python hls/bitap_build.py --lanes 1 --through verify_csim        # the one-lane kernel
    python hls/bitap_build.py --lane rtl --lanes 4                   # step 4: the RTL lane, through XSI
    python hls/bitap_build.py --set corner --set rand10k --set bj:perf_small
    python hls/bitap_build.py --sim host --through verify_csim       # no Vitis: g++ (hls/host_sim/)

Steps, each gated on the one before (--through stops after one):
    headers      include/ from schema/bitap_schema.py and Waveflow (framed movers, streamutils), and
                 lane_rtl/: one copy of the RTL lane's blackbox per lane, bitap_lane_rtl0..3
    lanecheck    one lane's tasks against step 1's lane vectors (g++): every step token equals
                 tokens.hex, every hit word rdump.txt's, every result expected.hex -- the shared
                 vectors the RTL testbenches replay, so the HLS packing and RTL unpacking agree
    csim         C simulation on every --set; every result word, untouched memory and one response
    (verify_csim)  per batch checked with board/bitap_jobs.check()
    synth        Vitis C synthesis; report and RTL in build/hls/<variant>/proj/sol/syn/
    xsi          the synthesized RTL under XSI through board/bitap/mm_build.py: the kernel alone and
    (verify_xsi)   inside rtl/bitap_mmqueue.v (commands back to back and 2,000 cycles apart)

Sets: step 1's vectors/<set>/ (corner, rand1k, rand10k, rand100k; made by model/gen_vectors.py if
missing), or board/bitap_jobs.py's sets as bj:<name> (bj:perf_small, bj:perf for throughput).
All the commands of a set are queued at once, so batches overlap in the kernel.

--sim host compiles the same kernel and testbench with g++ against hls/host_sim/ (a threaded
hls::task model whose FIFOs block at their declared depth) and the open-source ap_int headers
($AP_INT_INCLUDE, $XILINX_HLS/include, or a clone of github.com/Xilinx/HLS_arbitrary_Precision_Types
under build/). It is a fast check of the task network, not Vitis csim; --sim auto (default) uses
Vitis when vitis-run is on PATH.

Variant directory: build/hls/<lane>_L<lanes>/ (e.g. hls_L4, rtl_L4). The kernel's top is
bitap_kernel; board/bitap/build_overlay.sh takes build/hls/<variant>/proj/sol/syn/verilog.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "board"), str(ROOT / "board" / "bitap"), str(ROOT / "model"), str(ROOT / "schema")]
import bitap_jobs as bj  # noqa: E402
import gen_vectors as gv  # noqa: E402

TOP = "bitap_kernel"
BUILD = ROOT / "build" / "hls"
INC = BUILD / "include"
BB = BUILD / "lane_rtl"
KDIR = HERE / "kernel"
LANE_RTL = HERE / "lane_rtl"
STAGES = ["headers", "lanecheck", "csim", "synth", "xsi"]
ALIASES = {"verify_csim": "csim", "verify_xsi": "xsi"}


# ---------------------------------------------------------------- headers
def gen_include() -> Path:
    import bitap_schema as schema
    from waveflow.build.build import BuildConfig, BuildDag
    from waveflow.build.streamutils import MemStreamStep, StreamUtilsStep
    from waveflow.hw.dataschema import DataSchemaStep
    from waveflow.hw.mem_stream import MemRCmd, MemWCmd
    from waveflow.hw.mem_stream import SCHEMA_CLASSES as PLAIN_MOVER_SCHEMAS
    from waveflow.hw.mem_stream import WORD_BW_SUPPORTED as MEM_WORD_BW
    shutil.rmtree(INC, ignore_errors=True)
    dag = BuildDag()
    dag.add(StreamUtilsStep(output_dir="include"))
    dag.add(MemStreamStep(output_dir="include"))
    for cls in PLAIN_MOVER_SCHEMAS:
        dag.add(DataSchemaStep(cls, word_bw_supported=MEM_WORD_BW, include_dir="include"))
    for cls in (MemRCmd, MemWCmd):
        dag.add(DataSchemaStep(cls, word_bw_supported=MEM_WORD_BW, include_dir="include", framed=True))
    for cls in schema.SCHEMA_CLASSES:
        dag.add(DataSchemaStep(cls, word_bw_supported=schema.WORD_BW_SUPPORTED, include_dir="include", framed=True))
    res = dag.run(BuildConfig(root_dir=BUILD), force=True)
    bad = [k for k, r in res.items() if not r.success]
    if bad:
        raise SystemExit(f"header generation failed: {bad}")
    # the schema and the host packing must agree before anything runs
    c = dict(job_id=7, pair_addr=0x1234, res_addr=0xBEEF, num_pairs=3, m=100, n=128, K=5)
    got = [int(w) for w in schema.BitapCmd(**c).serialize(word_bw=32)]
    if got != bj.cmd_words(**c) or got != gv.cmd_words(**c):
        raise SystemExit(f"BitapCmd: schema packs {got}, bitap_jobs {bj.cmd_words(**c)}")
    return INC


def gen_lane_copies(max_lanes: int = 4) -> Path:
    """build/hls/lane_rtl/: lane l's own RTL blackbox, bitap_lane_rtl<l>, for l < max_lanes.

    When several hls::tasks run the same function, Vitis 2026.1 clones it (bitap_lane_rtl.10, .11,
    ...), and C synthesis segfaults on a cloned blackbox (hls/lane_rtl/README.md, rule 6). So each
    lane gets its own C function, RTL top and JSON, all made from the one description in
    hls/lane_rtl/ and rtl/bitap_lane_rtl.v:
      bitap_lane_rtl<l>.json  hls/lane_rtl/bitap_lane_rtl.json with the names changed. Lane 0's lists
                              the lane's .sv files (absolute paths) and its wrapper; the others list
                              only their wrapper, because Vitis refuses an RTL file name that two
                              blackboxes share ("Found multiple blackbox RTL file name ... reused")
      bitap_lane_rtl<l>.v     rtl/bitap_lane_rtl.v with the module renamed (Vitis instantiates a
                              blackbox under its C function's name: rule 4)
      bitap_lane_rtl<l>.cpp   the C model, hls/lane_rtl/bitap_lane_rtl.cpp, under the new name (each
                              copy needs its own file: Vitis csim names an object after its source)
    """
    shutil.rmtree(BB, ignore_errors=True)
    BB.mkdir(parents=True)
    desc = json.loads((LANE_RTL / "bitap_lane_rtl.json").read_text())
    wrapper = (ROOT / "rtl" / "bitap_lane_rtl.v").read_text()
    if wrapper.count("module bitap_lane_rtl (") != 1:
        raise SystemExit("rtl/bitap_lane_rtl.v: expected one 'module bitap_lane_rtl ('")
    lane_sv = [str((LANE_RTL / f).resolve()) for f in desc["rtl_files"] if not f.endswith("bitap_lane_rtl.v")]
    for l in range(max_lanes):
        fn = f"bitap_lane_rtl{l}"
        (BB / f"{fn}.cpp").write_text(
            f"// Generated by hls/bitap_build.py: lane {l}'s copy of the RTL lane's C model.\n"
            f"#define BITAP_LANE_RTL_FN {fn}\n#include \"{LANE_RTL / 'bitap_lane_rtl.cpp'}\"\n")
        (BB / f"{fn}.v").write_text(
            f"// Generated by hls/bitap_build.py: rtl/bitap_lane_rtl.v as module {fn} (lane {l}).\n"
            + wrapper.replace("module bitap_lane_rtl (", f"module {fn} ("))
        d = dict(desc, c_function_name=fn, rtl_top_module_name=fn,
                 c_files=[{"c_file": f"{fn}.cpp", "cflag": ""}], rtl_files=(lane_sv if l == 0 else []) + [f"{fn}.v"])
        (BB / f"{fn}.json").write_text(json.dumps(d, indent=4) + "\n")
    return BB


# ---------------------------------------------------------------- vector sets
def load_set(name: str) -> list:
    """bj.Job list for a set name: 'bj:<name>' (board/bitap_jobs.py) or a step-1 vectors/<name>/."""
    if name.startswith("bj:"):
        return bj.SETS[name[3:]]()
    d = ROOT / "vectors" / name
    if not (d / "jobs.json").exists():
        make, lane = gv.SETS[name]
        print(f"vectors/{name} missing: generating it (model/gen_vectors.py)")
        gv.write_set(make(), d, lane_files=lane)
    exp = [int(x, 16) for x in (d / "expected.hex").read_text().split()]
    jobs, k = [], 0
    for j in gv.load_set(d):
        if j.ok and j.pairs:
            reads = np.array([[gv.BASES.index(c) for c in r] for r, _ in j.pairs], np.uint8)
            refs = np.array([[gv.BASES.index(c) for c in f] for _, f in j.pairs], np.uint8)
            job = bj.Job(j.job_id, j.m, j.n, j.K, reads, refs, num_pairs=j.num_pairs)
            job.expected = np.array(exp[k:k + j.num_pairs], dtype=np.uint32)
            k += j.num_pairs
        else:
            job = bj.make_job(j.job_id, j.m, j.n, j.K, num_pairs=j.num_pairs)
        jobs.append(job)
    return jobs


# ---------------------------------------------------------------- Vitis
def have_vitis() -> bool:
    """vitis-run / vitis_hls on PATH, or WAVEFLOW_VITIS_PATH set (the ECS servers: /eda/xilinx/2026.1/Vitis)."""
    return (shutil.which("vitis-run") is not None or shutil.which("vitis_hls") is not None
            or bool(os.environ.get("WAVEFLOW_VITIS_PATH")))


def vitis(work: Path, stage: str, lane: str, nl: int, **env) -> str:
    from waveflow.toolchain import toolchain
    e = {"BK_STAGE": stage, "BK_LANE": lane, "BK_L": str(nl), "BK_PROJ": "proj", "BK_INC": str(INC),
         "BK_BB": str(BB), **env}
    try:
        r = toolchain.run_vitis_hls(HERE / "run.tcl", work_dir=work, capture_output=True, env=e)
        log = (r.stdout or "") + (r.stderr or "")
    except Exception as exc:
        log = "".join(s if isinstance(s, str) else (s or b"").decode(errors="replace")
                      for s in (getattr(exc, "stdout", ""), getattr(exc, "stderr", "")))
        (work / f"{stage}.log").write_text(log)
        raise SystemExit(f"{stage} failed; log {work / (stage + '.log')}\n{log[-4000:]}")
    (work / f"{stage}.log").write_text(log)
    if "BK_SUCCESS" not in log:
        raise SystemExit(f"{stage} did not finish; log {work / (stage + '.log')}\n{log[-4000:]}")
    return log


# ---------------------------------------------------------------- host compile (no Vitis)
def ap_int_include() -> Path:
    for cand in (os.environ.get("AP_INT_INCLUDE"),
                 os.environ.get("XILINX_HLS") and str(Path(os.environ["XILINX_HLS"]) / "include")):
        if cand and (Path(cand) / "ap_int.h").exists():
            return Path(cand)
    d = ROOT / "build" / "HLS_arbitrary_Precision_Types"
    if not (d / "include" / "ap_int.h").exists():
        subprocess.run(["git", "clone", "--depth", "1",
                        "https://github.com/Xilinx/HLS_arbitrary_Precision_Types.git", str(d)], check=True)
    return d / "include"


def host_binary(work: Path, lane: str, nl: int) -> Path:
    exe = work / "host_csim"
    lanes = [BB / f"bitap_lane_rtl{l}.cpp" for l in range(nl)] if lane == "rtl" else [KDIR / "bitap_lane_hls.cpp"]
    srcs = [KDIR / "bitap_kernel.cpp", KDIR / "tb_bitap_kernel.cpp", *lanes]
    cmd = [os.environ.get("CXX", "g++"), "-std=c++17", "-O2", "-pthread", "-w", "-DBITAP_HOST_SIM",
           f"-DBITAP_L={nl}", *(["-DLANE_RTL"] if lane == "rtl" else []),
           f"-I{HERE / 'host_sim'}", f"-I{ap_int_include()}", f"-I{INC}", f"-I{KDIR}",
           *map(str, srcs), "-o", str(exe)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    (work / "host_build.log").write_text(" ".join(cmd) + "\n" + r.stdout + r.stderr)
    if r.returncode:
        raise SystemExit(f"host compile failed:\n{r.stderr[-4000:]}")
    return exe


def lanecheck(work: Path, lane: str, sets: list[str]) -> dict:
    """One lane's tasks (Mask Generator, Step Sequencer, lane, Match Tracker) on step 1's lane vectors:
    every step token must equal tokens.hex, every hit word rdump.txt's, every result expected.hex.
    Host compile (tb_lane_tasks.cpp calls the tasks in sequence, with unbounded FIFOs)."""
    exe = work / "host_lanecheck"
    srcs = [KDIR / "tb_lane_tasks.cpp",
            HERE / "lane_rtl" / "bitap_lane_rtl.cpp" if lane == "rtl" else KDIR / "bitap_lane_hls.cpp"]
    cmd = [os.environ.get("CXX", "g++"), "-std=c++17", "-O2", "-pthread", "-w", "-DBITAP_HOST_SIM",
           "-DBITAP_UNBOUNDED_FIFOS", "-DBITAP_L=1", *(["-DLANE_RTL"] if lane == "rtl" else []),
           f"-I{HERE / 'host_sim'}", f"-I{ap_int_include()}", f"-I{INC}", f"-I{KDIR}",
           *map(str, srcs), "-o", str(exe)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"lanecheck compile failed:\n{r.stderr[-4000:]}")
    out = {}
    for s in sets:
        d = ROOT / "vectors" / s
        if s.startswith("bj:") or not (d / "tokens.hex").exists():
            continue
        words = (d / "pairs.hex").read_text().split()
        run = work / "lanecheck" / s
        shutil.rmtree(run, ignore_errors=True)
        run.mkdir(parents=True)
        with open(run / "lane_in.txt", "w") as f:
            for j in gv.load_set(d):
                if j.ok and j.num_pairs:
                    f.write(f"b {j.m} {j.n} {j.K} {j.num_pairs}\n")
                    for p in range(j.num_pairs):
                        f.write(" ".join(words[j.pair_addr + 16 * p: j.pair_addr + 16 * (p + 1)]) + "\n")
        r = subprocess.run([str(exe), str(run / "lane_in.txt"), str(run)], capture_output=True, text=True)
        if r.returncode:
            out[s] = {"passed": False, "failures": [r.stderr[-500:]]}
            continue
        want_hits = [l.split()[-1] for l in (d / "rdump.txt").read_text().splitlines()
                     if l and not l.startswith(("#", "pair"))]
        fails = []
        for name, got, want in (("token", (run / "tokens.hex").read_text().split(), (d / "tokens.hex").read_text().split()),
                                ("hit word", (run / "hits.hex").read_text().split(), want_hits),
                                ("result", (run / "results.hex").read_text().split(), (d / "expected.hex").read_text().split())):
            if len(got) != len(want):
                fails.append(f"{len(got)} {name}s, expected {len(want)}")
            bad = [k for k, (g, w) in enumerate(zip(got, want)) if g != w]
            if bad:
                fails.append(f"{len(bad)} {name}s differ; first #{bad[0]}: got {got[bad[0]]}, expected {want[bad[0]]}")
        out[s] = {"tokens": len(want_hits), "passed": not fails, "failures": fails}
        print(f"lanecheck ({lane} lane, {s}: {len(want_hits)} tokens, hits, results vs vectors/{s}): "
              f"{'PASS' if not fails else 'FAIL'}")
        for f in fails:
            print("  ", f)
    return out


# ---------------------------------------------------------------- the steps
def csim(work: Path, sim: str, lane: str, nl: int, sets: list[str]) -> dict:
    out = {}
    exe = host_binary(work, lane, nl) if sim == "host" else None
    for s in sets:
        jobs = load_set(s)
        vec = work / "csim" / s.replace(":", "_") / "vectors"
        res = vec.parent / "out"
        shutil.rmtree(vec.parent, ignore_errors=True)
        res.mkdir(parents=True)
        mem = bj.save(jobs, vec)
        if sim == "host":
            r = subprocess.run([str(exe), str(vec), str(res)], capture_output=True, text=True,
                               timeout=3600)
            log = r.stdout + r.stderr
            (vec.parent / "csim.log").write_text(log)
            if r.returncode:
                out[s] = {"passed": False, "failures": [log.strip()[-500:]]}
                print(f"csim ({sim}, {s}): FAIL\n  {log.strip()[-500:]}")
                continue
        else:
            vitis(work, "csim", lane, nl, BK_IN_DIR=str(vec), BK_OUT_DIR=str(res))
        fails = bj.check(jobs, mem, np.fromfile(res / "mem_out.bin", dtype="<u4"),
                         np.fromfile(res / "resp.bin", dtype="<u4").tolist())
        npairs = sum(j.num_pairs for j in jobs if j.ok)
        out[s] = {"jobs": len(jobs), "pairs": npairs, "passed": not fails, "failures": fails[:20]}
        print(f"csim ({sim}, {s}: {len(jobs)} jobs, {npairs} pairs): {'PASS' if not fails else 'FAIL'}")
        for f in fails[:8]:
            print("  ", f)
    return out


def synth(work: Path, lane: str, nl: int) -> dict:
    log = vitis(work, "synth", lane, nl)
    rpt = work / "proj" / "sol" / "syn" / "report" / f"{TOP}_csynth.rpt"
    text = rpt.read_text(errors="replace")
    tot = re.search(r"^\|Total\s*\|\s*(\d+)\|\s*(\d+)\|\s*(\d+)\|\s*(\d+)\|", text, re.M)
    fmax = re.search(r"Estimated Fmax: ([\d.]+) MHz", log)
    (work / "results").mkdir(exist_ok=True)
    shutil.copyfile(rpt, work / "results" / rpt.name)
    loops = {}
    # a loop row: |- NAME | latency min | max | iteration latency | II achieved | II target | trip count | pipelined |
    row = re.compile(r"^\s*\|-\s*(\w+)\s*\|\s*(\S+)\|\s*(\S+)\|\s*(\S+)\|\s*(\S+)\|\s*(\S+)\|([^|]*)\|\s*(\S+)\|", re.M)
    for r in sorted((work / "proj" / "sol" / "syn" / "report").glob("*_csynth.rpt")):
        for m in row.finditer(r.read_text(errors="replace")):
            loops[f"{r.stem.replace('_csynth', '')}/{m.group(1)}"] = {
                "ii": m.group(5), "ii_target": m.group(6), "depth": m.group(4),
                "trip": m.group(7).strip(), "pipelined": m.group(8)}
    return {"fmax_mhz": float(fmax.group(1)) if fmax else None,
            "bram": int(tot.group(1)) if tot else None, "dsp": int(tot.group(2)) if tot else None,
            "ff": int(tot.group(3)) if tot else None, "lut": int(tot.group(4)) if tot else None,
            "loops": loops, "verilog": str(work / "proj" / "sol" / "syn" / "verilog")}


def xsi(work: Path, variant: str, sets: list[str], stages) -> dict:
    import mm_build
    vdir = work / "proj" / "sol" / "syn" / "verilog"
    out = {}
    for s in sets:
        key = f"{variant}-{s.replace(':', '_')}"
        bj.SETS[key] = (lambda s=s: load_set(s))
        r = mm_build.run(vdir, TOP, key, stages)
        out[s] = {k: v for k, v in r.items() if k in ("kernel", "mm", "passed")}
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lane", choices=["hls", "rtl"], default="hls")
    ap.add_argument("--lanes", type=int, default=4, choices=[1, 2, 3, 4])
    ap.add_argument("--set", action="append", help="vectors/<set> or bj:<set> (default: corner, rand1k)")
    ap.add_argument("--xsi-set", action="append", help="sets for XSI (default: the --set list)")
    ap.add_argument("--through", default="xsi", choices=STAGES + list(ALIASES))
    ap.add_argument("--sim", choices=["auto", "vitis", "host"], default="auto")
    ap.add_argument("--xsi-stage", action="append", choices=["kernel", "mm"], help="default: both")
    a = ap.parse_args()
    through = ALIASES.get(a.through, a.through)
    sim = ("vitis" if have_vitis() else "host") if a.sim == "auto" else a.sim
    sets = a.set or ["corner", "rand1k"]
    variant = f"{a.lane}_L{a.lanes}"
    work = BUILD / variant
    (work / "results").mkdir(parents=True, exist_ok=True)
    summary = {"variant": variant, "top": TOP, "sim": sim, "sets": sets}

    def save():
        (work / "results" / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")

    gen_include()
    gen_lane_copies()
    print(f"headers: {INC}; RTL lane copies: {BB}")
    if through == "headers":
        return
    summary["lanecheck"] = lanecheck(work, a.lane, sets)
    save()
    if not all(r["passed"] for r in summary["lanecheck"].values()):
        print("bitap_build: FAILED (lanecheck)")
        sys.exit(1)
    if through == "lanecheck":
        return
    summary["csim"] = csim(work, sim, a.lane, a.lanes, sets)
    save()
    if not all(r["passed"] for r in summary["csim"].values()):
        print("bitap_build: FAILED (csim)")
        sys.exit(1)
    if through == "csim":
        print(f"bitap_build: PASSED through csim ({variant}, {sim})")
        return
    if not have_vitis():
        raise SystemExit("synth and XSI need Vitis/Vivado 2026.1 on PATH")
    summary["synth"] = synth(work, a.lane, a.lanes)
    save()
    print(f"synth: {json.dumps({k: v for k, v in summary['synth'].items() if k != 'loops'})}")
    for k, v in summary["synth"]["loops"].items():
        print(f"  loop {k}: II {v['ii']} (target {v['ii_target']}), iteration latency {v['depth']}, trip {v['trip']}")
    if through == "synth":
        return
    summary["xsi"] = xsi(work, variant, a.xsi_set or sets, tuple(a.xsi_stage or ("kernel", "mm")))
    save()
    ok = all(r["passed"] for r in summary["xsi"].values())
    print(f"bitap_build: {'PASSED' if ok else 'FAILED'} ({variant}); verilog {summary['synth']['verilog']}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
