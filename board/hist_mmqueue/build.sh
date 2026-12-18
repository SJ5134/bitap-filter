#!/usr/bin/env bash
# board/hist_mmqueue/build.sh -- build the board pipe-cleaner overlay on the ecs server. No board
# needed: the result is a directory to copy to the KV260.
#
#   board/hist_mmqueue/build.sh               # ~2 min of HLS and XSI, then ~20-30 min of Vivado
#
# 1. Copies the course's histogram demo (hwdesign demos/histogram, unchanged) into the work
#    directory and runs its own build for the mmqueue design with HIST_PART set to the K26: C
#    synthesis of hist_simple, then the demo's XSI checks of hist_mmqueue (must pass).
# 2. Writes the demo's five jobs for the board (export_vectors.py).
# 3. Builds the block design and bitstream (bd_hist_mmqueue.tcl).
# 4. Collects everything the board needs in <work>/overlay/:
#      hist_mmqueue.bit, hist_mmqueue.hwh, mem_in.bin, jobs.json, hist_mmqueue_host.py,
#      hist_mmqueue.ipynb
#
# Environment: HWDESIGN (default ~/hwdesign: the course repo), WAVEFLOW_PY (default its
# .venv/bin/python), WORK (default build/board/hist_mmqueue), JOBS (Vivado jobs, default 8),
# SKIP_DEMO=1 (reuse step 1's output from an earlier run).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/../.." && pwd)"
hw="${HWDESIGN:-$HOME/hwdesign}"
py="${WAVEFLOW_PY:-$hw/.venv/bin/python}"
work="${WORK:-$root/build/board/hist_mmqueue}"
export WAVEFLOW_PY="$py"
WAVEFLOW_RTL="$("$py" -c "import waveflow, pathlib; print(pathlib.Path(waveflow.__file__).parent / 'build' / 'rtl')")"
export WAVEFLOW_RTL

if [ "${SKIP_DEMO:-0}" = "1" ] && [ -d "$work/demo/proj_mmqueue/sol/syn/verilog" ]; then
  echo "== 1. (SKIP_DEMO=1: reusing $work/demo)"
else
echo "== 1. the course demo, mmqueue, synthesized for the K26"
rm -rf "$work/demo"
mkdir -p "$work/demo"
(cd "$hw/demos/histogram" && tar cf - --exclude='proj_*' --exclude='csim_proj_*' --exclude='xsi_*' \
    --exclude='results' --exclude='include' --exclude='__pycache__' .) | (cd "$work/demo" && tar xf -)
(cd "$work/demo" && HIST_PART=xck26-sfvc784-2LV-c "$py" hist_build.py --design mmqueue) > "$work/demo_build.log" 2>&1 \
  || { tail -40 "$work/demo_build.log"; echo "build.sh: the demo build failed ($work/demo_build.log)"; exit 1; }
grep -E "^xsi_(back_to_back|isolated):" "$work/demo_build.log"
fi

echo "== 2. the jobs, for the board"
"$py" "$here/export_vectors.py" "$work/demo" "$work/overlay"

echo "== 3. block design and bitstream (Vivado; log in $work/vivado.log)"
(cd "$work" && vivado -mode batch -nojournal -nolog -source "$here/bd_hist_mmqueue.tcl" \
    -tclargs "$work" "${JOBS:-8}") > "$work/vivado.log" 2>&1 \
  || { grep -E "ERROR|HIST_BD" "$work/vivado.log" | tail -20; echo "build.sh: Vivado failed ($work/vivado.log)"; exit 1; }
grep -E "HIST_BD_DONE" "$work/vivado.log"

echo "== 4. the overlay directory"
cp "$here/hist_mmqueue_host.py" "$here/hist_mmqueue.ipynb" "$work/overlay/"
ls -l "$work/overlay"
echo "build.sh: copy $work/overlay to the board (board/README.md)"
