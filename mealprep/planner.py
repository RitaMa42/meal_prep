"""Two-stage planner: stage 1 picks meals, stage 2 schedules shopping."""
from __future__ import annotations

import time
from dataclasses import replace

from .csp import backtracking_search
from .models import MEAL_ORDER, Plan, Scenario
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
    pinned_ids = {p["recipe_id"] for p in scenario.pinned}
    if any(rid not in pinned_ids for rid in scenario.must_include):
        return _plan_with_dishes(scenario, recipes, shelf, t0, mrv=mrv, forward_checking=forward_checking,
                                 node_limit=node_limit, time_limit=time_limit, name=name, smart_order=smart_order)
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

    batches = Plan(name, meals=meals).batches()
    shopping, st2 = schedule_shopping(batches, scenario, recipes, shelf, mrv, forward_checking)
    stats["stage2"] = st2
    stats["seconds"] = time.perf_counter() - t0
    if shopping is None:  # should not happen: C6 already checked the trips
        return Plan(name, meals=meals, status="no_solution", stats=stats)
    return Plan(name, meals=meals, shopping=shopping, stats=stats)


BRANCH_COST = 200  # setting up a branch's CSP costs about as much as this many search nodes


def _plan_with_dishes(scenario: Scenario, recipes: dict, shelf: dict, t0: float, name: str, **kw) -> Plan:
    """C7 by branching: pin the first must-include dish to each slot that could serve it, in day order,
    and solve the rest. A pin tightens the nutrition and time bounds at once, so a dish that cannot fit
    is ruled out in a few nodes instead of the search thrashing on the open "somewhere" constraint."""
    pinned_ids = {p["recipe_id"] for p in scenario.pinned}
    rid = next(r for r in scenario.must_include if r not in pinned_ids)
    rest = [r for r in scenario.must_include if r != rid]
    csp = MealSelectionCSP(replace(scenario, must_include=[]), recipes, shelf)
    if csp.empty_reasons:
        reasons = {scenario.slot_name(s): why for s, why in csp.empty_reasons.items()}
        return Plan(name, status="no_solution", stats={"seconds": time.perf_counter() - t0, "nodes": 0, "reason": reasons})
    taken = {(p["day"], p["meal"]) for p in scenario.pinned}
    slots = sorted((s for s in scenario.slots if s not in taken and any(v[0] == rid for v in csp.domains[s])),
                   key=lambda s: (s[0], MEAL_ORDER[s[1]]))
    time_limit, node_limit, nodes, hit_limit = kw.pop("time_limit"), kw.pop("node_limit"), 0, False
    for slot in slots:  # the branches share one time and node budget
        left = None if time_limit is None else time_limit - (time.perf_counter() - t0)
        if (left is not None and left <= 0) or nodes >= node_limit:
            hit_limit = True
            break
        pins = scenario.pinned + [{"day": slot[0], "meal": slot[1], "recipe_id": rid}]
        plan = plan_meals(replace(scenario, pinned=pins, must_include=rest), recipes, shelf,
                          time_limit=left, node_limit=node_limit - nodes, name=name, **kw)
        nodes += (plan.stats.get("nodes", 0) or 0) + BRANCH_COST
        if plan.status == "ok":
            plan.stats.update(nodes=nodes, seconds=time.perf_counter() - t0)
            return plan
        hit_limit |= plan.status == "limit"
    names = ", ".join(recipes[r].name for r in [rid] + rest)
    reason = ("search budget exhausted" if hit_limit else
              {names: ("this dish can't fit in any meal together with your other rules" if not rest
                       else "these dishes can't all fit together with your other rules")})
    return Plan(name, status="limit" if hit_limit else "no_solution",
                stats={"seconds": time.perf_counter() - t0, "nodes": nodes, "reason": reason})
