"""Command line.

  python -m mealprep plan scenarios/01_rita_week.json [--planner greedy] [--save plan.json]
  python -m mealprep validate scenarios/01_rita_week.json plan.json
  python -m mealprep evaluate
  python -m mealprep benchmark [--n 60] [--time-limit 3]
  python -m mealprep nl [--prompts]
  python -m mealprep llm --export-only
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .evaluate import CSP_VARIANTS, load_scenarios, run
from .greedy import greedy_plan
from .llm_baseline import run_claude
from .models import Plan, load_recipes, load_scenario, load_shelf_life
from .planner import plan_meals
from .report import format_plan
from .validator import validate

ROOT = Path(__file__).resolve().parent.parent


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mealprep")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="make a plan for one scenario")
    p.add_argument("scenario")
    p.add_argument("--planner", default="csp", choices=list(CSP_VARIANTS) + ["greedy"])
    p.add_argument("--save", help="write the plan as JSON")

    v = sub.add_parser("validate", help="check a saved plan against a scenario")
    v.add_argument("scenario")
    v.add_argument("plan")

    e = sub.add_parser("evaluate", help="run all planners on all scenarios")
    e.add_argument("--scenarios", default=str(ROOT / "scenarios"))
    e.add_argument("--out", default=str(ROOT / "results"))
    e.add_argument("--llm-dir", default=str(ROOT / "results" / "llm"))
    e.add_argument("--time-limit", type=float, default=10.0)

    b = sub.add_parser("benchmark", help="random-scenario search benchmark (heuristic ablation)")
    b.add_argument("--n", type=int, default=60)
    b.add_argument("--time-limit", type=float, default=3.0)
    b.add_argument("--out", default=str(ROOT / "results"))

    n = sub.add_parser("nl", help="natural-language test: Claude alone vs Claude + CSP")
    n.add_argument("--folder", default=str(ROOT / "nl_tests"))
    n.add_argument("--prompts", action="store_true", help="write the Claude-alone prompts")

    l = sub.add_parser("llm", help="write the Claude prompts (--export-only)")
    l.add_argument("--scenarios", default=str(ROOT / "scenarios"))
    l.add_argument("--scenario", help="only this scenario name")
    l.add_argument("--out", default=str(ROOT / "results" / "llm"))
    l.add_argument("--runs", type=int, default=3)
    l.add_argument("--model", default="claude-opus-5-5")
    l.add_argument("--export-only", action="store_true", help="only write the prompts")

    a = ap.parse_args(argv)
    recipes, shelf = load_recipes(), load_shelf_life()

    if a.cmd == "plan":
        sc = load_scenario(a.scenario)
        if a.planner == "greedy":
            plan = greedy_plan(sc, recipes, shelf)
        else:
            mrv, fc = CSP_VARIANTS[a.planner]
            plan = plan_meals(sc, recipes, shelf, mrv=mrv, forward_checking=fc, name=a.planner)
        print(format_plan(plan, sc, recipes, shelf))
        if a.save:
            Path(a.save).write_text(json.dumps(plan.to_json(), indent=1))
    elif a.cmd == "validate":
        sc = load_scenario(a.scenario)
        plan = Plan.from_json(json.loads(Path(a.plan).read_text()))
        vs = validate(plan, sc, recipes, shelf)
        print(f"{len(vs)} violation(s)")
        for x in vs:
            print(" ", x)
    elif a.cmd == "evaluate":
        run(Path(a.scenarios), Path(a.out), Path(a.llm_dir), time_limit=a.time_limit)
        print(f"\nwrote {a.out}/results.csv and {a.out}/summary.md")
    elif a.cmd == "benchmark":
        from .benchmark import run as run_benchmark
        run_benchmark(a.n, Path(a.out), time_limit=a.time_limit)
        print(f"wrote {a.out}/benchmark.csv and {a.out}/benchmark.md")
    elif a.cmd == "nl":
        from .nl_eval import score, write_prompts
        if a.prompts:
            write_prompts(Path(a.folder))
        else:
            print(score(Path(a.folder)))
    elif a.cmd == "llm":
        scs = load_scenarios(Path(a.scenarios))
        if a.scenario:
            scs = {a.scenario: scs[a.scenario]}
        run_claude(scs, recipes, shelf, Path(a.out), runs=a.runs, model=a.model, export_only=a.export_only)


if __name__ == "__main__":
    main()
