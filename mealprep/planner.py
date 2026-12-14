"""Two-stage planner: stage 1 picks meals, stage 2 schedules shopping."""
from __future__ import annotations

import time

from .csp import backtracking_search
from .models import Plan, Scenario
from .stage1_meals import MealSelectionCSP
from .stage2_shopping import schedule_shopping


def plan_meals(scenario: Scenario, recipes: dict, shelf: dict, mrv: bool = False,
               forward_checking: bool = True, node_limit: int = 500_000,
               time_limit: float | None = 60.0, name: str | None = None,
               smart_order: bool = True) -> Plan:
    name = name or ("csp" if (forward_checking and not mrv) else "csp_mrv_fc" if mrv and forward_checking
                    else "csp_mrv" if mrv else "csp_bt")
    scenario.check(recipes)
    t0 = time.perf_counter()
    csp = MealSelectionCSP(scenario, recipes, shelf, smart_order=smart_order)
    if csp.empty_reasons:
        reasons = {(s.split(":", 1)[1] if isinstance(s, str) else scenario.slot_name(s)): why
                   for s, why in csp.empty_reasons.items()}
        return Plan(name, status="no_solution",
                    stats={"seconds": time.perf_counter() - t0, "nodes": 0, "reason": reasons})

    meals, st1 = backtracking_search(csp, mrv=mrv, forward_checking=forward_checking,
                                     node_limit=node_limit, time_limit=time_limit)
    stats = {"stage1": st1.as_dict(), "nodes": st1.nodes}
    if meals is None:
        stats["seconds"] = time.perf_counter() - t0
        stats["reason"] = "search budget exhausted" if st1.hit_limit else "no plan satisfies all constraints"
        return Plan(name, status="limit" if st1.hit_limit else "no_solution", stats=stats)

    batches = set(meals.values())
    shopping, st2 = schedule_shopping(batches, scenario, recipes, shelf, mrv, forward_checking)
    stats["stage2"] = st2
    stats["seconds"] = time.perf_counter() - t0
    if shopping is None:  # should not happen: C6 already checked the trips
        return Plan(name, meals=meals, status="no_solution", stats=stats)
    return Plan(name, meals=meals, shopping=shopping, stats=stats)
