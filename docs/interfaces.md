# Interfaces

The agreed interfaces of the Bitap kernel (execution plan, "Interfaces"). A change needs both of us.
Each layout is written down once, in code, and checked against the others:

| What | Source of truth | Checked by |
|---|---|---|
| `BitapCmd`, `BitapResp`, `BitapDesc`, `LaneHdr` | [schema/bitap_schema.py](../schema/bitap_schema.py) (Waveflow; generates the C++ headers) | `pytest model/` and `hls/bitap_build.py` (schema vs `board/bitap_jobs.py` and `model/gen_vectors.py`); `board/bringup/bringup_build.py` (schema vs the bring-up schema) |
| Step token, hit word | [rtl/bitap_pkg.sv](../rtl/bitap_pkg.sv) | `pytest model/` (`bitap_pkg.sv` constants vs `model/bitap_golden.py` vs the schema's `StepToken`/`HitWord`); `hls/bitap_build.py --through lanecheck` (the HLS tasks' tokens and hits vs `tokens.hex`/`rdump.txt`, bit for bit) |
| Pair record, result word | [model/gen_vectors.py](../model/gen_vectors.py), [model/bitap_golden.py](../model/bitap_golden.py) | `pytest model/` (vs `board/bitap_jobs.py`) |

## 1. Kernel to system

Top function `bitap_kernel` ([hls/kernel/bitap_kernel.cpp](../hls/kernel/bitap_kernel.cpp)), the same ports
as the bring-up kernel, so `rtl/bitap_mmqueue.v`, the block design and the host code take it unchanged:

| Port | Type | Carries |
|---|---|---|
| `s_cmd` | AXI4-Stream, 32-bit | one `BitapCmd` (5 words) per batch; several may be queued |
| `m_axi_gmem0` | AXI4 master, `offset=off` | reads the batch's pair records |
| `m_axi_gmem1` | AXI4 master, `offset=off` | writes one result word per pair |
| `s_done` | AXI4-Stream, 32-bit | one `BitapResp` (2 words) per batch, after memory has acknowledged its last result word |
| control | `ap_ctrl_none` | free-running |

Addresses are 32-bit **word offsets** (physical address ÷ 4 on the board).

| Message | Fields (bits), in order | Words at 32 bits |
|---|---|---|
| `BitapCmd` | `job_id` 32, `pair_addr` 32, `res_addr` 32, `num_pairs` 32, `m` 8, `n` 8, `K` 4 | `job_id`, `pair_addr`, `res_addr`, `num_pairs`, `m \| n<<8 \| K<<16` |
| `BitapResp` | `job_id` 32, `status` 1 (`OK` = 0, `BAD_PARAMS` = 1) | `job_id`, `status` |

- **Refused batch:** `m` or `n` outside 1..128, or `K > 7`. It reads and writes no memory and gets
  exactly one response, with `BAD_PARAMS`, in order with the others. `num_pairs = 0` is a valid,
  empty batch: no memory traffic, one `OK` response.
- **Responses come in command order** (the kernel is a single in-order pipeline).
- **Limit:** `16 · num_pairs` must fit in 32 bits (`num_pairs < 2^28`).

### Data in DDR

| Item | Layout |
|---|---|
| Pair record | 16 words, 64 bytes: words 0–7 the read, 8–15 the reference; 2 bits per base, `A=00 C=01 G=10 T=11`; base `j` in word `j>>4` of its half, bits `[2(j&15)+1 : 2(j&15)]`. Bases at or above `m` (`n`) are ignored |
| Result word | `dist` [3:0] (0..K, or K+1), `pass` [4], `start` [14:8] (0 unless `pass`); other bits 0. One per pair, in pair order, from `res_addr` |

`dist`, `pass` and `start` are those of `model/bitap_golden.py`: edlib's infix (HW) edit distance capped
at `K+1`, and the leftmost start of a best match.

## 2. On the board

`rtl/bitap_mmqueue.v` puts Waveflow's memory-mapped queues in front of `s_cmd`/`s_done`
(README section 2.1, `board/README.md`). Nothing in this document changes there.

## 3. Inside the kernel

Concurrent `hls::task`s joined by FIFOs (README section 3.1). The descriptor rides the framed movers
as in the course's `hist_pipeline`, so neither mover parses anything:

| From → To | FIFO (depth) | Carries |
|---|---|---|
| Control → read mover | framed, 32-bit (2·8+16) | `MemRCmd {pair_addr, 16·num_pairs, fwd_bursts = 1}`, then `BitapDesc` |
| read mover → Dispatcher | framed, 32-bit (2·8+16) | `BitapDesc`, then `16·num_pairs` record words |
| Dispatcher → Collector | 32-bit words (20) | `BitapDesc`, one per batch |
| Dispatcher → Mask Generator *l* | `LaneHdr` (4); 256-bit read (2) | a `LaneHdr` per batch, then one packed read per pair |
| Dispatcher → Step Sequencer *l* | 256-bit reference (4) | one packed reference per pair |
| Mask Generator → Step Sequencer | `LaneHdr` (4); 512-bit masks (2) | the header, then `PM[A], PM[C], PM[G], PM[T]` per pair (`PM[c]` at bits `[128c+127 : 128c]`) |
| Step Sequencer → lane | 147-bit token (4) | `n` step tokens per pair (section 4) |
| Step Sequencer → Match Tracker | `LaneHdr` (4) | the header, once per batch |
| lane → Match Tracker | 12-bit hit word (16) | one per token, in order |
| Match Tracker → Collector | 32-bit (4) | one result word per pair |
| Collector → write mover | framed, 32-bit (2·8+16) | `MemWCmd {res_addr, num_pairs, fwd_bursts = 1}`, `BitapDesc`, the result words |
| write mover → Response | 32-bit (10) | `BitapDesc`, echoed after the last write response |

| Message | Fields (bits) |
|---|---|
| `BitapDesc` | `job_id` 32, `status` 1, `num_pairs` 32 (0 when refused), `m` 8, `n` 8, `K` 4, `res_addr` 32 |
| `LaneHdr` | `m` 8, `n` 8, `K` 4, `lane_pairs` 32 = `(num_pairs + L − 1 − l) / L` |

- Pair `p` goes to lane `p mod L`, and the Collector takes results in that order, so no reorder
  buffer. A lane with no pairs in a batch gets no `LaneHdr` for it.
- **Changes from the initial plan's table** (internal to step 3): the Step Sequencer forwards the
  `LaneHdr` to the Match Tracker, which needs `m` and `K` for the level-m rule; the tracker input is
  the hit word below instead of `{i, d_i, last}`.

## 4. The lane's ports

Both lanes, `bitap_lane_hls` and the RTL blackbox `bitap_lane_rtl`, are the `hls::task` body
itself, with exactly this signature (Vitis refuses the blackbox if a task function calls it):

```cpp
void bitap_lane_xxx(hls::stream<ap_uint<147>>& tok, hls::stream<ap_uint<12>>& hit);
```

`LANE_RTL` selects which function each lane task runs. In the four-lane kernel, lane `l` runs its
own copy of the blackbox, `bitap_lane_rtl<l>`, with this same signature: Vitis clones a function
that several tasks run, and a cloned blackbox crashes C synthesis
([hls/lane_rtl/README.md](../hls/lane_rtl/README.md), rule 6). Fields are LSB-first in this order,
which is what Waveflow's `pack_to_uint` gives `StepToken`/`HitWord` in `schema/bitap_schema.py`:

| Message | Width | Layout |
|---|---|---|
| Step token | 147 | `pm` [127:0], `i` [134:128], `first` [135], `last` [136], `msb` = m−1 [143:137], `dmax` = min(K, m−1) [146:144] |
| Hit word | 12 | `i` [6:0], `found` [7], `d` [10:8], `last` [11] |

- `pm` = `PM[ref[i]]`: bit `m−1−j` is 0 where `read[j] == ref[i]`; bits ≥ `m` are 0.
- Tokens of a pair: `i = n−1` down to 0; `first` on `i = n−1`, `last` on `i = 0` (both on `n = 1`).
- `found`: some level `d ≤ dmax` has a 0 at bit `m−1` of `R[d]` after this base; `d` is the
  smallest such level. **`d = 0` when `found = 0`**, and testbenches compare all 12 bits.
- **Protocol:** one hit word per token, in order; one token per cycle; latency ≤ 12 cycles (the RTL
  lane: exactly 11).
- **The Match Tracker's rule:** `d_i = found ? d : (K ≥ m ? m : K+1)` (level `m` always hits, so a
  lane computes only levels 0..min(K, m−1)); then the smallest `d_i`, ties to the smaller `i`.

**Confirmed** (Srijan's proposals in [rtl/README.md](../rtl/README.md), "For step 1"): the bit order
above, `d = 0` when not found, the `rdump.txt` text and the `tokens.hex` format are adopted as they
stand. `model/gen_vectors.py` writes them; `bitap_pkg.sv` needs no change.

## 5. Vector files

`vectors/<set>/`, written by `model/gen_vectors.py` from `model/bitap_golden.py`. `corner` and `rand1k`
are committed; `rand10k` and `rand100k` are regenerated bit-identically (fixed seeds; `jobs.json`
records each file's sha256).

| File | Content |
|---|---|
| `pairs.hex` | the pair region of the DDR image, from word 0: 16 words per pair, one 8-digit hex word per line. A refused batch keeps `num_pairs` zero records |
| `tokens.hex` | every valid pair's step tokens, in pair order: one 37-digit hex token per line |
| `rdump.txt` | per valid pair `pair <p> m <m> n <n> K <K> dmax <dmax>`, then per base `i` (n−1 down to 0) `<i> <R[0]> .. <R[dmax]> <hit>`: `i` decimal, each `R` 32 hex digits (bits ≥ m are 0), the hit word 3 hex digits. `#` starts a comment line |
| `expected.hex` | one result word per valid pair, in pair order |
| `jobs.json` | per batch: `job_id`, `m`, `n`, `K`, `num_pairs`, `pair_addr`, `res_addr` (word offsets: pairs from 0, then one result block per batch, one sentinel word for a refused or empty batch), `status`, the five command words; the image size; the files' sha256 |

The image layout is `board/bitap_jobs.py`'s `layout()`, so the kernel testbenches, XSI and the board
host place a set identically.
