# Search benchmark (random scenarios)

60 scenarios: 41 solvable, 19 proven unsolvable, 0 undecided (every configuration timed out). Time limit 2.0s per run.

| config | plans found | proved no plan | timeouts | valid plans on solvable | median nodes | mean nodes | mean time (s) |
|---|---|---|---|---|---|---|---|
| bt | 41 | 19 | 0 | 41/41 | 40 | 235 | 0.002 |
| mrv | 40 | 15 | 5 | 40/41 | 58 | 17438 | 0.108 |
| fc | 41 | 19 | 0 | 41/41 | 15 | 20 | 0.004 |
| mrv+fc | 41 | 17 | 2 | 41/41 | 14 | 1724 | 0.099 |
| bt/rand | 41 | 19 | 0 | 41/41 | 107 | 292 | 0.002 |
| mrv/rand | 40 | 15 | 5 | 40/41 | 128 | 17620 | 0.102 |
| fc/rand | 41 | 19 | 0 | 41/41 | 15 | 22 | 0.005 |
| mrv+fc/rand | 40 | 17 | 3 | 40/41 | 15 | 1251 | 0.110 |
| greedy | 60 | - | 0 | 22/41 | 10 | 12 | 0.002 |

By tightness level (MRV+FC with smart ordering vs greedy, valid plans on solvable scenarios):

- loose: solvable 20; mrv+fc valid 20; greedy valid 14
- medium: solvable 15; mrv+fc valid 15; greedy valid 7
- tight: solvable 6; mrv+fc valid 6; greedy valid 1
