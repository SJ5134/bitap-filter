#!/usr/bin/env bash
# board/bitap/build_overlay.sh -- build the Bitap overlay for the KV260 on the ecs server. No board needed.
#
#   board/bitap/build_overlay.sh                                  # the bring-up kernel
#   board/bitap/build_overlay.sh <kernel syn/verilog dir> <top>   # any Bitap kernel (step 3's, HLS or RTL lane)
#
# 1. Gate: XSI of the kernel alone and inside rtl/bitap_mmqueue.v on the corner set
#    (board/bitap/mm_build.py); SKIP_XSI=1 skips it.
# 2. Block design and bitstream (board/bitap/bd_bitap.tcl), ~20-30 min.
# 3. The overlay directory, everything the board needs, in build/board/bitap/<top>/overlay/:
#      bitap.bit, bitap.hwh, bitap_host.py, bitap_jobs.py, bitap_host.ipynb, and vectors/<set>/ for
#      corner, rand10k, rand100k and perf (expected results from the golden model, here).
# For the bring-up kernel with no argument, its synthesized RTL is built first if it is missing
# (board/bringup/bringup_build.py --through synth).
#
# Environment: HWDESIGN (default ~/hwdesign), WAVEFLOW_PY (default its .venv/bin/python), JOBS
# (Vivado jobs, default 8), SKIP_XSI=1, SETS (default "corner rand10k rand100k perf").
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/../.." && pwd)"
hw="${HWDESIGN:-$HOME/hwdesign}"
py="${WAVEFLOW_PY:-$hw/.venv/bin/python}"

if [ $# -ge 2 ]; then
  vdir="$(cd "$1" && pwd)"; top="$2"
else
  vdir="$root/build/bringup/proj/sol/syn/verilog"; top="bitap_bringup"
  if [ ! -d "$vdir" ]; then
    echo "== 0. synthesizing the bring-up kernel"
    "$py" "$root/board/bringup/bringup_build.py" --through synth
  fi
fi
work="$root/build/board/bitap/$top"
mkdir -p "$work"
WAVEFLOW_RTL="$("$py" -c "import waveflow, pathlib; print(pathlib.Path(waveflow.__file__).parent / 'build' / 'rtl')")"
export WAVEFLOW_RTL

if [ "${SKIP_XSI:-0}" != "1" ]; then
  echo "== 1. XSI gate: $top alone and in bitap_mmqueue, corner set"
  "$py" "$here/mm_build.py" --verilog "$vdir" --top "$top" --set corner > "$work/xsi_gate.log" 2>&1 \
    || { tail -20 "$work/xsi_gate.log"; echo "build_overlay.sh: XSI gate failed ($work/xsi_gate.log)"; exit 1; }
  grep -E "XSI|mm_build" "$work/xsi_gate.log"
fi

echo "== 2. block design and bitstream (log: $work/vivado.log)"
(cd "$work" && vivado -mode batch -nojournal -nolog -source "$here/bd_bitap.tcl" \
    -tclargs "$work" "$vdir" "$top" "${JOBS:-8}") > "$work/vivado.log" 2>&1 \
  || { grep -E "ERROR|BITAP_BD" "$work/vivado.log" | grep -v "^#" | tail -20; echo "build_overlay.sh: Vivado failed"; exit 1; }
grep -E "^BITAP_BD_DONE" "$work/vivado.log"

echo "== 3. the overlay directory"
ov="$work/overlay"
cp "$root/board/bitap_host.py" "$root/board/bitap_jobs.py" "$root/board/bitap_host.ipynb" "$ov/"
for s in ${SETS:-corner rand10k rand100k perf}; do
  "$py" "$root/board/bitap_jobs.py" --set "$s" --out "$ov/vectors/$s"
done
echo "$top" > "$ov/KERNEL"
du -sh "$ov"
echo "build_overlay.sh: copy $ov to the board (board/README.md)"
