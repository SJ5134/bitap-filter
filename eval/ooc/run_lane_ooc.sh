#!/usr/bin/env bash
# eval/ooc/run_lane_ooc.sh -- the lane's out-of-context runs at 100, 200 and 250 MHz, in parallel,
# then eval/lane_ooc.md from their reports. Each run takes several minutes; outputs go to
# build/ooc/<period>ns/ (logs, reports, routed checkpoint).
#   eval/ooc/run_lane_ooc.sh            # all three
#   eval/ooc/run_lane_ooc.sh 10 4       # chosen periods (ns)
set -u
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
periods=("$@")
[ ${#periods[@]} -eq 0 ] && periods=(10 5 4)
pids=()
for p in "${periods[@]}"; do
  d="$root/build/ooc/${p}ns"
  mkdir -p "$d"
  (cd "$d" && vivado -mode batch -nojournal -nolog -source "$root/eval/ooc/lane_ooc.tcl" -tclargs "$p" "$d" \
     > "$d/vivado.log" 2>&1; echo "period $p ns: exit $?") &
  pids+=($!)
done
for pid in "${pids[@]}"; do wait "$pid"; done
grep -h "^LANE_OOC" "$root"/build/ooc/*ns/summary.txt 2>/dev/null
python3 "$root/eval/ooc/make_table.py" "$root/build/ooc" "$root/eval/lane_ooc.md"
