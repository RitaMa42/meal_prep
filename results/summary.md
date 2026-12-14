# Evaluation summary

Scenarios: 14 (13 solvable according to the CSP).

Metrics over the solvable scenarios. 'Valid' = complete plan with zero rule violations.

| planner | runs | valid plans | avg violations | avg wasted servings | avg time (s) | avg nodes |
|---|---|---|---|---|---|---|
| csp | 13 | 13/13 | 0.00 | 0.00 | 0.003 | 12 |
| csp_mrv_fc | 13 | 13/13 | 0.00 | 0.15 | 0.003 | 15 |
| csp_mrv | 13 | 13/13 | 0.00 | 0.23 | 0.010 | 1188 |
| csp_bt | 13 | 13/13 | 0.00 | 0.00 | 0.001 | 42 |
| greedy | 13 | 5/13 | 0.92 | 0.15 | 0.001 | 12 |
| claude | 15 | 15/15 | 0.00 | 0.00 | 0.000 | nan |

Runs that did not return a plan (status limit/no_solution/error) count as not valid.

## Violations by type (solvable scenarios)

- **greedy**: too_many_trips 7, same_recipe_day 3, nutrition 1, too_much_waste 1

## Unsolvable scenarios

- 12_infeasible: csp status = no_solution; greedy still returned a plan with 3 violations; claude status = no_solution
