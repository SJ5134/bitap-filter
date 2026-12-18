#!/usr/bin/env python3
"""Write the histogram demo's test jobs for the board: mem_in.bin and jobs.json.

    python board/hist_mmqueue/export_vectors.py <demo dir> <out dir>

Runs on the ecs server, in the hwdesign-venv, with the course demo's own golden (hist_golden.py,
hist_schema.py in <demo dir>), so the board needs neither waveflow nor the demo's sources:

    mem_in.bin   the memory image the XSI runs use (uint32, little endian): samples, and the
                 SENTINEL in every job's count block
    jobs.json    per job: job_id, n, shift, data_addr, cnt_addr (word offsets into mem_in), whether
                 the kernel accepts it, the five HistCmd words as the demo serializes them, and the
                 golden's counts; plus the constants the host needs (NBINS, MAX_N, SENTINEL, the
                 response length)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np


def main() -> None:
    demo, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    sys.path.insert(0, str(demo))
    import hist_golden as golden  # noqa: E402  (the course demo's)

    jobs = golden.test_jobs()
    out.mkdir(parents=True, exist_ok=True)
    golden.write_raw(out / "mem_in.bin", golden.memory_image(jobs))
    cmds = golden.cmd_bursts(jobs)
    info = {
        "mem_words": golden.MEM_WORDS, "nbins": golden.NBINS, "max_n": golden.MAX_N,
        "sentinel": golden.SENTINEL, "counts_base": golden.COUNTS_BASE,
        "resp_words": golden.resp_nwords(),
        "cmd_fields": ["job_id", "data_addr", "n", "cnt_addr", "shift"],
        "jobs": [{"job_id": j.job_id, "n": j.n, "shift": j.shift, "data_addr": j.data_addr,
                  "cnt_addr": j.cnt_addr, "ok": bool(j.ok), "status": int(j.status()),
                  "cmd_words": [int(w) for w in cmds[k]],
                  "golden_counts": [int(c) for c in j.counts()] if j.ok else None}
                 for k, j in enumerate(jobs)],
    }
    # The host rebuilds each command from the fields with the addresses moved to its buffer; check
    # here that the demo's serialization is the field order the host assumes.
    for j, w in zip(info["jobs"], cmds):
        if [int(x) for x in w] != [j[f] for f in info["cmd_fields"]]:
            raise SystemExit(f"HistCmd of job {j['job_id']} is not {info['cmd_fields']} in order: {list(w)}")
    (out / "jobs.json").write_text(json.dumps(info, indent=1) + "\n")
    print(f"wrote {out}/mem_in.bin and jobs.json: {len(jobs)} jobs")


if __name__ == "__main__":
    main()
