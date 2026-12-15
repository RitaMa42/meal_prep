"""Stage 2: pick shopping days with the fewest trips, then list Shop/Cook/Eat actions.

Variables: batches. Values: shopping days that keep the ingredients fresh.
Constraint: at most k distinct shopping days, tried for k = lower bound .. max_trips.
"""
from __future__ import annotations

from .csp import CSP, backtracking_search
from .models import MEAL_ORDER, Plan, Scenario, batch_servings, batch_window
from .stage1_meals import min_trips


class ShoppingCSP(CSP):
    def __init__(self, windows: dict, max_trips: int):
        self.k = max_trips
        super().__init__(sorted(windows, key=lambda b: (b[1], b[0])), windows)

    def consistent(self, assignment):
        return len(set(assignment.values())) <= self.k

    def value_checker(self, assignment):
        used = set(assignment.values())
        return lambda var, day: day in used or len(used) < self.k

    def order_values(self, var, values, assignment):
        used = set(assignment.values())
        # reuse an existing trip first, then the latest (freshest) day
        return sorted(values, key=lambda t: (t not in used, -t))


def schedule_shopping(batches, scenario: Scenario, recipes: dict, shelf: dict,
                      mrv=True, forward_checking=True):
    """Return (batch -> shop_day, stats). `batches` may map batch -> slots, so fridge amounts
    can be shared by the servings each batch really cooks."""
    have_of = {}
    if scenario.counts_amounts():
        slots = batches if isinstance(batches, dict) else {b: () for b in batches}
        have_of = scenario.fridge_split(recipes, shelf, batch_servings(slots, recipes))[0]
    windows = {}
    for b in batches:
        w = scenario.shop_window(recipes[b[0]], b[1], shelf, have_of.get(b))
        if w is None:
            continue  # pantry-only batch
        if not w:
            return None, {"reason": f"no fresh shopping day for {b}"}
        windows[b] = w
    if not windows:
        return {}, {"trips": 0, "nodes": 0}
    lower = min_trips(list(windows.values()))
    total_nodes = 0
    for k in range(lower, scenario.max_trips + 1):
        sol, stats = backtracking_search(ShoppingCSP(windows, k), mrv=mrv, forward_checking=forward_checking)
        total_nodes += stats.nodes
        if sol is not None:
            return sol, {"trips": len(set(sol.values())), "nodes": total_nodes}
    return None, {"reason": "trip limit too low", "nodes": total_nodes}


def action_timeline(plan: Plan, scenario: Scenario, recipes: dict) -> dict:
    """day -> ordered list of action strings."""
    batches = plan.batches()
    timeline = {d: [] for d in range(scenario.days)}
    trips: dict = {}
    for b, t in plan.shopping.items():
        trips.setdefault(t, []).append(b)
    for t, bs in sorted(trips.items()):
        names = ", ".join(recipes[b[0]].name for b in sorted(bs, key=lambda b: (b[1], b[0])))
        timeline[t].append(f"SHOP    for: {names}")
    for b, slots in sorted(batches.items(), key=lambda kv: (kv[0][1], MEAL_ORDER.get(batch_window(kv[0]), 0))):
        r, c, win = recipes[b[0]], b[1], batch_window(b)
        n = max(len(slots), r.min_servings)
        when = f" before {win}" if win else ""
        timeline[c].append(f"COOK    {r.name} x{n} serving{'s' if n > 1 else ''} ({r.active_minutes} min{when})")
    for slot, v in sorted(plan.meals.items(), key=lambda kv: (kv[0][0], MEAL_ORDER[kv[0][1]])):
        rid, c = v[0], v[1]
        age = slot[0] - c
        tag = "fresh" if age == 0 else f"leftover, day {age}"
        timeline[slot[0]].append(f"EAT     {slot[1]:<9} {recipes[rid].name} ({tag})")
    return timeline
