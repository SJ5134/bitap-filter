# Step 1 status: model, test vectors and interfaces

As of Sat 12/19, afternoon (due Fri noon; late). Each item of step 1 in `execution_plan.md`:

| Plan item | Where | Rerun | Result |
|---|---|---|---|
| Golden model from the initial plan | `model/bitap_golden.py` | | the plan's `bitap_filter`, unchanged, plus the lane-level pieces (masks, per-base trace, token and hit packing, the Match Tracker's level-m rule, the result word) |
| edlib check: infix mode, leftmost start, 30,000 random pairs, as a test | `model/test_bitap.py` | `pytest model/` | **pass**: dist, pass and leftmost start equal edlib's on 30,000 random pairs and on every corner pair |
| `model/gen_vectors.py` writing the vector files | `model/gen_vectors.py` | `python model/gen_vectors.py` | writes `pairs.hex`, `tokens.hex`, `rdump.txt`, `expected.hex`, `jobs.json` in the formats of `docs/interfaces.md` section 5 (Srijan's proposed formats, unchanged); `--verify` checks a set's files against each other and the golden |
| The corner set | `vectors/corner/` | | 81 batches, 198 pairs, 12,787 tokens: m = 1; n = 1; m = n = 128; n < m; K = 0; K = 7; m ≤ K; exact match; no match within K; several equal best starts; refused (m = 0/129, n = 0/129, K = 8); num_pairs = 0, 1, 3, 5, 9, 17; every 16-base word boundary |
| 1k, 10k, 100k random sets | `vectors/rand1k/` (committed); rand10k, rand100k regenerated | `python model/gen_vectors.py --set rand10k` | 100 × 10, 500 × 20 and 1000 × 100 pairs, random (m, n, K) per batch, 60% with a planted match; fixed seeds, sha256 in `jobs.json` |
| `schema/bitap_schema.py` and its generated headers | `schema/bitap_schema.py` | `python hls/bitap_build.py --through headers` | `BitapCmd`, `BitapResp` (as the bring-up schema), `BitapDesc`, `LaneHdr`; `StepToken`, `HitWord`, `ResultWord` for their layouts. Headers generate with Waveflow; `BitapCmd` serializes to `bitap_jobs.cmd_words`' words |
| `docs/interfaces.md` | `docs/interfaces.md` | | committed; confirms Srijan's proposals in `rtl/README.md` ("For step 1") as they stand |

## Cross-checks with step 2 and step 4

| Check | Result |
|---|---|
| `pytest model/`: `rtl/bitap_pkg.sv`'s token and hit constants = the model's = the schema's flat layouts | pass |
| `pytest model/`: `board/bitap_jobs.py` packs every pair and command of corner and rand1k as `gen_vectors.py` does | pass |
| `python board/bitap_jobs.py --selftest` (now against `model/bitap_golden.py`) | pass, 1,918 pairs |
| `verif/rtl/gen_lane_vectors.py` (now also checks against `model/bitap_golden.py`) | agrees |
| `hls/bitap_build.py --through lanecheck`: the HLS tasks' tokens, hits and results vs `tokens.hex`, `rdump.txt`, `expected.hex` | bit-identical on corner, rand1k, rand10k (630,160 tokens) |

## For Srijan

- `verif/rtl/run_all.sh` picks up `vectors/corner` and `vectors/rand1k` now. Please rerun it: that is
  the run step 2's "Done when" means.
- `board/bringup/bringup_build.py` will find `schema/bitap_schema.py` and check `BitapCmd` against it.
