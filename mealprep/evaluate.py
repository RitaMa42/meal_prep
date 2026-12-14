"""Run every planner on the 14 scenarios and score each plan with the validator.

Writes results/results.csv and results/summary.md.
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

from .greedy import greedy_plan
from .llm_baseline import load_llm_plans
from .models import load_recipes, load_scenario, load_shelf_life
from .planner import plan_meals
from .validator import plan_metrics

# label: (mrv, forward_checking); "csp" is the default system
CSP_VARIANTS = {"csp": (False, True), "csp_mrv_fc": (True, True), "csp_mrv": (True, False), "csp_bt": (False, False)}


def load_scenarios(folder: Path) -> dict:
    return {p.stem: load_scenario(p) for p in sorted(Path(folder).glob("*.json"))}


def run(scenario_dir: Path, out_dir: Path, llm_dir: Path | None = None, time_limit: float = 10.0,
        quiet: bool = False) -> list:
    recipes, shelf = load_recipes(), load_shelf_life()
    scenarios = load_scenarios(scenario_dir)
    rows = []

    def record(name, plan, run_id=1):
        m = plan_metrics(plan, scenarios[name], recipes, shelf)
        row = {"scenario": name, "planner": plan.planner, "run": run_id, "status": plan.status,
               "feasible": m["feasible"], "violations": m["violations"],
               "by_kind": json.dumps(m.get("by_kind", {})), "wasted_servings": m["wasted_servings"],
               "trips": m["trips"], "batches": m["batches"],
               "seconds": round(plan.stats.get("seconds") or 0, 4), "nodes": plan.stats.get("nodes")}
        rows.append(row)
        if not quiet:
            print(f"{name:<22}{plan.planner:<9}{plan.status:<12}viol={row['violations']!s:<5}"
                  f"waste={row['wasted_servings']!s:<5}t={row['seconds']:<8}nodes={row['nodes']}")

    for name, sc in scenarios.items():
        for label, (mrv, fc) in CSP_VARIANTS.items():
            record(name, plan_meals(sc, recipes, shelf, mrv=mrv, forward_checking=fc,
                                    time_limit=time_limit, name=label))
        record(name, greedy_plan(sc, recipes, shelf))
    if llm_dir and Path(llm_dir).exists():
        for name, plan in load_llm_plans(llm_dir, scenarios, recipes, shelf):
            record(name, plan, plan.stats.get("run", 1))

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "results.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (out_dir / "summary.md").write_text(summarize(rows, scenarios))
    return rows


def summarize(rows: list, scenarios: dict) -> str:
    feasible_scen = {r["scenario"] for r in rows if r["planner"] == "csp" and r["status"] == "ok"}
    by_planner = defaultdict(list)
    for r in rows:
        by_planner[r["planner"]].append(r)
    out = ["# Evaluation summary", "",
           f"Scenarios: {len(scenarios)} ({len(feasible_scen)} solvable according to the CSP).", "",
           "Metrics over the solvable scenarios. 'Valid' = complete plan with zero rule violations.", "",
           "| planner | runs | valid plans | avg violations | avg wasted servings | avg time (s) | avg nodes |",
           "|---|---|---|---|---|---|---|"]
    kinds = defaultdict(lambda: defaultdict(int))
    for planner, rs in by_planner.items():
        rs = [r for r in rs if r["scenario"] in feasible_scen]
        if not rs:
            continue
        ok = [r for r in rs if r["status"] == "ok"]
        valid = sum(1 for r in ok if r["feasible"])
        mean = lambda xs: sum(xs) / len(xs) if xs else float("nan")
        nodes = [r["nodes"] for r in rs if isinstance(r["nodes"], int)]
        out.append(f"| {planner} | {len(rs)} | {valid}/{len(rs)} | {mean([r['violations'] for r in ok]):.2f} | "
                   f"{mean([r['wasted_servings'] for r in ok]):.2f} | {mean([r['seconds'] for r in rs]):.3f} | "
                   f"{mean(nodes):.0f} |")
        for r in ok:
            for k, n in json.loads(r["by_kind"]).items():
                kinds[planner][k] += n
    out += ["", "Runs that did not return a plan (status limit/no_solution/error) count as not valid.", "",
            "## Violations by type (solvable scenarios)", ""]
    for planner, ks in kinds.items():
        out.append(f"- **{planner}**: " + ", ".join(f"{k} {n}" for k, n in sorted(ks.items(), key=lambda x: -x[1])))
    unsolvable = sorted(set(scenarios) - feasible_scen)
    if unsolvable:
        out += ["", "## Unsolvable scenarios", ""]
        for name in unsolvable:
            rs = {r["planner"]: r for r in rows if r["scenario"] == name}
            line = (f"- {name}: csp status = {rs['csp']['status']}; greedy still returned a plan with "
                    f"{rs['greedy']['violations']} violations")
            if "claude" in rs:
                line += f"; claude status = {rs['claude']['status']}"
            out.append(line)
    return "\n".join(out) + "\n"
