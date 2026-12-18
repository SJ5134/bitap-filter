#!/usr/bin/env bash
# verif/rtl/run_all.sh -- the RTL lane's regression: the array and lane testbenches on the corner
# set and the 1k random set. `main` must always pass this (plans/execution_plan.md, "How we work").
#
#   verif/rtl/run_all.sh                 # step 1's vectors/<set>/ if they exist, else interim ones
#
# Vector sets: vectors/corner and vectors/rand1k from step 1 (model/gen_vectors.py) when present;
# otherwise build/vectors/{corner,rand1k}, written here by verif/rtl/gen_lane_vectors.py.
set -u
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$root" || exit 1
fail=0
for set in corner rand1k; do
  vec=""
  for cand in "vectors/$set" "vectors/${set/rand/}"; do
    [ -f "$cand/tokens.hex" ] && [ -f "$cand/rdump.txt" ] && { vec="$cand"; break; }
  done
  if [ -z "$vec" ]; then
    vec="build/vectors/$set"
    python3 verif/rtl/gen_lane_vectors.py --set "$set" --out "$vec" || exit 1
  fi
  verif/rtl/run_xsim.sh array "$vec" | tail -1 || fail=1
  verif/rtl/run_xsim.sh lane "$vec" | tail -1 || fail=1
done
[ $fail -eq 0 ] && echo "run_all: PASSED" || echo "run_all: FAILED"
exit $fail
