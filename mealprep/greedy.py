"""Greedy baseline: fill slots in time order with the best-looking value, never backtrack.

If nothing fits, it takes the top value anyway, so the plan is complete but may
break rules. Each batch is bought on the latest shopping day before cooking.
"""
from __future__ import annotations

import time

from .models import MEAL_ORDER, Plan, Scenario
from .stage1_meals import MealSelectionCSP


def greedy_plan(scenario: Scenario, recipes: dict, shelf: dict) -> Plan:
    scenario.check(recipes)
    t0 = time.perf_counter()
    csp = MealSelectionCSP(scenario, recipes, shelf)
    assignment: dict = {}
    forced = 0
    for slot in sorted(scenario.slots, key=lambda s: (s[0], MEAL_ORDER[s[1]])):
        values = csp.order_values(slot, csp.domains[slot], assignment)
        if not values:  # fall back to any recipe for this meal
            win = slot[1] if scenario.cook_windows else None
            values = [(rid, slot[0]) if win is None else (rid, slot[0], win)
                      for rid in sorted(recipes) if slot[1] in recipes[rid].meal_types]
        ok = csp.value_checker(assignment)
        choice = next((v for v in values if ok(slot, v)), None)
        if choice is None:
            choice, forced = values[0], forced + 1
        assignment[slot] = choice

    shopping = {}
    for b in set(assignment.values()):
        rid, c = b[0], b[1]
        w = scenario.shop_window(recipes[rid], c, shelf)
        if w is None:
            continue
        earlier = [t for t in scenario.shop_days if t <= c]
        if w:
            shopping[b] = w[-1]
        elif earlier:
            shopping[b] = earlier[-1]
    return Plan("greedy", meals=assignment, shopping=shopping,
                stats={"seconds": time.perf_counter() - t0, "nodes": len(assignment), "forced_choices": forced})
