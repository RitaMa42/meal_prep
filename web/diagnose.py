"""Plain-English reasons why a week has no plan, and the targets that would make it work.

The planner proves a week impossible, but its own reasons are terse ("no recipe fits this slot").
These checks look at the same rules one at a time, the way a person would, so the page can say
*which* rule is in the way: skips, cooking time, store days, nutrition targets or variety.
Each check is a necessary condition, so whatever it reports is a real conflict.
"""
from __future__ import annotations

from itertools import product

from mealprep.models import MEAL_ORDER, Scenario, perishable_shelf

import lang
from lang import t


def _names(items: list) -> str:
    return lang.names(items)


def _slots_text(sc: Scenario, slots: list) -> str:
    """'Mon lunch, Tue lunch and Wed dinner', or 'all 14 meals'."""
    if len(slots) == len(sc.slots):
        return t("all {n} meals", "全部 {n} 顿", n=len(slots))
    text = [t("{d} {m}", "{d}{m}", d=lang.day(sc, d), m=lang.word(m)) for d, m in slots]
    if len(text) > 6:
        return t("{a} and {n} more meals", "{a}等另外 {n} 顿", a=("、" if lang.zh() else ", ").join(text[:5]), n=len(text) - 5)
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
    return [(t("Lower protein to {x} g a day", "把每天蛋白质降到 {x} 克", x=x), {"min_protein_g": x}, {"min_protein_g": x})
            for x in (max(0, v - 20), max(0, v - 10), v)]


def _cap_steps(v: int) -> list:
    return [(t("Raise the calorie cap to {x}", "把热量上限提高到 {x}", x=x), {"max_kcal": x}, {"max_kcal": x}) for x in (v + 200, v + 100, v)]


def _min_steps(v: int) -> list:
    return [(t("Lower the calorie minimum to {x}", "把热量下限降到 {x}", x=x), {"min_kcal": x}, {"min_kcal": x})
            for x in (max(0, v - 200), max(0, v - 100), v)]


def explain(sc: Scenario, recipes: dict, shelf: dict, empty_slots: list | None = None) -> tuple[list, list]:
    """(reasons, suggested changes). Suggestions are (label, scenario changes, page patch)."""
    reasons, fixes = [], []
    meals = sorted(sc.meals, key=MEAL_ORDER.get)

    # Calorie range typed the wrong way round.
    if sc.max_kcal and sc.min_kcal and sc.min_kcal > sc.max_kcal:
        reasons.append(t("Your calorie minimum ({a:g}) is above your cap ({b:g}).", "你的热量下限（{a:g}）比上限（{b:g}）还高。", a=sc.min_kcal, b=sc.max_kcal))
        v = _round_up(sc.min_kcal + 300, 50)
        fixes.append([(t("Raise the calorie cap to {x}", "把热量上限提高到 {x}", x=v), {"max_kcal": v}, {"max_kcal": v})])
        v = max(0, _round_down(sc.max_kcal - 300, 50))
        fixes.append([(t("Lower the calorie minimum to {x}", "把热量下限降到 {x}", x=v), {"min_kcal": v}, {"min_kcal": v})])

    # Skips that leave a meal with no dishes, or too few for the week.
    for m in meals:
        pool = allowed(sc, recipes, m)
        need = sum(1 for _, mm in sc.slots if mm == m)
        if not pool:
            reasons.append(t("Your skips leave no {m} dishes at all.", "你不吃的东西排除后，{m}一道菜都不剩了。", m=lang.word(m)))
        elif sc.max_servings_per_recipe and len(pool) * sc.max_servings_per_recipe < need:
            reasons.append(t("Your skips leave {n} {m} dish{es}, and each can be served at most {c} times, which is fewer than your {need} {m}s.",
                             "排除后{m}只剩 {n} 道菜，每道最多吃 {c} 次，不够你的 {need} 顿{m}。",
                             n=len(pool), m=lang.word(m), es="es" if len(pool) != 1 else "", c=sc.max_servings_per_recipe, need=need))

    usable = [r for r in allowed(sc, recipes) if set(r.meal_types) & set(meals)
              and (not sc.max_servings_per_recipe
                   or r.min_servings - sc.max_servings_per_recipe <= sc.max_wasted_servings)]
    cap = sc.max_servings_per_recipe
    if cap and usable and len(usable) * cap < len(sc.slots) and not any("skips leave" in r for r in reasons):
        names = t(" ({x})", "（{x}）", x=_names([lang.dish(r) for r in usable])) if len(usable) <= 3 else ""
        reasons.append(t("Your skips and serving limits leave {n} dish{es}{names}, and each can be served at most {cap} time{s}, which covers fewer than your {k} meals.",
                         "排除和份数限制后只剩 {n} 道菜{names}，每道最多吃 {cap} 次，不够你的 {k} 顿饭。",
                         n=len(usable), es="es" if len(usable) != 1 else "", names=names, cap=cap, s="s" if cap != 1 else "", k=len(sc.slots)))
        back = sorted(sc.exclude_proteins, key=lambda pr: -sum(1 for r in recipes.values() if r.protein == pr))
        if back:
            pr = back[0]
            fixes.append([(t("Allow {p} again", "重新允许{p}", p=lang.word(pr)), {"exclude_proteins": [x for x in sc.exclude_proteins if x != pr]},
                           {"exclude_proteins": [x for x in sc.exclude_proteins if x != pr]})])
        v = -(-len(sc.slots) // len(usable))
        fixes.append([(t("Allow {v} servings of one dish", "同一道菜最多可以吃 {v} 份", v=v), {"max_servings_per_recipe": v}, {"max_servings_per_recipe": v})])

    if cap == 1:  # every dish once: no leftovers at all, so each meal needs its own cooking time
        reasons.append(t("Serving each dish only once means no leftovers: every meal must be cooked on its own",
                         "每道菜只吃一次就没有剩菜，每顿都要单独做")
                       + (t(", and only {n} dishes can be cooked as a single serving.", "，而只有 {n} 道菜能只做一份。", n=len(usable))
                          if sc.max_wasted_servings == 0 else t(".", "。")))
        ch = {"max_servings_per_recipe": 2}
        if sc.max_wasted_servings == 0:
            ch["max_wasted_servings"] = 1
        fixes.append([(t("Allow 2 servings of one dish", "同一道菜可以吃 2 份")
                        + (t(" and 1 wasted serving", "，并允许浪费 1 份") if len(ch) > 1 else ""), ch, dict(ch))])

    # Dish picks and pins that can never work.
    for rid in dict.fromkeys(list(sc.must_include) + [p["recipe_id"] for p in sc.pinned]):
        r = recipes[rid]
        if sc.is_excluded(r):
            why = [x for x in (r.protein,) if x in sc.exclude_proteins] + [t for t in r.tags if t in sc.exclude_tags]
            reasons.append(t("{d} is one of your dishes, but you skip {w}.", "你选了{d}，但你排除了{w}。", d=lang.dish(r),
                             w=_names([lang.word(x) for x in why]) or t("one of its ingredients", "它的一种食材")))
        elif not set(r.meal_types) & set(meals):
            reasons.append(t("{d} is a {m} dish, and you're not planning that meal.", "{d}是{m}的菜，但你没有安排这一餐。",
                             d=lang.dish(r), m=_names([lang.word(x) for x in r.meal_types])))
    for p in sc.pinned:
        r = recipes[p["recipe_id"]]
        if not sc.is_excluded(r) and p["meal"] in r.meal_types and not _fits_time(sc, r, p["day"], p["meal"]):
            reasons.append(t("{d} takes {n} min, and there isn't that much time to cook it for {day} {m}.",
                             "{d}要 {n} 分钟，{day}{m}前没有这么多时间做。",
                             d=lang.dish(r), n=r.active_minutes, day=lang.day(sc, p["day"]), m=lang.word(p["meal"])))

    # Nutrition targets no day can reach.
    nut = day_nutrition(sc, recipes)
    if nut and not (sc.max_kcal and sc.min_kcal and sc.min_kcal > sc.max_kcal):
        meal_word = _names([lang.word(m) for m in meals])
        if sc.min_protein_g and nut["max_protein"] < sc.min_protein_g:
            v = _round_down(nut["max_protein"])
            reasons.append(t("Even the highest-protein dishes you allow reach only {p:g} g of protein a day across {m}.",
                             "就算{m}都选蛋白质最高的菜，一天也只有 {p:g} 克蛋白质。", p=nut["max_protein"], m=meal_word))
            fixes.append(_protein_steps(v))
        elif sc.max_kcal and nut["min_kcal"] > sc.max_kcal:
            v = _round_up(nut["min_kcal"])
            reasons.append(t("Even your lightest {m} add up to {k:g} kcal a day, above your {c:g} cap.",
                             "就算{m}都选最清淡的，一天也有 {k:g} 千卡，超过你的上限 {c:g}。", m=meal_word, k=nut["min_kcal"], c=sc.max_kcal))
            fixes.append(_cap_steps(v))
        elif sc.min_kcal and nut["max_kcal"] < sc.min_kcal:
            v = _round_down(nut["max_kcal"], 50)
            reasons.append(t("Even your most filling {m} reach only {k:g} kcal a day, below your {c:g} minimum.",
                             "就算{m}都选最顶饱的，一天也只有 {k:g} 千卡，低于你的下限 {c:g}。", m=meal_word, k=nut["max_kcal"], c=sc.min_kcal))
            fixes.append(_min_steps(v))
        elif sc.min_protein_g and (nut["protein_in_range"] or 0) < sc.min_protein_g:
            best = nut["protein_in_range"]
            rng = ((f"{sc.min_kcal:g}–{sc.max_kcal:g}" if sc.min_kcal else t("under {x:g}", "{x:g} 以下", x=sc.max_kcal))
                   if sc.max_kcal else t("over {x:g}", "{x:g} 以上", x=sc.min_kcal))
            if best:
                reasons.append(t("Staying {r} kcal, the most protein a day can reach is {b:g} g.",
                                 "热量保持在 {r} 千卡时，一天最多只有 {b:g} 克蛋白质。", r=rng, b=best))
                v = _round_down(best)
                fixes.append(_protein_steps(v))
            else:
                reasons.append(t("No mix of your dishes stays {r} kcal a day.", "没有任何菜的组合能让一天保持在 {r} 千卡。", r=rng))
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
            reasons.append(t("The quickest dish you allow takes {q} min, but you never have more than {l} min to cook at once.",
                             "最快的菜也要 {q} 分钟，但你每次最多只有 {l} 分钟做饭。", q=quickest, l=longest))

    # Store days and trips.
    from_home = [r for r in pool if set(r.meal_types) & set(meals)
                 and perishable_shelf(r, shelf, sc.have_ingredients) is None]
    if not sc.shop_days or sc.max_trips == 0:
        start = t("You have no store days", "你没有能去超市的日子") if not sc.shop_days else t("You allowed 0 grocery trips", "你设置了 0 次采购")
        if from_home:
            reasons.append(t("{s}, so only dishes made entirely from pantry and fridge food can be cooked: {d}",
                             "{s}，所以只能做完全用家里存货和冰箱食材的菜：{d}", s=start, d=_names([lang.dish(r) for r in from_home[:3]]))
                           + (t(" and a few more.", "等几道。") if len(from_home) > 3 else t(".", "。")))
        else:
            reasons.append(t("{s}, so only pantry and fridge food can be used, and no dish you allow is made from those alone.",
                             "{s}，只能用家里存货和冰箱里的食材，而没有一道菜能只用这些做出来。", s=start))

    # Meals left with nothing, sorted by the rule in the way.
    if empty_slots:
        pinned_named = {(p["day"], p["meal"]) for p in sc.pinned if any(lang.dish(recipes[p["recipe_id"]]) in r for r in reasons)}
        probs = slot_problems(sc, recipes, [s for s in empty_slots if s not in pinned_named], shelf)
        if probs["skips"] and not any(("skips leave no" in r) or ("一道菜都不剩" in r) for r in reasons):
            reasons.append(t("Nothing you allow can be served for {x}.", "{x}没有可以吃的菜。", x=_slots_text(sc, probs["skips"])))
        if probs["time"] and not any(("quickest dish" in r) or ("最快的菜" in r) for r in reasons):
            keep = sc.max_leftover_days
            how = (t("you don't allow leftovers, so each meal must be cooked the same day", "你不吃剩菜，所以每顿都要当天做")
                   if keep == 0 else t("leftovers keep at most {k} day{s}", "剩菜最多放 {k} 天", k=keep, s="s" if keep != 1 else ""))
            reasons.append(t("There's no time to cook for {x}: {h}, and the cooking time before them is too short.",
                             "{x}来不及做：{h}，而之前的做饭时间太短。", x=_slots_text(sc, probs["time"]), h=how))
        if probs["shop"] and sc.shop_days and sc.max_trips:
            first = min(sc.shop_days)
            if all(d < first for d, _ in probs["shop"]) and first > 0:
                reasons.append(t("Your first store day is {d}, so before then you can only cook dishes made entirely from pantry and fridge food.",
                                 "你第一次去超市是{d}，在那之前只能做完全用家里存货和冰箱食材的菜。", d=lang.day(sc, first)))
            else:
                reasons.append(t("Fresh ingredients for {x} can't be bought in time on your store days ({d}).",
                                 "{x}的新鲜食材没法在你去超市的日子（{d}）及时买到。",
                                 x=_slots_text(sc, probs["shop"]), d=_names([lang.day(sc, d) for d in sorted(sc.shop_days)])))
    return reasons, fixes
