"""Search benchmark on random scenarios (loose / medium / tight).

Runs every search configuration plus greedy and writes
results/benchmark.csv and results/benchmark.md.
"""
from __future__ import annotations

import csv
import random
import statistics
from pathlib import Path

from .greedy import greedy_plan
from .models import Scenario, load_recipes, load_shelf_life
from .planner import plan_meals
from .validator import plan_metrics

LEVELS = {  # how tight each difficulty level is
    "loose":  dict(cook=[45, 60, 90], p_meal=24, trips=[2, 3], waste=[2, 3], leftover=[3]),
    "medium": dict(cook=[30, 45, 60], p_meal=28, trips=[2], waste=[1, 2], leftover=[3]),
    "tight":  dict(cook=[20, 30, 45, 60], p_meal=31, trips=[1, 2], waste=[0, 1], leftover=[2, 3]),
}
PROTEINS = ["chicken", "beef", "pork", "turkey", "seafood", "tofu", "eggs"]


def random_scenario(i: int, level: str, rng: random.Random) -> Scenario:
    L = LEVELS[level]
    days = rng.randint(3, 7)
    meals = ["breakfast", "lunch", "dinner"] if rng.random() < 0.3 else ["lunch", "dinner"]
    cook = [rng.choice(L["cook"]) for _ in range(days)]
    cook[0] = max(cook[0], 30)  # day 0 has no leftovers to fall back on
    shop = sorted({0} | set(rng.sample(range(days), rng.randint(1, 3))))
    p_target = L["p_meal"] * len(meals) - (8 if "breakfast" in meals else 0)
    return Scenario(
        name=f"rand_{level}_{i:03d}", days=days, meals=meals, cook_minutes=cook, shop_days=shop,
        max_trips=min(rng.choice(L["trips"]), len(shop)), max_leftover_days=rng.choice(L["leftover"]),
        max_wasted_servings=rng.choice(L["waste"]), max_servings_per_recipe=rng.choice([3, 4]),
        min_protein_g=p_target, min_kcal=450 * len(meals), max_kcal=750 * len(meals) + 200,
        exclude_proteins=rng.sample(PROTEINS, rng.randint(0, 2)), seed=i,
    )


CONFIGS = [  # label, mrv, fc, smart_order
    ("bt", False, False, True), ("mrv", True, False, True), ("fc", False, True, True), ("mrv+fc", True, True, True),
    ("bt/rand", False, False, False), ("mrv/rand", True, False, False),
    ("fc/rand", False, True, False), ("mrv+fc/rand", True, True, False),
]


def run(n: int, out_dir: Path, time_limit: float = 3.0, seed: int = 7, node_limit: int = 200_000):
    recipes, shelf = load_recipes(), load_shelf_life()
    rng = random.Random(seed)
    scenarios = [random_scenario(i, lvl, rng) for i in range(n) for lvl in [list(LEVELS)[i % 3]]]
    rows = []
    for k, sc in enumerate(scenarios):
        for label, mrv, fc, order in CONFIGS:
            plan = plan_meals(sc, recipes, shelf, mrv=mrv, forward_checking=fc, smart_order=order,
                              time_limit=time_limit, node_limit=node_limit, name=label)
            m = plan_metrics(plan, sc, recipes, shelf)
            rows.append({"scenario": sc.name, "level": sc.name.split("_")[1], "config": label,
                         "status": plan.status, "valid": m["feasible"], "nodes": plan.stats.get("nodes", 0),
                         "seconds": round(plan.stats.get("seconds", 0), 4)})
        g = greedy_plan(sc, recipes, shelf)
        m = plan_metrics(g, sc, recipes, shelf)
        rows.append({"scenario": sc.name, "level": sc.name.split("_")[1], "config": "greedy",
                     "status": g.status, "valid": m["feasible"], "nodes": g.stats["nodes"],
                     "seconds": round(g.stats["seconds"], 4)})
        print(f"\r{k + 1}/{len(scenarios)} scenarios", end="", flush=True)
    print()
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "benchmark.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (out_dir / "benchmark.md").write_text(summarize(rows, time_limit))
    return rows


def summarize(rows: list, time_limit: float) -> str:
    # solvable = some search configuration found a plan
    solvable = {r["scenario"] for r in rows if r["config"] != "greedy" and r["status"] == "ok"}
    proven = {r["scenario"] for r in rows if r["config"] != "greedy" and r["status"] == "no_solution"}
    scen = {r["scenario"] for r in rows}
    out = ["# Search benchmark (random scenarios)", "",
           f"{len(scen)} scenarios: {len(solvable)} solvable, {len(proven - solvable)} proven unsolvable, "
           f"{len(scen - solvable - proven)} undecided (every configuration timed out). "
           f"Time limit {time_limit}s per run.", "",
           "| config | plans found | proved no plan | timeouts | valid plans on solvable | median nodes | mean nodes | mean time (s) |",
           "|---|---|---|---|---|---|---|---|"]
    for label in [c[0] for c in CONFIGS] + ["greedy"]:
        rs = [r for r in rows if r["config"] == label]
        found = sum(r["status"] == "ok" for r in rs)
        nosol = sum(r["status"] == "no_solution" for r in rs)
        tout = sum(r["status"] == "limit" for r in rs)
        valid = sum(1 for r in rs if r["scenario"] in solvable and r["valid"])
        nodes = [r["nodes"] for r in rs]
        secs = [r["seconds"] for r in rs]
        out.append(f"| {label} | {found} | {nosol if label != 'greedy' else '-'} | {tout} | {valid}/{len(solvable)} | "
                   f"{statistics.median(nodes):.0f} | {statistics.mean(nodes):.0f} | {statistics.mean(secs):.3f} |")
    out += ["", "By tightness level (MRV+FC with smart ordering vs greedy, valid plans on solvable scenarios):", ""]
    for lvl in LEVELS:
        sol = [s for s in solvable if f"_{lvl}_" in s]
        a = sum(1 for r in rows if r["config"] == "mrv+fc" and r["scenario"] in sol and r["valid"])
        g = sum(1 for r in rows if r["config"] == "greedy" and r["scenario"] in sol and r["valid"])
        out.append(f"- {lvl}: solvable {len(sol)}; mrv+fc valid {a}; greedy valid {g}")
    return "\n".join(out) + "\n"
