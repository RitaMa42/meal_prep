"""Turn a plan into readable output: day-by-day actions, shopping list, nutrition."""
from __future__ import annotations

from collections import defaultdict

from .models import Plan, Scenario, batch_servings, fridge_split
from .stage2_shopping import action_timeline
from .validator import plan_metrics, validate


def shopping_list(plan: Plan, recipes: dict, shelf: dict, have=(), amounts=None) -> dict:
    """trip day -> {(item, unit): quantity}; pantry staples are listed under 'pantry', seasonings
    (onion, garlic, herbs: they never block a plan) under 'season',
    what comes from the user's fridge under 'have'. With `amounts` (item -> amount at home),
    only that much comes from the fridge and the rest is bought."""
    batches = plan.batches()
    used = fridge_split(have, amounts, recipes, shelf, batch_servings(batches, recipes))[1]
    out: dict = defaultdict(lambda: defaultdict(float))
    for b, slots in batches.items():
        r = recipes[b[0]]
        n = max(len(slots), r.min_servings)
        trip = plan.shopping.get(b)
        for ing in r.ingredients:
            need = ing.qty_per_serving * n
            if shelf.get(ing.category) is None:
                out["season" if ing.category == "seasoning" else "pantry"][(ing.item, ing.unit)] += need
                continue
            got = min(used[b].get(ing.item, 0.0), need)
            if got > 0:
                out["have"][(ing.item, ing.unit)] += got
            if need - got > 1e-9:
                out["pantry" if trip is None else trip][(ing.item, ing.unit)] += need - got
    return out


def fridge_after(plan: Plan, sc: Scenario, recipes: dict, shelf: dict) -> dict:
    """item -> amount left in the fridge after cooking this plan (items with an amount only)."""
    return sc.fridge_split(recipes, shelf, batch_servings(plan.batches(), recipes))[2]


def nutrition_by_day(plan: Plan, sc: Scenario, recipes: dict) -> dict:
    totals = {d: defaultdict(float) for d in range(sc.days)}
    for (d, _), b in plan.meals.items():
        r = recipes[b[0]]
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
    sl = shopping_list(plan, recipes, shelf, sc.have_ingredients, sc.have_amounts)
    extra = [k for k in ("have", "pantry", "season") if k in sl]
    for key in sorted(k for k in sl if k not in ("have", "pantry", "season")) + extra:
        title = {"pantry": "Pantry staples (check you have)", "have": "Already in your fridge",
                 "season": "Seasonings (nice to have)"}.get(key) \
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
