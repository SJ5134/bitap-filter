#!/usr/bin/env python3
"""Prove the Vitis HLS RTL-blackbox flow for the lane: C simulation, synthesis and XSI of bb_top.

bb_top (bb_top.cpp) is a three-task hls::task design, s_in -> src -> lane -> sink -> s_out, whose
lane is an RTL blackbox: the pass-through stub (bitap_lane_stub.v, --lane stub) or the real lane
(rtl/bitap_lane.sv through ../lane_rtl/bitap_lane_rtl.json, --lane rtl). Every hit word is checked:

    stub   hit = {last, d = dmax, found = first, i} of each random token
    rtl    the hit words of a vector set's rdump.txt, for the tokens of its tokens.hex

Steps, each one gated on the one before:
    vectors  s_in (5 words per token) and the expected hit words
    csim     Vitis C simulation (the blackbox's C body), checked
    synth    Vitis C synthesis (the blackbox's RTL), its report kept
    xsi      the synthesized RTL plus the blackbox RTL under XSI with Waveflow's AXI4-Stream models,
             twice: free-running, and with random stalls on both streams; checked

    python hls/bb_stub/bb_build.py --lane stub                       # the Thursday-night check
    python hls/bb_stub/bb_build.py --lane stub --wrap 1              # called from a task body: synthesis
                                                                     # fails (HLS 200-1918), as recorded
    python hls/bb_stub/bb_build.py --lane rtl --vec build/vectors/corner

Work goes to build/hls_bb/<lane>_w<wrap>/; results/summary.json there says what passed. Needs the
hwdesign-venv (waveflow) and Vitis/Vivado 2026.1 on PATH.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TOK_WORDS = 5

RTL_LANE = [ROOT / "rtl" / f for f in ("bitap_pkg.sv", "bitap_pe.sv", "bitap_array.sv", "bitap_lane.sv",
                                      "bitap_lane_rtl.v")]


# ---------------------------------------------------------------- vectors
def stub_hit(t: int) -> int:
    i, first, last, dmax = (t >> 128) & 0x7F, (t >> 135) & 1, (t >> 136) & 1, (t >> 144) & 7
    return i | (first << 7) | (dmax << 8) | (last << 11)


def stub_vectors(n: int, seed: int = 6463):
    rng = random.Random(seed)
    toks = [rng.getrandbits(147) for _ in range(n)]
    return toks, [stub_hit(t) for t in toks]


def rtl_vectors(vec: Path):
    toks = [int(l, 16) for l in (vec / "tokens.hex").read_text().split() if l and not l.startswith("#")]
    hits = []
    for line in (vec / "rdump.txt").read_text().splitlines():
        if not line or line.startswith("#") or line.startswith("pair"):
            continue
        hits.append(int(line.split()[-1], 16))
    if len(toks) != len(hits):
        raise SystemExit(f"{vec}: {len(toks)} tokens but {len(hits)} hit words")
    return toks, hits


def tok_words(toks) -> np.ndarray:
    out = []
    for t in toks:
        out += [(t >> (32 * w)) & 0xFFFFFFFF for w in range(TOK_WORDS)]
    return np.array(out, dtype=np.uint32)


def check(stage: str, got: np.ndarray, want: list[int]) -> list[str]:
    fails = []
    if len(got) != len(want):
        fails.append(f"{stage}: {len(got)} hit words, expected {len(want)}")
    for k, (g, w) in enumerate(zip(got.tolist(), want)):
        if (g & 0xFFF) != w or (g >> 12):
            fails.append(f"{stage}: hit word {k}: got {g:#05x}, expected {w:#05x}")
            if len(fails) > 10:
                break
    return fails


# ---------------------------------------------------------------- Vitis
def vitis(work: Path, stage: str, lane: int, wrap: int, **env) -> str:
    from waveflow.toolchain import toolchain
    e = {"BB_STAGE": stage, "BB_LANE": str(lane), "BB_WRAP": str(wrap), "BB_PROJ": "proj", **env}
    try:
        r = toolchain.run_vitis_hls(HERE / "run.tcl", work_dir=work, capture_output=True, env=e)
        log = (r.stdout or "") + (r.stderr or "")
    except Exception as exc:
        log = "".join(s if isinstance(s, str) else (s or b"").decode(errors="replace")
                      for s in (getattr(exc, "stdout", ""), getattr(exc, "stderr", "")))
        (work / f"{stage}.log").write_text(log)
        raise SystemExit(f"{stage} failed ({exc}); log: {work / (stage + '.log')}\n{log[-4000:]}")
    (work / f"{stage}.log").write_text(log)
    if "BB_SUCCESS" not in log:
        raise SystemExit(f"{stage} did not finish; log: {work / (stage + '.log')}\n{log[-4000:]}")
    return log


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lane", choices=["stub", "rtl"], default="stub")
    ap.add_argument("--wrap", type=int, choices=[0, 1], default=0)
    ap.add_argument("--vec", type=Path, default=ROOT / "build" / "vectors" / "corner",
                    help="--lane rtl: the vector set (tokens.hex, rdump.txt)")
    ap.add_argument("--through", choices=["csim", "synth", "xsi"], default="xsi")
    ap.add_argument("--tokens", type=int, default=400, help="--lane stub: random tokens")
    a = ap.parse_args()

    lane = 0 if a.lane == "stub" else 1
    work = ROOT / "build" / "hls_bb" / f"{a.lane}_w{a.wrap}"
    shutil.rmtree(work, ignore_errors=True)
    (work / "results").mkdir(parents=True)
    summary = {"lane": a.lane, "wrap": a.wrap, "steps": {}}

    def done(step, info):
        summary["steps"][step] = info
        (work / "results" / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(f"{step}: {info}")

    # vectors
    toks, hits = stub_vectors(a.tokens) if lane == 0 else rtl_vectors(a.vec.resolve())
    vec = work / "vectors"
    vec.mkdir()
    words = tok_words(toks)
    words.tofile(vec / "s_in.bin")
    (vec / "n_hits.txt").write_text(f"{len(hits)}\n")
    done("vectors", {"tokens": len(toks), "words": int(words.size),
                     "source": "random" if lane == 0 else str(a.vec)})

    # csim
    out = work / "csim_out"
    out.mkdir()
    vitis(work, "csim", lane, a.wrap, BB_IN_DIR=str(vec), BB_OUT_DIR=str(out))
    got = np.fromfile(out / "s_out.bin", dtype=np.uint32)
    fails = check("csim", got, hits)
    done("csim", {"hit_words": int(got.size), "passed": not fails, "failures": fails})
    if fails:
        raise SystemExit("\n".join(fails))
    if a.through == "csim":
        return

    # synth
    log = vitis(work, "synth", lane, a.wrap)
    vdir = work / "proj" / "sol" / "syn" / "verilog"
    rpt = work / "proj" / "sol" / "syn" / "report" / "bb_top_csynth.rpt"
    shutil.copyfile(rpt, work / "results" / "bb_top_csynth.rpt")
    fmax = re.search(r"Estimated Fmax: ([\d.]+) MHz", log)
    rtl_out = sorted(p.name for p in vdir.iterdir())
    done("synth", {"estimated_fmax_mhz": float(fmax.group(1)) if fmax else None, "rtl_files": rtl_out})
    if a.through == "synth":
        return

    # xsi
    from waveflow.build.xsi_workspace import XsiWorkspace
    from waveflow.utils.burst_io import read_burst_bundle, write_burst_bundle, write_run_params

    rtl = sorted(vdir.glob("*.v")) + sorted(vdir.glob("*.sv"))
    names = {p.name for p in rtl}
    # The blackbox RTL: Vitis may or may not copy it into syn/verilog; add what is missing.
    bb_rtl = [HERE / "bitap_lane_stub.v"] if lane == 0 else RTL_LANE
    rtl += [p for p in bb_rtl if p.name not in names]
    # xvlog reads the list as Verilog unless told otherwise; the real lane is SystemVerilog.
    sv = [p for p in rtl if p.suffix == ".sv"]
    v = [p for p in rtl if p.suffix != ".sv"]
    sv_order = sorted(sv, key=lambda p: (p.name != "bitap_pkg.sv", p.name))
    rtl_list = v + (["-sv"] + sv_order if sv_order else [])
    ws = XsiWorkspace(work / "xsi", top="bb_top")
    ws.prepare(rtl_files=rtl_list, tb_name="tb_xsi_bb_top",
               tb_cpp=(HERE / "tb_xsi_bb_top.cpp").read_text(), init_files=sorted(vdir.glob("*.dat")))
    xsi = {}
    for scen, (sin, sout) in {"free": (0, 0), "stalls": (30, 50)}.items():
        sv_dir = work / "xsi" / scen
        shutil.rmtree(sv_dir, ignore_errors=True)
        write_burst_bundle([words.astype(np.uint64)], sv_dir / "s_in")
        write_run_params(sv_dir, n_hits=len(hits), n_cycles=40 * len(toks) + 20000,
                         s_in_stall=sin, s_out_stall=sout)
        log = ws.run(vectors_dir=sv_dir)
        (work / "results" / f"xsi_{scen}.log").write_text(log)
        line = re.search(r"BB_XSI: .*", log)
        if not (sv_dir / "s_out").exists():
            raise SystemExit(f"xsi {scen}: no s_out written\n{log[-4000:]}")
        got = np.concatenate(read_burst_bundle(sv_dir / "s_out")).astype(np.uint32) \
            if read_burst_bundle(sv_dir / "s_out") else np.zeros(0, np.uint32)
        fails = check(f"xsi_{scen}", got, hits)
        xsi[scen] = {"result": line.group(0) if line else None, "hit_words": int(got.size),
                     "passed": not fails, "failures": fails}
        print(f"xsi {scen}: {xsi[scen]['result']}: {'PASS' if not fails else 'FAIL'}")
    done("xsi", xsi)
    if any(not x["passed"] for x in xsi.values()):
        raise SystemExit("XSI check failed")
    print(f"bb_build: lane {a.lane}, wrap {a.wrap}: csim, synth and XSI passed ({work / 'results'})")


if __name__ == "__main__":
    sys.exit(main())
