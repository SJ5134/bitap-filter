#!/usr/bin/env bash
# eval/ooc/run_kernel_ooc.sh -- out-of-context implementation of each synthesized kernel variant at
# 100 MHz, in parallel, then eval/kernel_ooc.md from their reports and the HLS reports.
#
#   eval/ooc/run_kernel_ooc.sh                  # hls_L4 and rtl_L4
#   eval/ooc/run_kernel_ooc.sh rtl_L4 hls_L1    # chosen variants
#
# Each variant must have been synthesized first (python hls/bitap_build.py --lane <hls|rtl>
# --lanes <L>, which writes build/hls/<variant>/proj/sol/syn/verilog). Outputs go to
# build/ooc/kernel/<variant>/ (vivado.log, reports). Set PERIOD to change the 10 ns clock.
set -u
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
variants=("$@")
[ ${#variants[@]} -eq 0 ] && variants=(hls_L4 rtl_L4)
period="${PERIOD:-10}"
pids=()
for v in "${variants[@]}"; do
  vdir="$root/build/hls/$v/proj/sol/syn/verilog"
  [ -d "$vdir" ] || { echo "run_kernel_ooc: $vdir missing (synthesize $v first)"; exit 1; }
  d="$root/build/ooc/kernel/$v"
  rm -rf "$d"; mkdir -p "$d"
  (cd "$d" && vivado -mode batch -nojournal -nolog -source "$root/eval/ooc/kernel_ooc.tcl" \
     -tclargs "$vdir" bitap_kernel "$period" "$d" > "$d/vivado.log" 2>&1; echo "$v: exit $?") &
  pids+=($!)
done
for pid in "${pids[@]}"; do wait "$pid"; done
grep -h "^KERNEL_OOC" "$root"/build/ooc/kernel/*/summary.txt 2>/dev/null
python3 "$root/eval/ooc/make_kernel_table.py" "${variants[@]}"
