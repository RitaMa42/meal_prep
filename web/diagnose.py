"""Plain-English reasons why a week has no plan, and the targets that would make it work.

The planner proves a week impossible, but its own reasons are terse ("no recipe fits this slot").
These checks look at the same rules one at a time, the way a person would, so the page can say
*which* rule is in the way: skips, cooking time, store days, nutrition targets or variety.
Each check is a necessary condition, so whatever it reports is a real conflict.
"""
from __future__ import annotations

from itertools import product

from mealprep.models import MEAL_ORDER, Scenario, perishable_shelf


def _names(items: list) -> str:
    items = list(items)
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _slots_text(sc: Scenario, slots: list) -> str:
    """'Mon lunch, Tue lunch and Wed dinner', or 'all 14 meals'."""
    if len(slots) == len(sc.slots):
        return f"all {len(slots)} meals"
    text = [f"{sc.day_name(d)} {m}" for d, m in slots]
    if len(text) > 6:
        return ", ".join(text[:5]) + f" and {len(text) - 5} more meals"
    return _names(text)


def allowed(sc: Scenario, recipes: dict, meal: str | None = None) -> list:
    return [r for r in recipes.values()
            if not sc.is_excluded(r) and (meal is None or meal in r.meal_types)]


def _fits_time(sc: Scenario, r, day: int, meal: str) -> bool:
    for c in range(max(0, day - sc.leftover_limit(r)), day + 1):
        for win in sc.cook_options():
            if win and c == day and MEAL_ORDER[win] > MEAL_ORDER[meal]:
                continue
            if r.active_minutes <= sc.window_minutes(c, win):
                return True
    return False


def slot_problems(sc: Scenario, recipes: dict, slots: list, shelf: dict) -> dict:
    """Sort empty meals by the first rule that leaves them with nothing: skips, time, then shopping."""
    out = {"skips": [], "time": [], "shop": []}
    pins = sc.pinned_map()
    for d, m in slots:
        pool = [recipes[pins[(d, m)]]] if (d, m) in pins else list(recipes.values())
        pool = [r for r in pool if m in r.meal_types and not sc.is_excluded(r)]
        if not pool:
            out["skips"].append((d, m))
        elif not any(_fits_time(sc, r, d, m) for r in pool):
            out["time"].append((d, m))
        else:
            out["shop"].append((d, m))
    return out


def day_nutrition(sc: Scenario, recipes: dict) -> dict | None:
    """What one day's meals can add up to, one serving per meal, with the dishes left after skips."""
    meals = sorted(sc.meals, key=MEAL_ORDER.get)
    pools = []
    for m in meals:
        pool = sorted({(r.kcal, r.protein_g, r.id) for r in allowed(sc, recipes, m)})
        if not pool:
            return None
        pools.append(pool)
    lo_k, hi_k = sc.min_kcal or 0, sc.max_kcal or float("inf")
    combos = []
    for combo in product(*pools):
        ids = [c[2] for c in combo]
        if sc.max_same_recipe_per_day and max(ids.count(i) for i in ids) > sc.max_same_recipe_per_day:
            continue
        combos.append((sum(c[0] for c in combo), sum(c[1] for c in combo)))
    if not combos:
        return None
    in_range = [p for k, p in combos if lo_k <= k <= hi_k]
    enough_p = [k for k, p in combos if p >= (sc.min_protein_g or 0)]
    return {
        "max_protein": max(p for _, p in combos),
        "min_kcal": min(k for k, _ in combos),
        "max_kcal": max(k for k, _ in combos),
        "protein_in_range": max(in_range) if in_range else None,   # best protein inside the calorie range
        "kcal_for_protein": (min(enough_p), max(enough_p)) if enough_p else None,  # calories of days that hit protein
    }


def _round_down(x: float, step: int = 5) -> int:
    return int(x // step * step)


def _round_up(x: float, step: int = 50) -> int:
    return int(-(-x // step) * step)


def _protein_steps(v: int) -> list:
    """What one day can reach is a ceiling; a whole week with variety may need a little less."""
    return [(f"Lower protein to {x} g a day", {"min_protein_g": x}, {"min_protein_g": x})
            for x in (max(0, v - 20), max(0, v - 10), v)]


def _cap_steps(v: int) -> list:
    return [(f"Raise the calorie cap to {x}", {"max_kcal": x}, {"max_kcal": x}) for x in (v + 200, v + 100, v)]


def _min_steps(v: int) -> list:
    return [(f"Lower the calorie minimum to {x}", {"min_kcal": x}, {"min_kcal": x})
            for x in (max(0, v - 200), max(0, v - 100), v)]


def explain(sc: Scenario, recipes: dict, shelf: dict, empty_slots: list | None = None) -> tuple[list, list]:
    """(reasons, suggested changes). Suggestions are (label, scenario changes, page patch)."""
    reasons, fixes = [], []
    meals = sorted(sc.meals, key=MEAL_ORDER.get)

    # Calorie range typed the wrong way round.
    if sc.max_kcal and sc.min_kcal and sc.min_kcal > sc.max_kcal:
        reasons.append(f"Your calorie minimum ({sc.min_kcal:g}) is above your cap ({sc.max_kcal:g}).")
        v = _round_up(sc.min_kcal + 300, 50)
        fixes.append([(f"Raise the calorie cap to {v}", {"max_kcal": v}, {"max_kcal": v})])
        v = max(0, _round_down(sc.max_kcal - 300, 50))
        fixes.append([(f"Lower the calorie minimum to {v}", {"min_kcal": v}, {"min_kcal": v})])

    # Skips that leave a meal with no dishes, or too few for the week.
    for m in meals:
        pool = allowed(sc, recipes, m)
        need = sum(1 for _, mm in sc.slots if mm == m)
        if not pool:
            reasons.append(f"Your skips leave no {m} dishes at all.")
        elif sc.max_servings_per_recipe and len(pool) * sc.max_servings_per_recipe < need:
            reasons.append(f"Your skips leave {len(pool)} {m} dish{'es' if len(pool) != 1 else ''}, and each can "
                           f"be served at most {sc.max_servings_per_recipe} times, which is fewer than your {need} {m}s.")

    usable = [r for r in allowed(sc, recipes) if set(r.meal_types) & set(meals)
              and (not sc.max_servings_per_recipe
                   or r.min_servings - sc.max_servings_per_recipe <= sc.max_wasted_servings)]
    cap = sc.max_servings_per_recipe
    if cap and usable and len(usable) * cap < len(sc.slots) and not any("skips leave" in r for r in reasons):
        names = f" ({_names([r.name for r in usable])})" if len(usable) <= 3 else ""
        reasons.append(f"Your skips and serving limits leave {len(usable)} dish{'es' if len(usable) != 1 else ''}"
                       f"{names}, and each can be served at most {cap} time{'s' if cap != 1 else ''}, "
                       f"which covers fewer than your {len(sc.slots)} meals.")
        back = sorted(sc.exclude_proteins, key=lambda pr: -sum(1 for r in recipes.values() if r.protein == pr))
        if back:
            pr = back[0]
            fixes.append([(f"Allow {pr} again", {"exclude_proteins": [x for x in sc.exclude_proteins if x != pr]},
                           {"exclude_proteins": [x for x in sc.exclude_proteins if x != pr]})])
        v = -(-len(sc.slots) // len(usable))
        fixes.append([(f"Allow {v} servings of one dish", {"max_servings_per_recipe": v}, {"max_servings_per_recipe": v})])

    if cap == 1:  # every dish once: no leftovers at all, so each meal needs its own cooking time
        reasons.append(f"Serving each dish only once means no leftovers: every meal must be cooked on its own"
                       + (f", and only {len(usable)} dishes can be cooked as a single serving." if sc.max_wasted_servings == 0
                          else "."))
        ch = {"max_servings_per_recipe": 2}
        if sc.max_wasted_servings == 0:
            ch["max_wasted_servings"] = 1
        fixes.append([("Allow 2 servings of one dish" + (" and 1 wasted serving" if len(ch) > 1 else ""), ch, dict(ch))])

    # Dish picks and pins that can never work.
    for rid in dict.fromkeys(list(sc.must_include) + [p["recipe_id"] for p in sc.pinned]):
        r = recipes[rid]
        if sc.is_excluded(r):
            why = [x for x in (r.protein,) if x in sc.exclude_proteins] + [t for t in r.tags if t in sc.exclude_tags]
            reasons.append(f"{r.name} is one of your dishes, but you skip {_names(why) or 'one of its ingredients'}.")
        elif not set(r.meal_types) & set(meals):
            reasons.append(f"{r.name} is a {_names(list(r.meal_types))} dish, and you're not planning that meal.")
    for p in sc.pinned:
        r = recipes[p["recipe_id"]]
        if not sc.is_excluded(r) and p["meal"] in r.meal_types and not _fits_time(sc, r, p["day"], p["meal"]):
            reasons.append(f"{r.name} takes {r.active_minutes} min, and there isn't that much time to cook it "
                           f"for {sc.day_name(p['day'])} {p['meal']}.")

    # Nutrition targets no day can reach.
    nut = day_nutrition(sc, recipes)
    if nut and not (sc.max_kcal and sc.min_kcal and sc.min_kcal > sc.max_kcal):
        meal_word = _names(meals)
        if sc.min_protein_g and nut["max_protein"] < sc.min_protein_g:
            v = _round_down(nut["max_protein"])
            reasons.append(f"Even the highest-protein dishes you allow reach only {nut['max_protein']:g} g of protein "
                           f"a day across {meal_word}.")
            fixes.append(_protein_steps(v))
        elif sc.max_kcal and nut["min_kcal"] > sc.max_kcal:
            v = _round_up(nut["min_kcal"])
            reasons.append(f"Even your lightest {meal_word} add up to {nut['min_kcal']:g} kcal a day, "
                           f"above your {sc.max_kcal:g} cap.")
            fixes.append(_cap_steps(v))
        elif sc.min_kcal and nut["max_kcal"] < sc.min_kcal:
            v = _round_down(nut["max_kcal"], 50)
            reasons.append(f"Even your most filling {meal_word} reach only {nut['max_kcal']:g} kcal a day, "
                           f"below your {sc.min_kcal:g} minimum.")
            fixes.append(_min_steps(v))
        elif sc.min_protein_g and (nut["protein_in_range"] or 0) < sc.min_protein_g:
            best = nut["protein_in_range"]
            rng = (f"{sc.min_kcal:g}–{sc.max_kcal:g}" if sc.min_kcal else f"under {sc.max_kcal:g}") if sc.max_kcal \
                else f"over {sc.min_kcal:g}"
            if best:
                reasons.append(f"Staying {rng} kcal, the most protein a day can reach is {best:g} g.")
                v = _round_down(best)
                fixes.append(_protein_steps(v))
            else:
                reasons.append(f"No mix of your dishes stays {rng} kcal a day.")
            lo, hi = nut["kcal_for_protein"]
            if sc.max_kcal and lo > sc.max_kcal:
                v = _round_up(lo)
                fixes.append(_cap_steps(v))
            elif sc.min_kcal and hi < sc.min_kcal:
                v = _round_down(hi, 50)
                fixes.append(_min_steps(v))

    # Cooking time: is there ever enough time for the quickest dish?
    pool = allowed(sc, recipes)
    if pool:
        quickest = min(r.active_minutes for r in pool if set(r.meal_types) & set(meals)) \
            if any(set(r.meal_types) & set(meals) for r in pool) else None
        longest = max(sc.window_minutes(d, w) for d in range(sc.days) for w in sc.cook_options())
        if quickest and longest < quickest:
            reasons.append(f"The quickest dish you allow takes {quickest} min, but you never have more than "
                           f"{longest} min to cook at once.")

    # Store days and trips.
    from_home = [r for r in pool if set(r.meal_types) & set(meals)
                 and perishable_shelf(r, shelf, sc.have_ingredients) is None]
    if not sc.shop_days or sc.max_trips == 0:
        start = "You have no store days" if not sc.shop_days else "You allowed 0 grocery trips"
        if from_home:
            reasons.append(f"{start}, so only dishes made entirely from pantry and fridge food can be cooked: "
                           f"{_names([r.name for r in from_home[:3]])}" + (" and a few more." if len(from_home) > 3 else "."))
        else:
            reasons.append(f"{start}, so only pantry and fridge food can be used, and no dish you allow is made "
                           f"from those alone.")

    # Meals left with nothing, sorted by the rule in the way.
    if empty_slots:
        pinned_named = {(p["day"], p["meal"]) for p in sc.pinned if any(recipes[p["recipe_id"]].name in r for r in reasons)}
        probs = slot_problems(sc, recipes, [s for s in empty_slots if s not in pinned_named], shelf)
        if probs["skips"] and not any("skips leave no" in r for r in reasons):
            reasons.append(f"Nothing you allow can be served for {_slots_text(sc, probs['skips'])}.")
        if probs["time"] and not any("quickest dish" in r for r in reasons):
            keep = sc.max_leftover_days
            how = ("you don't allow leftovers, so each meal must be cooked the same day"
                   if keep == 0 else f"leftovers keep at most {keep} day{'s' if keep != 1 else ''}")
            reasons.append(f"There's no time to cook for {_slots_text(sc, probs['time'])}: "
                           f"{how}, and the cooking time before them is too short.")
        if probs["shop"] and sc.shop_days and sc.max_trips:
            first = min(sc.shop_days)
            if all(d < first for d, _ in probs["shop"]) and first > 0:
                reasons.append(f"Your first store day is {sc.day_name(first)}, so before then you can only cook "
                               f"dishes made entirely from pantry and fridge food.")
            else:
                reasons.append(f"Fresh ingredients for {_slots_text(sc, probs['shop'])} can't be bought in time "
                               f"on your store days ({_names([sc.day_name(d) for d in sorted(sc.shop_days)])}).")
    return reasons, fixes
