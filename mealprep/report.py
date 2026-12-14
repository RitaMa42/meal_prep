"""Turn a plan into readable output: day-by-day actions, shopping list, nutrition."""
from __future__ import annotations

from collections import defaultdict

from .models import Plan, Scenario
from .stage2_shopping import action_timeline
from .validator import plan_metrics, validate


def shopping_list(plan: Plan, recipes: dict, shelf: dict, have=()) -> dict:
    """trip day -> {(item, unit): quantity}; pantry staples are listed under 'pantry',
    items the user already has under 'have'."""
    have = {h.lower() for h in have}
    out: dict = defaultdict(lambda: defaultdict(float))
    for (rid, c), slots in plan.batches().items():
        r = recipes[rid]
        n = max(len(slots), r.min_servings)
        trip = plan.shopping.get((rid, c))
        for ing in r.ingredients:
            if shelf.get(ing.category) is None:
                key = "pantry"
            elif ing.item.lower() in have:
                key = "have"
            else:
                key = "pantry" if trip is None else trip
            out[key][(ing.item, ing.unit)] += ing.qty_per_serving * n
    return out


def nutrition_by_day(plan: Plan, sc: Scenario, recipes: dict) -> dict:
    totals = {d: defaultdict(float) for d in range(sc.days)}
    for (d, _), (rid, _) in plan.meals.items():
        r = recipes[rid]
        for k in ("kcal", "protein_g", "carbs_g", "fat_g"):
            totals[d][k] += getattr(r, k)
    return totals


def format_plan(plan: Plan, sc: Scenario, recipes: dict, shelf: dict) -> str:
    lines = [f"== {sc.name} :: planner={plan.planner} :: status={plan.status} =="]
    if plan.status != "ok":
        lines.append(f"No plan. Reason: {plan.stats.get('reason')}")
        return "\n".join(lines)

    lines.append("\n-- Day-by-day plan --")
    for d, actions in action_timeline(plan, sc, recipes).items():
        lines.append(f"{sc.day_name(d)} (cooking budget {sc.cook_minutes[d]} min)")
        lines += [f"   {a}" for a in actions] or ["   (nothing)"]

    lines.append("\n-- Shopping list --")
    sl = shopping_list(plan, recipes, shelf, sc.have_ingredients)
    extra = [k for k in ("have", "pantry") if k in sl]
    for key in sorted(k for k in sl if k not in ("have", "pantry")) + extra:
        title = {"pantry": "Pantry staples (check you have)", "have": "Already in your fridge"}.get(key) \
            or f"Trip on {sc.day_name(key)}"
        lines.append(title)
        for (item, unit), q in sorted(sl[key].items()):
            lines.append(f"   {item:<28} {q:>7.0f} {unit}" if unit != "pcs" else f"   {item:<28} {q:>7.1f} pcs")

    lines.append("\n-- Nutrition per day --")
    nut = nutrition_by_day(plan, sc, recipes)
    lines.append(f"   {'day':<5}{'kcal':>7}{'protein':>9}{'carbs':>7}{'fat':>6}")
    for d, t in nut.items():
        lines.append(f"   {sc.day_name(d):<5}{t['kcal']:>7.0f}{t['protein_g']:>8.0f}g{t['carbs_g']:>6.0f}g{t['fat_g']:>5.0f}g")
    tot = {k: sum(t[k] for t in nut.values()) for k in ("kcal", "protein_g", "carbs_g", "fat_g")}
    lines.append(f"   {'total':<5}{tot['kcal']:>7.0f}{tot['protein_g']:>8.0f}g{tot['carbs_g']:>6.0f}g{tot['fat_g']:>5.0f}g")

    m = plan_metrics(plan, sc, recipes, shelf)
    lines.append(f"\n-- Check -- violations: {m['violations']}, wasted servings: {m['wasted_servings']}, "
                 f"trips: {m['trips']}, batches cooked: {m['batches']}, "
                 f"time: {plan.stats.get('seconds', 0):.3f}s, nodes: {plan.stats.get('nodes')}")
    for x in validate(plan, sc, recipes, shelf):
        lines.append(f"   {x}")
    return "\n".join(lines)
