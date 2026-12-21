# Bitap overlay on the KV260: board results

## /home/ubuntu/bitap_kernel/bitap.bit (2026-12-21 01:48)

Overall: PASS. Queues at 0xa0000000. Source: `eval/evidence/board/bitap_kernel/bitap_results.json`.

| Set | Batches | Pairs | Time (ms) | Result |
|---|---|---|---|---|
| corner | 35 | 118 | 3.3 | PASS |
| rand10k | 100 | 10000 | 9.2 | PASS |

Throughput (perf): one batch alone in the kernel, wall time from the first command word to its response, median of the runs.

| m | n | K | Pairs | Time (ms) | ns per pair | M pairs/s | Result |
|---|---|---|---|---|---|---|---|
| 64 | 64 | 0 | 100000 | 25.67 | 256.7 | 3.896 | PASS |
| 64 | 64 | 7 | 100000 | 25.67 | 256.7 | 3.896 | PASS |
| 128 | 128 | 0 | 100000 | 48.17 | 481.7 | 2.076 | PASS |
| 128 | 128 | 7 | 100000 | 48.17 | 481.7 | 2.076 | PASS |

## /home/ubuntu/bitap_kernel/bitap.bit (2026-12-21 01:49)

Overall: PASS. Queues at 0xa0000000. Source: `eval/evidence/board/bitap_kernel/bitap_results_rand100k.json`.

| Set | Batches | Pairs | Time (ms) | Result |
|---|---|---|---|---|
| rand100k | 100 | 100000 | 30.8 | PASS |

## /home/ubuntu/bitap_bringup/bitap.bit (2026-12-21 01:47)

Overall: PASS. Queues at 0xa0000000. Source: `eval/evidence/board/bitap_bringup/bitap_results.json`.

| Set | Batches | Pairs | Time (ms) | Result |
|---|---|---|---|---|
| corner | 35 | 118 | 3.3 | PASS |
| rand10k | 100 | 10000 | 14.6 | PASS |

Throughput (perf): one batch alone in the kernel, wall time from the first command word to its response, median of the runs.

| m | n | K | Pairs | Time (ms) | ns per pair | M pairs/s | Result |
|---|---|---|---|---|---|---|---|
| 64 | 64 | 0 | 100000 | 132.17 | 1321.7 | 0.757 | PASS |
| 64 | 64 | 7 | 100000 | 132.17 | 1321.7 | 0.757 | PASS |
| 128 | 128 | 0 | 100000 | 228.17 | 2281.7 | 0.438 | PASS |
| 128 | 128 | 7 | 100000 | 228.17 | 2281.7 | 0.438 | PASS |
