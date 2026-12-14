"""Bridge between the web page and Rita's planner. Returns plain JSON-ready dicts."""
from __future__ import annotations

import json
import time
from dataclasses import replace

from mealprep.models import MEAL_ORDER, Scenario, batch_window, load_recipes, load_shelf_life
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
        return json.dumps({"status": plan.status, "reason": reason or [], "alternatives": alternatives(sc)})

    days = []
    for d in range(sc.days):
        days.append({"name": sc.day_name(d), "budget": sc.cook_minutes[d],
                     "shop": [], "cook": [], "eat": []})
    trips: dict = {}
    for b, t in plan.shopping.items():
        trips.setdefault(t, []).append((b[1], RECIPES[b[0]].name))
    for t, items in trips.items():
        days[t]["shop"] = [n for _, n in sorted(items)]
    for b, slots in sorted(plan.batches().items(), key=lambda kv: (kv[0][1], MEAL_ORDER.get(batch_window(kv[0]), 0))):
        rid, c = b[0], b[1]
        r = RECIPES[rid]
        days[c]["cook"].append({"id": rid, "name": r.name, "servings": max(len(slots), r.min_servings),
                                "before": batch_window(b),
                                "eaten": len(slots), "minutes": r.active_minutes})
    for (d, m), (rid, c, *_) in sorted(plan.meals.items(), key=lambda kv: (kv[0][0], MEAL_ORDER[kv[0][1]])):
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


def _relaxations(sc: Scenario):
    """One-rule changes, mildest first: (label, changes to the scenario, patch for the page)."""
    days = range(sc.days)
    name = sc.day_name
    out = []
    for rid in dict.fromkeys(sc.must_include):
        out.append((f"Leave out {RECIPES[rid].name}", {"must_include": [r for r in sc.must_include if r != rid]},
                    {"drop_pick": rid}))
    for p in sc.pinned:
        out.append((f"Unpin {RECIPES[p['recipe_id']].name} from {name(p['day'])} {p['meal']}",
                    {"pinned": [q for q in sc.pinned if q is not p]}, {"drop_pick": p["recipe_id"]}))
    if sc.max_trips < len(sc.shop_days):
        out.append(("Allow one more grocery trip", {"max_trips": sc.max_trips + 1}, {"max_trips": sc.max_trips + 1}))
    for d in days:
        if d not in sc.shop_days:
            out.append((f"Add {name(d)} as a store day", {"shop_days": sorted(sc.shop_days + [d])}, {"shop_day": d}))
    for extra in (15, 30):
        for d in sorted(days, key=lambda d: sc.cook_minutes[d]):
            if sc.cook_windows:
                for m in sc.cook_options():
                    wins = [dict(w) for w in sc.cook_windows]
                    wins[d][m] = int(wins[d].get(m, 0) or 0) + extra
                    mins = [sum(int(x or 0) for x in w.values()) for w in wins]
                    out.append((f"Cook {extra} more minutes before {m} on {name(d)}",
                                {"cook_windows": wins, "cook_minutes": mins}, {"cook_windows": wins}))
            else:
                mins = list(sc.cook_minutes)
                mins[d] += extra
                out.append((f"Cook {extra} more minutes on {name(d)}", {"cook_minutes": mins}, {"cook_minutes": mins}))
    if sc.min_protein_g:
        for cut in (10, 20):
            v = max(0, sc.min_protein_g - cut)
            out.append((f"Lower protein to {v:g} g a day", {"min_protein_g": v}, {"min_protein_g": v}))
    if sc.min_kcal:
        v = max(0, sc.min_kcal - 100)
        out.append((f"Lower the calorie minimum to {v:g}", {"min_kcal": v}, {"min_kcal": v}))
    if sc.max_kcal:
        v = sc.max_kcal + 150
        out.append((f"Raise the calorie cap to {v:g}", {"max_kcal": v}, {"max_kcal": v}))
    out.append(("Allow one more wasted serving", {"max_wasted_servings": sc.max_wasted_servings + 1},
                {"max_wasted_servings": sc.max_wasted_servings + 1}))
    if sc.max_servings_per_recipe:
        v = sc.max_servings_per_recipe + 1
        out.append((f"Allow {v} servings of one dish", {"max_servings_per_recipe": v}, {"max_servings_per_recipe": v}))
    for t in sc.exclude_tags:
        out.append((f"Allow {t} dishes again", {"exclude_tags": [x for x in sc.exclude_tags if x != t]},
                    {"exclude_tags": [x for x in sc.exclude_tags if x != t]}))
    for pr in sc.exclude_proteins:
        out.append((f"Allow {pr} again", {"exclude_proteins": [x for x in sc.exclude_proteins if x != pr]},
                    {"exclude_proteins": [x for x in sc.exclude_proteins if x != pr]}))
    return out


def alternatives(sc: Scenario, want: int = 3, budget: float = 6.0) -> list:
    """The first few single-rule changes that make the week solvable (food-safety limits are never relaxed)."""
    found, seen, start = [], set(), time.perf_counter()
    for label, changes, patch in _relaxations(sc):
        if len(found) >= want or time.perf_counter() - start > budget:
            break
        kind = next(iter(patch))
        if kind in seen and kind in ("shop_day", "cook_minutes", "cook_windows", "min_protein_g"):
            continue  # one suggestion of each kind is enough
        try:
            plan = plan_meals(replace(sc, **changes), RECIPES, SHELF, time_limit=1.0, node_limit=20_000)
        except ValueError:
            continue
        if plan.status == "ok":
            seen.add(kind)
            found.append({"label": label, "patch": patch,
                          "trips": len(set(plan.shopping.values())), "batches": len(set(plan.meals.values()))})
    return found
