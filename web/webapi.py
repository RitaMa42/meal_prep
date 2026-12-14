"""Bridge between the web page and Rita's planner. Returns plain JSON-ready dicts."""
from __future__ import annotations

import json

from mealprep.models import MEAL_ORDER, Scenario, load_recipes, load_shelf_life
from mealprep.planner import plan_meals
from mealprep.report import nutrition_by_day, shopping_list
from mealprep.validator import plan_metrics, validate

RECIPES = load_recipes()
SHELF = load_shelf_life()
FIELDS = set(Scenario.__dataclass_fields__)


def recipe_catalog() -> str:
    return json.dumps([
        {"id": r.id, "name": r.name, "protein": r.protein, "cuisine": r.cuisine,
         "meal_types": list(r.meal_types), "tags": list(r.tags), "minutes": r.active_minutes,
         "kcal": r.kcal, "protein_g": r.protein_g, "leftover_days": r.leftover_days,
         "min_servings": r.min_servings, "max_servings": r.max_servings,
         "ingredients": [i.item for i in r.ingredients]}
        for r in RECIPES.values()])


def make_plan(scenario_json: str) -> str:
    raw = json.loads(scenario_json)
    sc = Scenario(**{k: v for k, v in raw.items() if k in FIELDS})
    try:
        plan = plan_meals(sc, RECIPES, SHELF, time_limit=8.0, node_limit=200_000)
    except ValueError as e:
        return json.dumps({"status": "error", "reason": str(e)})
    if plan.status != "ok":
        reason = plan.stats.get("reason")
        if isinstance(reason, dict):
            reason = [f"{k.replace('-', ' ')}: {v}" for k, v in reason.items()]
        elif reason:
            reason = [reason]
        if plan.status == "limit":
            reason = ["The search ran out of time before finding a plan or proving there is none."]
        return json.dumps({"status": plan.status, "reason": reason or []})

    days = []
    for d in range(sc.days):
        days.append({"name": sc.day_name(d), "budget": sc.cook_minutes[d],
                     "shop": [], "cook": [], "eat": []})
    trips: dict = {}
    for (rid, c), t in plan.shopping.items():
        trips.setdefault(t, []).append((c, RECIPES[rid].name))
    for t, items in trips.items():
        days[t]["shop"] = [n for _, n in sorted(items)]
    for (rid, c), slots in sorted(plan.batches().items(), key=lambda kv: kv[0][1]):
        r = RECIPES[rid]
        days[c]["cook"].append({"id": rid, "name": r.name, "servings": max(len(slots), r.min_servings),
                                "eaten": len(slots), "minutes": r.active_minutes})
    for (d, m), (rid, c) in sorted(plan.meals.items(), key=lambda kv: (kv[0][0], MEAL_ORDER[kv[0][1]])):
        days[d]["eat"].append({"meal": m, "id": rid, "name": RECIPES[rid].name, "age": d - c})

    sl = shopping_list(plan, RECIPES, SHELF, sc.have_ingredients)
    shop = []
    for key in sorted(k for k in sl if k not in ("have", "pantry")) + [k for k in ("have", "pantry") if k in sl]:
        title = {"have": "From your fridge", "pantry": "From the pantry"}.get(key) or sc.day_name(key)
        shop.append({"title": title, "kind": key if isinstance(key, str) else "trip", "items": [
            {"item": i, "qty": round(q, 1), "unit": u} for (i, u), q in sorted(sl[key].items())]})

    nut = nutrition_by_day(plan, sc, RECIPES)
    nutrition = [{"name": sc.day_name(d), **{k: round(v) for k, v in t.items()}} for d, t in nut.items()]
    m = plan_metrics(plan, sc, RECIPES, SHELF)
    return json.dumps({
        "status": "ok", "days": days, "shopping": shop, "nutrition": nutrition,
        "check": {"violations": [str(x) for x in validate(plan, sc, RECIPES, SHELF)],
                  "wasted": m["wasted_servings"], "trips": m["trips"], "batches": m["batches"],
                  "seconds": round(plan.stats.get("seconds", 0), 3), "nodes": plan.stats.get("nodes")},
    })
