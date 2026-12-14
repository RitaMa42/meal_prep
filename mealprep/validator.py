"""Independent checker: scores any complete plan (CSP, greedy or Claude) the same way."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .models import Plan, Scenario, perishable_shelf

VIOLATION_KINDS = [
    "missing_slot", "unknown_recipe", "meal_type", "excluded", "pinned",
    "eaten_before_cooked", "leftover_expired", "batch_too_large", "cook_time",
    "same_recipe_day", "same_recipe_window", "nutrition", "shopping_missing", "shop_day_not_allowed",
    "ingredient_spoiled", "too_many_trips", "too_much_waste", "missing_dish",
]


@dataclass
class Violation:
    kind: str
    detail: str

    def __str__(self):
        return f"[{self.kind}] {self.detail}"


def wasted_servings(plan: Plan, recipes: dict) -> int:
    return sum(max(0, recipes[r].min_servings - len(slots))
               for (r, _), slots in plan.batches().items() if r in recipes)


def validate(plan: Plan, sc: Scenario, recipes: dict, shelf: dict) -> list:
    """Return every rule the plan breaks (empty list = valid plan)."""
    v: list = []
    name = sc.slot_name
    pins = sc.pinned_map()

    # every slot filled
    for slot in sc.slots:
        if slot not in plan.meals:
            v.append(Violation("missing_slot", f"{name(slot)} has no meal"))

    # each meal on its own: recipe, meal type, exclusions, pins, leftover safety
    good = {}
    for slot, (rid, c) in plan.meals.items():
        if slot not in sc.slots:
            continue
        if rid not in recipes:
            v.append(Violation("unknown_recipe", f"{name(slot)}: {rid} is not in the dataset"))
            continue
        r = recipes[rid]
        good[slot] = (rid, c)
        if slot[1] not in r.meal_types:
            v.append(Violation("meal_type", f"{name(slot)}: {r.name} is not a {slot[1]} recipe"))
        if sc.is_excluded(r):
            v.append(Violation("excluded", f"{name(slot)}: {r.name} is excluded by the user"))
        if slot in pins and pins[slot] != rid:
            v.append(Violation("pinned", f"{name(slot)}: user pinned {pins[slot]}, plan has {rid}"))
        if not 0 <= c < sc.days or c > slot[0]:
            v.append(Violation("eaten_before_cooked", f"{name(slot)}: cooked on day {c}"))
        elif slot[0] - c > sc.leftover_limit(r):
            v.append(Violation("leftover_expired",
                               f"{name(slot)}: {r.name} is {slot[0] - c} days old (limit {sc.leftover_limit(r)})"))

    batches = defaultdict(list)
    for slot, b in good.items():
        batches[b].append(slot)

    # batch size and cooking time
    cook = defaultdict(int)
    for (rid, c), slots in batches.items():
        r = recipes[rid]
        if len(slots) > r.max_servings:
            v.append(Violation("batch_too_large", f"{r.name} on day {c}: {len(slots)} servings > max {r.max_servings}"))
        if 0 <= c < sc.days:
            cook[c] += r.active_minutes
    for c, mins in cook.items():
        if mins > sc.cook_minutes[c]:
            v.append(Violation("cook_time", f"{sc.day_name(c)}: {mins} min cooking > {sc.cook_minutes[c]} available"))

    # variety
    per_day = defaultdict(int)
    for slot, (rid, _) in good.items():
        per_day[(rid, slot[0])] += 1
    for (rid, d), n in per_day.items():
        if n > sc.max_same_recipe_per_day:
            v.append(Violation("same_recipe_day", f"{sc.day_name(d)}: {recipes[rid].name} x{n}"))
    if sc.max_servings_per_recipe:
        total = defaultdict(int)
        for (rid, _) in good.values():
            total[rid] += 1
        for rid, n in total.items():
            if n > sc.max_servings_per_recipe:
                v.append(Violation("same_recipe_window",
                                   f"{recipes[rid].name} eaten {n} times > {sc.max_servings_per_recipe} allowed"))

    # daily nutrition
    for d in range(sc.days):
        day = [recipes[good[s][0]] for s in sc.slots if s[0] == d and s in good]
        p, k = sum(r.protein_g for r in day), sum(r.kcal for r in day)
        if sc.min_protein_g and p < sc.min_protein_g:
            v.append(Violation("nutrition", f"{sc.day_name(d)}: protein {p:.0f} g < {sc.min_protein_g}"))
        if sc.min_kcal and k < sc.min_kcal:
            v.append(Violation("nutrition", f"{sc.day_name(d)}: {k:.0f} kcal < {sc.min_kcal}"))
        if sc.max_kcal and k > sc.max_kcal:
            v.append(Violation("nutrition", f"{sc.day_name(d)}: {k:.0f} kcal > {sc.max_kcal}"))

    # shopping: bought before cooking, still fresh, within the trip limit
    trips = set()
    for (rid, c) in batches:
        r = recipes[rid]
        s = perishable_shelf(r, shelf, sc.have_ingredients)
        if s is None:
            continue
        t = plan.shopping.get((rid, c))
        if t is None:
            v.append(Violation("shopping_missing", f"no shopping trip buys {r.name} (cooked day {c})"))
            continue
        trips.add(t)
        if t not in sc.shop_days:
            v.append(Violation("shop_day_not_allowed", f"shopping on {sc.day_name(t)} is not possible"))
        if t > c:
            v.append(Violation("shopping_missing", f"{r.name}: bought day {t}, after cooking on day {c}"))
        elif c - t > s:
            v.append(Violation("ingredient_spoiled",
                               f"{r.name}: ingredients bought {c - t} days before cooking (fridge limit {s})"))
    if len(trips) > sc.max_trips:
        v.append(Violation("too_many_trips", f"{len(trips)} trips > {sc.max_trips} allowed"))

    # must-include dishes
    eaten = {rid for rid, _ in good.values()}
    for rid in dict.fromkeys(sc.must_include):
        if rid not in eaten:
            v.append(Violation("missing_dish", f"{recipes[rid].name if rid in recipes else rid} was asked for but never planned"))

    # waste
    w = wasted_servings(Plan("x", meals=good), recipes)
    if w > sc.max_wasted_servings:
        v.append(Violation("too_much_waste", f"{w} wasted servings > {sc.max_wasted_servings} allowed"))
    return v


def plan_metrics(plan: Plan, sc: Scenario, recipes: dict, shelf: dict) -> dict:
    """Summary numbers reported in the paper: violations, waste, trips, batches."""
    if plan.status != "ok":
        return {"status": plan.status, "feasible": False, "violations": None,
                "wasted_servings": None, "trips": None, "batches": None}
    vs = validate(plan, sc, recipes, shelf)
    by_kind = defaultdict(int)
    for x in vs:
        by_kind[x.kind] += 1
    valid_meals = {s: b for s, b in plan.meals.items() if b[0] in recipes}
    return {
        "status": "ok", "feasible": not vs, "violations": len(vs), "by_kind": dict(by_kind),
        "wasted_servings": wasted_servings(Plan("x", meals=valid_meals), recipes),
        "trips": len(set(plan.shopping.values())),
        "batches": len(set(plan.meals.values())),
    }
