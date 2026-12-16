# Talking points: Bitap filter plan presentation

Target 3:20 in total, under the 4-minute limit (Siddh 1:50, Srijan 1:30). The same points are in each slide's speaker notes.

| # | Slide | Speaker | Time |
|---|---|---|---|
| 1 | Title | Siddh | ~20 s |
| 2 | Reject wrong candidates before alignment | Siddh | ~45 s |
| 3 | Load, compute, store, four lanes wide | Siddh | ~45 s |
| 4 | The Bitap array comes from GenASM-N16 | Srijan | ~45 s |
| 5 | From simulation to the Kria KV260 | Srijan | ~45 s |

## 1. Title (Siddh, ~20 s)

- Hi, I'm Siddh, and this is Srijan. We're building a Bitap edit-distance filter IP for DNA read mapping.
- I'll cover what the IP does and how it's built; Srijan covers the RTL we're reusing and how we finish on our Kria KV260.

## 2. Reject wrong candidates before alignment (Siddh, ~45 s)

- Read mapping tests every read against many candidate locations in the genome. Most are wrong, and there are billions of pairs, so per-pair throughput is what matters.
- For each pair (a read and a reference window, up to 128 bases each) the IP returns the edit distance up to K = 7, a pass flag, and where the best match starts. Only passing pairs go on to full alignment.
- Bitap suits hardware: it is only shifts, ANDs and ORs on 128-bit vectors, each state bit is one LUT, and pairs are independent, so we add lanes.
- Our golden model already matches edlib on 30,000 random pairs.

## 3. Load, compute, store, four lanes wide (Siddh, ~45 s)

- We follow the course's command-response pattern: the PS packs pairs in DDR and sends one command per batch.
- Control checks the parameters, the Waveflow read mover fetches the records, and the dispatcher deals pairs round-robin to four lanes.
- In each lane, one reference base per cycle enters an 8-PE systolic array: one PE per edit distance, each a cycle behind the last, so a lane handles a base every cycle for any K. A tracker keeps the best distance and start.
- Results return in pair order, and we respond only after the last write is acknowledged.
- The amber array is the part we won't write from scratch. Srijan?

## 4. The Bitap array comes from GenASM-N16 (Srijan, ~45 s)

- That array is the core of GenASM-N16, the 16 nm filter chip I led the RTL for. It was signed off on December 14: all 23 unit and chip tests pass, it's equivalence-checked, and it meets timing at 1 GHz.
- Its PE computes exactly our recurrence with the same base encoding, so we reuse it, the array, and Lixuan Xu's testbench and scoreboard, with credit.
- Four changes: 128-bit vectors; 8 PEs instead of 64; a hit test on every base, not just the last, which gives the true best match and its start; and a stream wrapper with credit control, since the array never stalls.
- The ASIC-only parts are dropped.

## 5. From simulation to the Kria KV260 (Srijan, ~45 s)

- We'll run on the Kria KV260: four A53 cores, 256K logic cells and 4 GB of DDR4. The course flow carries over, retargeted from the PYNQ-Z2.
- The golden model is done. Next we check the adapted array against the model's per-base dumps, then build one lane, then the full kernel in co-simulation, then four lanes on the board.
- Four lanes at 100 MHz is about 3 million pairs per second. We'll measure that, plus area and fmax, against edlib on the A53 and the one-cycle variant.
- Stretch goal: the 128-bit HP ports allow more lanes. Thank you; we're happy to take questions.
