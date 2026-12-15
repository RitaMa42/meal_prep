# Meal-Prep Planner

A two-stage planner that turns one person's constraints into a safe meal-prep plan,
compared against a greedy baseline and against Claude writing the plan on its own.

* **Stage 1, meal selection (CSP, Ch. 6).** Backtracking search over meal slots.
* **Stage 2, shopping & action schedule (planning as CSP, Ch. 11).** Picks the fewest
  grocery trips that keep every ingredient fresh, then lays out Shop / Cook / Eat actions by day.

## Quick start

```bash
pip install pytest            # only needed for tests

python -m mealprep plan scenarios/01_rita_week.json          # print a plan
python -m mealprep plan scenarios/01_rita_week.json --planner greedy
python -m mealprep evaluate                                  # all planners x all scenarios
python -m mealprep benchmark --n 60 --time-limit 2           # heuristic ablation, random scenarios
python -m pytest -q                                          # tests
```

Claude baseline (run by hand in the Claude app, no API needed):

```bash
python -m mealprep llm --export-only    # write one prompt per scenario to results/llm/prompts/
# paste each prompt into a new Claude chat, then paste each JSON reply under its
# "=== <scenario> ===" header in results/llm/all_answers.txt
python -m mealprep evaluate             # now includes the Claude rows
```

Plain-language test (Section 5.3 of the report):

```bash
python -m mealprep nl --prompts         # write the "Claude alone" prompt for each request
python -m mealprep nl                   # score Claude alone vs. Claude translation + CSP
```

## Project layout

```
mealprep_project/
├── README.md        this file
├── mealprep/        the code (one module per part of the system, listed below)
│   └── data/        recipes.json, shelf_life.json, ingredients.json (nutrition per 100 g, for My recipes)
├── scenarios/       the 14 hand-written test scenarios
├── web/             the website's bridge to the planner (webapi.py) and plain-English
│                    reasons plus suggested fixes when no week fits (diagnose.py)
│                    English / Chinese text and names (lang.py, zh.json)
│                    your own recipes: nutrition estimate and paste-a-recipe reader (myrecipes.py)
├── supabase/        schema.sql: synced profiles; community.sql: shared recipes and reports (row-level security)
├── tests/           unit tests, incl. 21 common no-plan weeks (python -m pytest -q)
├── nl_tests/        plain-language test: request, correct answer, Claude's answers
└── results/         output of evaluate and benchmark, plus Claude's prompts and answers (llm/);
                     recipes_at_report.json is the 41-recipe library the report's numbers come from
```

| file | what it does |
|---|---|
| `mealprep/models.py` | Data model: `Recipe`, `Scenario` (user constraints), `Plan`; JSON loaders |
| `mealprep/csp.py` | Generic CSP class and backtracking search, MRV and forward checking switchable |
| `mealprep/stage1_meals.py` | Stage 1 CSP: variables, domains, constraints C1–C6, value ordering |
| `mealprep/stage2_shopping.py` | Stage 2 shopping CSP (min trips) and Shop/Cook/Eat action timeline |
| `mealprep/planner.py` | Runs stage 1 then stage 2 |
| `index.html` | The website. Profiles (hand-drawn avatars, own fridge and settings) are saved in the browser; signing in by email link syncs them through Supabase, where row-level security keeps each account's rows private |
| `mealprep/validator.py` | Independent checker, the ground truth used to score every planner |
| `mealprep/greedy.py` | Greedy baseline (no backtracking) |
| `mealprep/llm_baseline.py` | Claude baseline: builds prompts, reads and parses Claude's answers |
| `mealprep/nl_eval.py` | Plain-language test: Claude alone vs. Claude translating for the CSP |
| `mealprep/report.py` | Readable output: timeline, shopping list, nutrition |
| `mealprep/evaluate.py` | 14 hand-written scenarios → `results/results.csv`, `results/summary.md` |
| `mealprep/benchmark.py` | Random scenarios → `results/benchmark.csv`, `results/benchmark.md` |
| `mealprep/data/recipes.json` | 41 hand-curated recipes |
| `mealprep/data/shelf_life.json` | Fridge limits by ingredient category |
| `mealprep/__main__.py` | Command line: `plan`, `validate`, `evaluate`, `benchmark`, `llm`, `nl` |
| `scenarios/*.json` | Test scenarios (01 = Rita's week, 07 = manual mode, 12 = impossible on purpose) |

## Problem formulation

**Variables:** meal slots `(day, meal)` (at most 7 × 3 = 21).
**Domain:** batches `(recipe, cook_day)`, meaning "eat a serving of this recipe cooked on that day".
Several slots that share a value eat from the same batch (leftovers).

**Unary constraints** (applied when domains are built): meal type, exclusions, pinned meal,
leftover safety (`cook_day ≤ eat_day ≤ cook_day + leftover limit`), hands-on time fits the
cook day, and some shopping day keeps the ingredients fresh.

**Constraints on partial assignments:**

| | rule |
|---|---|
| C1 | cooking minutes of batches cooked on a day ≤ that day's budget (or, with `cook_windows`, per window before each meal) |
| C2 | servings eaten from a batch ≤ recipe max servings |
| C3 | same recipe ≤ k times per day and ≤ m times per window |
| C4 | daily protein/kcal minimums and kcal maximum (optimistic bound on unfinished days) |
| C5 | wasted servings ≤ limit (lower bound while partial) |
| C6 | minimum grocery trips ≤ limit (exact, greedy interval stabbing) |
| C7 | every must-include dish appears at least once (an open slot that can still serve it must remain; the planner branches on which slot gets each dish, so an impossible pick is proved in a few nodes) |

**Fridge items** (`have_ingredients`) are treated like pantry staples: they need no trip and are left off the
shopping list, and recipes that use them are tried first.

Preferences (protein, cuisine, fridge items) are soft: they only change the order values are tried in.
**Manual mode** = pinned meals, i.e. a partial assignment that the solver completes.

## Design decisions and assumptions

* **Default search = backtracking + forward checking, slots in day order.** In the 60-scenario
  benchmark this never timed out and used the fewest nodes. Adding MRV made it *worse*: MRV
  jumps between days, so when a day fails it backs up to unrelated choices and thrashes
  (see Section 6.2 of the report). MRV is kept as an ablation (`csp_mrv_fc`, `csp_mrv`).
* A batch is cooked once; its hands-on time does not depend on batch size. Batch size =
  max(servings eaten, recipe min servings); the difference is wasted.
* Food cooked on day c can be eaten at any meal on day c or later (within the leftover limit).
  With optional `cook_windows` (minutes before breakfast / lunch / dinner each day), a value becomes
  `(recipe, cook_day, window)`: food cooked before lunch can be eaten from that lunch on, not at that day's breakfast.
* All of a batch's ingredients are bought on one trip. `pantry` items are assumed to be at home.
* Shopping is only possible on the scenario's `shop_days` (models having no car).

## Data sources

* `recipes.json`: 41 hand-curated recipes; nutrition values are approximate estimates.
* `shelf_life.json`: fridge limits from the conservative end of USDA FoodKeeper ranges.
