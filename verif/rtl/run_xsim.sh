#!/usr/bin/env bash
# verif/rtl/run_xsim.sh -- compile and run one RTL testbench in xsim (Vivado 2026.1).
#
#   verif/rtl/run_xsim.sh array <vector dir> [plusargs...]   tb_bitap_array.sv
#   verif/rtl/run_xsim.sh lane  <vector dir> [plusargs...]   tb_bitap_lane.sv
#
# The vector dir holds tokens.hex and rdump.txt: step 1's vectors/<set>/, or the interim ones
# from verif/rtl/gen_lane_vectors.py (build/vectors/<set>/). Runs in build/xsim/<tb>/; the log is
# xsim.log there. WAVES=1 records a waveform database (open with `xsim --gui <snapshot>.wdb`).
# Exit status 0 only if the log has "TEST PASSED" and no "TEST FAILED".
set -u -o pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
which="${1:?usage: run_xsim.sh array|lane <vector dir> [plusargs...]}"
vec="${2:?usage: run_xsim.sh array|lane <vector dir> [plusargs...]}"
shift 2
case "$which" in
  array) tb_file="tb_bitap_array.sv" ;;
  lane)  tb_file="tb_bitap_lane.sv" ;;
  *) echo "run_xsim: unknown testbench '$which' (array or lane)"; exit 2 ;;
esac
vec="$(cd "$vec" && pwd)" || { echo "run_xsim: no vector dir $vec"; exit 2; }

run_dir="$root/build/xsim/$which"
mkdir -p "$run_dir"
cd "$run_dir" || exit 1
rm -f xvlog.log xelab.log xsim.log

srcs=("$root/rtl/bitap_pkg.sv" "$root/rtl/bitap_pe.sv" "$root/rtl/bitap_array.sv" "$root/rtl/bitap_lane.sv"
      "$root/verif/rtl/bitap_tb_pkg.sv" "$root/verif/rtl/$tb_file")

xvlog -sv --nolog "${srcs[@]}" > xvlog.log 2>&1 || { cat xvlog.log; echo "run_xsim: xvlog failed"; exit 1; }
xelab --nolog -debug typical -timescale 1ns/1ps tb -s "tb_$which" > xelab.log 2>&1 \
  || { cat xelab.log; echo "run_xsim: xelab failed"; exit 1; }

plus=(--testplusarg "VEC=$vec")
for a in "$@"; do plus+=(--testplusarg "${a#+}"); done
if [ "${WAVES:-0}" = "1" ]; then
  printf 'log_wave -recursive *\nrun all\nexit\n' > run.tcl
else
  printf 'run all\nexit\n' > run.tcl
fi
xsim "tb_$which" --nolog -tclbatch run.tcl "${plus[@]}" > xsim.log 2>&1
grep -E "^(vectors|bitap_|ERROR|TEST|[0-9]+ checks)" xsim.log | head -40
if grep -q "TEST PASSED" xsim.log && ! grep -q "TEST FAILED" xsim.log; then
  echo "run_xsim: $which on ${vec#"$root"/}: PASSED (log: ${run_dir#"$root"/}/xsim.log)"
  exit 0
fi
echo "run_xsim: $which on ${vec#"$root"/}: FAILED (log: ${run_dir#"$root"/}/xsim.log)"
exit 1
