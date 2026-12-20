"""Bridge between the web page and Rita's planner. Returns plain JSON-ready dicts."""
from __future__ import annotations

import json
import time
from dataclasses import replace

from mealprep.models import MEAL_ORDER, Scenario, batch_servings, batch_window, load_recipes, load_shelf_life
from mealprep.planner import plan_meals
from mealprep.report import fridge_after, nutrition_by_day, shopping_list
from mealprep.stage1_meals import MealSelectionCSP
from mealprep.validator import plan_metrics, validate

import lang
import myrecipes
from diagnose import _fits_time, allowed, explain
from lang import t

RECIPES = load_recipes()
SITE_RECIPES = dict(RECIPES)
NO_LIMIT = 999  # minutes before a meal on a Cook day: as long as it takes  # the built-in book; RECIPES is the pool for the current request
SHELF = load_shelf_life()
FIELDS = set(Scenario.__dataclass_fields__)

# Meat in the fridge is picked by cut. Each cut also stands in for the recipe meats it can replace
# (a ribeye works where a recipe says "beef" or "sirloin steak"; drumsticks work for "bone-in chicken pieces").
_CHICKEN_PIECES = ["chicken thigh", "chicken drumsticks", "chicken wings"]
_STEAKS = ["sirloin steak", "ribeye", "tenderloin", "strip steak", "flank steak", "skirt steak"]
_BRAISE = ["beef brisket", "beef shank", "chuck", "short ribs", "oxtail", "stewing beef"]
_LAMB = ["lamb leg", "lamb shoulder", "lamb chops", "rack of lamb", "lamb shank", "lamb (bone-in pieces)"]
COVERS = {
    "whole chicken": ["chicken", "chicken breast", "bone-in chicken pieces", *_CHICKEN_PIECES],
    "chicken breast": ["chicken"], "chicken tenders": ["chicken", "chicken breast"],
    **{c: ["chicken", "bone-in chicken pieces"] for c in _CHICKEN_PIECES},
    "bone-in chicken pieces": ["chicken"],
    **{c: ["beef"] + [x for x in _STEAKS if x != c] for c in _STEAKS},
    **{c: ["beef"] + [x for x in _BRAISE if x != c] for c in _BRAISE},
    "pork loin": ["pork chop"], "pork tenderloin": ["pork chop"], "pork chop": ["pork loin"],
    "pork butt": ["pork shoulder"], "pork shoulder": ["pork butt"],
    "pork knuckle": ["pork trotters"], "pork trotters": ["pork knuckle"],
    **{c: ["lamb"] + [x for x in _LAMB if x not in (c, "lamb leg", "rack of lamb")] for c in _LAMB},
    # fridges saved before meats were picked by cut
    "chicken": ["chicken breast", "bone-in chicken pieces", *_CHICKEN_PIECES],
    "beef": _STEAKS + _BRAISE,
    "lamb": _LAMB,
}


def fridge_names(have: list, amounts: dict | None = None) -> list:
    """The fridge as the planner reads it: each meat cut also counts as the recipe meats it can replace.
    A cut with an amount passes that amount on (the planner shares it by name, so two different
    stand-ins in one week could each count it; rare, and the shopping list still shows what is used)."""
    amounts = amounts if amounts is not None else {}
    out = list(dict.fromkeys(have))
    for h in list(out):
        for x in COVERS.get(h.lower(), []):
            if x not in out:
                out.append(x)
                if h in amounts and x not in amounts:
                    amounts[x] = amounts[h]
    return out


def _from_fridge(item: str, origin: dict) -> str:
    """'ribeye (as beef)': the cut you have, and what the recipe calls it."""
    if item not in origin:
        return lang.item(item)
    return t("{c} (as {i})", "{c}（当{i}用）", c=lang.item(origin[item]), i=lang.item(item))


def use_pool(raw: dict) -> None:
    """Which recipes this request plans with: the site's ("site"), your own ("mine") or both (default).
    RECIPES is changed in place so every helper that reads it sees the same pool."""
    pool = raw.get("pool") or "both"
    RECIPES.clear()
    if pool != "mine":
        RECIPES.update(SITE_RECIPES)
    if pool != "site":
        for d in raw.get("mine") or []:
            try:
                r = myrecipes.to_recipe(d)
            except (KeyError, TypeError, ValueError):
                continue  # a half-finished recipe is skipped, never breaks the plan
            if r.ingredients:
                RECIPES[r.id] = r


def reset_pool() -> None:
    RECIPES.clear()
    RECIPES.update(SITE_RECIPES)


def _scenario(raw: dict) -> Scenario:
    kw = {k: v for k, v in raw.items() if k in FIELDS}
    # dish picks and swaps outside the chosen pool are dropped rather than failing the plan
    if kw.get("must_include"):
        kw["must_include"] = [r for r in kw["must_include"] if r in RECIPES]
    if kw.get("pinned"):
        kw["pinned"] = [p for p in kw["pinned"] if p.get("recipe_id") in RECIPES]
    # no store days ticked but trips allowed: any day can be a store day, the planner picks up to max_trips
    if "shop_days" in kw and not kw["shop_days"] and kw.get("max_trips", 0) > 0:
        kw["shop_days"] = list(range(kw.get("days", 7)))
    if kw.get("have_ingredients"):
        kw["have_amounts"] = dict(kw.get("have_amounts") or {})
        kw["have_ingredients"] = fridge_names(kw["have_ingredients"], kw["have_amounts"])
    return Scenario(**kw)


def recipe_catalog() -> str:
    return json.dumps([
        {"id": r.id, "name": r.name, "protein": r.protein, "cuisine": r.cuisine,
         "meal_types": list(r.meal_types), "tags": list(r.tags), "minutes": r.active_minutes,
         "kcal": r.kcal, "protein_g": r.protein_g, "leftover_days": r.leftover_days,
         "min_servings": r.min_servings, "max_servings": r.max_servings,
         "ingredients": [i.item for i in r.ingredients]}
        for r in RECIPES.values()])


def _amount(item: str, qty: float, unit: str) -> str:
    """'250 g chicken drumsticks', '3 eggs'."""
    item = lang.item(item)
    if unit == "pcs":
        q = round(qty) if qty >= 1 else round(qty, 1)
        return t("{q:g} {i}", "{i} {q:g} 个", q=q, i=item)
    q = round(qty, -1) if qty >= 100 else round(qty)
    return t("{q:g} {u} {i}", "{i} {q:g} {u}", q=q, u=unit, i=item)


def _before_first_trip(sc: Scenario):
    """When the days before the first store day are what breaks the week (a store day on day 1 would fix it),
    name the dishes the fridge almost covers and exactly what each still needs."""
    if not sc.shop_days or not sc.max_trips or min(sc.shop_days) == 0:
        return None
    if _try(sc, {"shop_days": sorted(set(sc.shop_days) | {0})}, 4_000) is None:
        return None  # something else is in the way too
    first = min(sc.shop_days)
    have = {h.lower() for h in sc.have_ingredients}
    meals = sorted(sc.meals, key=MEAL_ORDER.get)
    near = []
    for r in allowed(sc, RECIPES):
        ms = [m for m in meals if m in r.meal_types]
        if not ms or not any(_fits_time(sc, r, 0, m) for m in ms):
            continue
        miss = sorted({i.item for i in r.ingredients if SHELF.get(i.category) is not None and i.item.lower() not in have})
        if 0 < len(miss) <= 2:
            liked = (r.protein in sc.prefer_proteins) + (r.cuisine in sc.prefer_cuisines)
            near.append((len(miss), -liked, -r.protein_g, r.id, r, miss))
    near.sort(key=lambda x: x[:4])
    near = near[:4]
    days = lang.names([lang.day(sc, d) for d in range(first)])
    if not near:
        why = t("Before your first store day ({f}), {d} must be cooked from your fridge and pantry, and they don't hold enough for that.",
                "第一次去超市（{f}）之前，{d}只能用冰箱和家里存货做饭，现有的食材不够。", f=lang.day(sc, first), d=days)
        return why, []
    lines = [t("{dish} needs {x}", "{dish}还缺{x}", dish=lang.dish(r), x=lang.names([lang.item(i) for i in miss]))
             for *_, r, miss in near]
    why = t("Before your first store day ({f}), {d} must be cooked from your fridge and pantry. The closest dishes are each missing a little: {l}.",
            "第一次去超市（{f}）之前，{d}只能用冰箱和家里存货做饭。最接近的几道菜各差一点：{l}。",
            f=lang.day(sc, first), d=days, l=t("; ", "；").join(lines))
    add, seen = [], set()
    for *_, r, miss in near:
        if tuple(miss) in seen or len(add) == 2:
            continue
        seen.add(tuple(miss))
        add.append([(t("I have {x} too", "我也有{x}", x=lang.names([lang.item(i) for i in miss])),
                     {"have_ingredients": list(sc.have_ingredients) + miss}, {"add_have": miss})])
    ch = {"shop_days": sorted(set(sc.shop_days) | {0})}
    add.append([(t("Add {d} as a store day", "{d}也去超市", d=lang.day(sc, 0)), ch, {"shop_day": 0})])
    return why, add


def why_not(sc: Scenario, plan) -> tuple[list, list]:
    """Readable reasons for a failed plan, plus suggested changes worked out from them."""
    csp = MealSelectionCSP(replace(sc, must_include=[]), RECIPES, SHELF)
    empty = [s for s in csp.empty_reasons if isinstance(s, tuple)]
    reasons, fixes = explain(sc, RECIPES, SHELF, empty)
    no_shop = not sc.shop_days or sc.max_trips == 0
    if no_shop and sc.have_amounts and _try(sc, {"have_amounts": {}}, 4_000) is not None:
        # the right dishes are in the fridge, there just isn't enough of them: say so instead of listing dishes
        start = t("You have no store days", "你没有能去超市的日子") if not sc.shop_days else t("You allowed 0 grocery trips", "你设置了 0 次采购")
        reasons = [r for r in reasons if not r.startswith(start)]
        reasons.insert(0, t("{s}, so the whole week has to come from your fridge and pantry, and there isn't enough food in your fridge for all {n} meals.",
                            "{s}，所以这一周只能吃冰箱和家里存货，而冰箱里的食材不够 {n} 顿饭。", s=start, n=sc.days * len(sc.meals)))
    before = _before_first_trip(sc)
    if before:
        why, add = before
        old = ("Your first store day", "你第一次去超市")
        reasons = [r for r in reasons if not r.startswith(old)] + [why]
        fixes = add + fixes
    raw = plan.stats.get("reason")
    if isinstance(raw, dict):  # keep the planner's own words about picked dishes; slots are covered above
        by_name = {r.name: r for r in RECIPES.values()}
        for k, v in raw.items():
            if " " in k:
                k = ", ".join(lang.dish(by_name[n]) if n in by_name else n for n in k.split(", "))
                v = lang.t(v, PLANNER_ZH.get(v, v))
                if not any(k in r for r in reasons):
                    reasons.append(t("{k}: {v}.", "{k}：{v}。", k=k, v=v))
    if plan.status == "limit":
        picks = len(set(sc.must_include)) + len(sc.pinned)
        reasons.append(t("The search ran out of time before finding a plan or proving there is none",
                         "还没找到方案、也没能证明无解，搜索就超时了")
                       + (t(". Your {n} picked dishes make this week slow to check.", "。你选了 {n} 道菜，这一周检查起来比较慢。", n=picks)
                          if picks >= 3 else t(".", "。")))
    elif not reasons:
        reasons.append(t("Each of your rules can be met on its own, but not all of them in the same week.",
                         "你的每条规则单独都能满足，但没法在同一周里同时满足。"))
    return reasons, fixes


PLANNER_ZH = {
    "this dish can't fit any meal (cooking time, meal type, skips or freshness)": "这道菜放不进任何一餐（做饭时间、餐别、排除项或新鲜度）",
    "this dish can't fit in any meal together with your other rules": "加上你的其他规则后，这道菜放不进任何一餐",
    "these dishes can't all fit together with your other rules": "加上你的其他规则后，这几道菜没法同时安排",
}


def _trip_days(plan) -> list:
    return sorted(set(plan.shopping.values()) - {None})


def _fridge_first(plan, sc: Scenario):
    """Eat from the fridge before shopping. The planner keeps trips to a minimum but does not care
    which store day comes first, so with food at home it could still send you shopping on day 1.
    While the earliest trip can be skipped without needing more trips, plan again without that store day."""
    if not sc.have_ingredients:
        return plan, sc
    for _ in range(3):
        trips = _trip_days(plan)
        if not trips:
            break
        later = replace(sc, shop_days=[d for d in sc.shop_days if d > trips[0]])
        alt = plan_meals(later, RECIPES, SHELF, time_limit=2.0, node_limit=40_000)
        if alt.status != "ok" or len(_trip_days(alt)) > len(trips):
            break
        plan, sc = alt, later
    return plan, sc


def _ledger(plan, sc: Scenario, sl: dict, origin: dict, mine: list) -> list:
    """Day by day, what goes into the fridge (that day's shopping) and what comes out (that day's cooking),
    so the page can keep the fridge up to date as the week goes by. Only fresh and frozen food: pantry
    staples and seasonings aren't tracked. A recipe meat cooked from a cut in your fridge comes out of that cut."""
    days = [{"buy": [], "use": []} for _ in range(sc.days)]
    cat = {}
    for r in RECIPES.values():
        for i in r.ingredients:
            cat.setdefault(i.item, i.category)
    for tr in range(sc.days):
        for (i, u), q in sorted(sl.get(tr, {}).items()):
            if SHELF.get(cat.get(i)) is not None:
                days[tr]["buy"].append({"item": i, "qty": round(q, 1), "unit": u, "frozen": cat.get(i) == "frozen"})
    for b, n in batch_servings(plan.batches(), RECIPES).items():
        use = {}
        for i in RECIPES[b[0]].ingredients:
            if SHELF.get(i.category) is None:
                continue
            name = i.item if i.item in mine else origin.get(i.item, i.item)
            use[(name, i.unit)] = use.get((name, i.unit), 0) + i.qty_per_serving * n
        days[b[1]]["use"] += [{"item": k, "qty": round(q, 1), "unit": u} for (k, u), q in sorted(use.items())]
        days[b[1]].setdefault("cook", []).append(b[0])
    return days


def _variety_note(plan, sc: Scenario):
    """The planner spreads dishes out on its own; when a week still cooks the same few dishes,
    the pool of dishes that fit is small. Say so, and what would widen it."""
    cooks = [b[0] for b in plan.batches()]
    if len(cooks) < 4 or len(set(cooks)) * 2 > len(cooks):
        return None
    tips = []
    if not sc.max_trips:
        tips.append(t("allow a grocery trip", "允许去一次超市"))
    elif len(sc.shop_days) < sc.days:
        tips.append(t("tick more store days (or none, so any day works)", "多勾几个采购日（或都不勾，哪天都行）"))
    tips.append(t("add more food to your fridge", "往冰箱里多加点食材"))
    if sc.exclude_proteins or sc.exclude_tags or sc.exclude_ingredients:
        tips.append(t("skip fewer things", "少排除一些"))
    if sc.must_include or sc.pinned:
        tips.append(t("pick fewer dishes", "少选几道指定的菜"))
    return t("Only {n} dishes fit this week, so some come back. To mix it up: {w}.",
             "这一周只有 {n} 道菜合适，所以有的会重复。想多点花样：{w}。",
             n=len(set(cooks)), w=t("; ", "；").join(tips))


def make_plan(scenario_json: str) -> str:
    raw = json.loads(scenario_json)
    lang.set(raw.get("lang"))
    use_pool(raw)
    try:
        return _make_plan(raw)
    finally:
        reset_pool()


def _make_plan(raw: dict) -> str:
    if not RECIPES:
        return json.dumps({"status": "error", "reason": [t(
            "You have no recipes of your own yet. Add some in My recipes, or plan with the site's recipes too.",
            "你还没有自己的菜谱。去“我的菜谱”加几道，或者也用网站的菜谱来排。")]})
    sc = _scenario(raw)
    try:
        plan = plan_meals(sc, RECIPES, SHELF, time_limit=8.0, node_limit=200_000)
        first_shop = None
        if plan.status != "ok" and not sc.have_ingredients and sc.max_trips > 0 and sc.shop_days and 0 not in sc.shop_days:
            # Nothing in the fridge and no store day before the week starts: nothing to cook on day 1.
            # Most people simply haven't filled in their fridge, so try a first shop on day 1 and say so.
            sc0 = replace(sc, shop_days=[0] + list(sc.shop_days))
            p0 = plan_meals(sc0, RECIPES, SHELF, time_limit=8.0, node_limit=200_000)
            if p0.status == "ok":
                plan, sc = p0, sc0
                first_shop = t("Your fridge is empty, so your first shop is {d}. Tell us what's in your fridge and we'll plan around it.",
                               "你的冰箱是空的，所以第一次采购放在{d}。告诉我们冰箱里有什么，我们会照着它来排。", d=lang.day(sc, 0))
        if plan.status == "ok":
            plan, sc = _fridge_first(plan, sc)
    except ValueError as e:
        return json.dumps({"status": "error", "reason": str(e)})
    if plan.status != "ok":
        reasons, fixes = why_not(sc, plan)
        return json.dumps({"status": plan.status, "reason": reasons, "alternatives": alternatives(sc, fixes)})

    days = []
    for d in range(sc.days):
        days.append({"name": lang.day(sc, d), "budget": sc.cook_minutes[d],
                     "shop": [], "cook": [], "eat": []})
    sl = shopping_list(plan, RECIPES, SHELF, sc.have_ingredients, sc.have_amounts)
    for tr in range(sc.days):  # what to buy on each trip, item by item
        days[tr]["shop"] = [_amount(i, q, u) for (i, u), q in sorted(sl.get(tr, {}).items())]
    pantry: dict = {}  # staples assumed at home: listed on the first trip so nobody is caught short
    first_trip = min(set(plan.shopping.values()) - {None}, default=None)
    listed = set()
    trip_of = lambda b: first_trip if plan.shopping.get(b) is None else plan.shopping[b]
    for b in sorted(plan.batches(), key=lambda b: (trip_of(b) is None, trip_of(b) or 0)):
        tr = trip_of(b)
        for ing in RECIPES[b[0]].ingredients:
            if SHELF.get(ing.category) is None and ing.category != "seasoning" and tr is not None and ing.item not in listed:
                listed.add(ing.item)
                pantry.setdefault(tr, set()).add(ing.item)
    for tr, items in pantry.items():
        days[tr]["check"] = sorted(lang.item(i) for i in items)
    for b, slots in sorted(plan.batches().items(), key=lambda kv: (kv[0][1], MEAL_ORDER.get(batch_window(kv[0]), 0))):
        rid, c = b[0], b[1]
        r = RECIPES[rid]
        days[c]["cook"].append({"id": rid, "name": lang.dish(r), "servings": max(len(slots), r.min_servings),
                                "before": batch_window(b),
                                "eaten": len(slots), "minutes": r.active_minutes,
                                "optional": [lang.optional(o) for o in r.optional]})
    for (d, m), (rid, c, *_) in sorted(plan.meals.items(), key=lambda kv: (kv[0][0], MEAL_ORDER[kv[0][1]])):
        days[d]["eat"].append({"meal": m, "id": rid, "name": lang.dish(RECIPES[rid]),
                               "age": d - c})

    mine = list(raw.get("have_ingredients") or [])
    origin: dict = {}  # recipe meat -> the cut in your fridge standing in for it (cuts with an amount first)
    for h in sorted(mine, key=lambda h: h not in (raw.get("have_amounts") or {})):
        for x in COVERS.get(h.lower(), []):
            if x not in mine:
                origin.setdefault(x, h)
    shop = []
    for key in sorted(k for k in sl if k not in ("have", "pantry", "season")) + [k for k in ("have", "pantry", "season") if k in sl]:
        title = {"have": t("From your fridge", "冰箱里已有"), "pantry": t("From the pantry", "家里常备"),
                 "season": t("Seasonings, if you're out", "调味料（家里没有再买）")}.get(key) or lang.day(sc, key)
        shop.append({"title": title, "kind": key if isinstance(key, str) else "trip", "items": [
            {"item": _from_fridge(i, origin) if key == "have" else lang.item(i), "qty": round(q, 1), "unit": u}
            for (i, u), q in sorted(sl[key].items())]})

    nut = nutrition_by_day(plan, sc, RECIPES)
    nutrition = [{"name": lang.day(sc, d), **{k: round(v) for k, v in tot.items()}} for d, tot in nut.items()]
    m = plan_metrics(plan, sc, RECIPES, SHELF)
    return json.dumps({
        "variety": _variety_note(plan, sc), "first_shop": first_shop,
        "status": "ok", "days": days, "shopping": shop, "nutrition": nutrition,
        "season": [{"item": lang.item(i), "qty": round(q, 1), "unit": u} for (i, u), q in sorted(sl.get("season", {}).items())],
        "fridge": {"left": {k: round(v, 2) for k, v in fridge_after(plan, sc, RECIPES, SHELF).items()}},
        "ledger": _ledger(plan, sc, sl, origin, mine),
        "check": {"violations": [str(x) for x in validate(plan, sc, RECIPES, SHELF)],
                  "wasted": m["wasted_servings"], "trips": m["trips"], "batches": m["batches"],
                  "seconds": round(plan.stats.get("seconds", 0), 3), "nodes": plan.stats.get("nodes")},
    })


def _relaxations(sc: Scenario):
    """One-rule changes, mildest and cheapest to test first: (label, changes to the scenario, patch for the page)."""
    days = range(sc.days)
    name = lambda d: lang.day(sc, d)  # noqa: E731
    W = lang.word
    D = lambda rid: lang.dish(RECIPES[rid])  # noqa: E731
    out = []
    picks = list(dict.fromkeys(sc.must_include))
    for rid in picks:
        out.append((t("Leave out {d}", "不选{d}", d=D(rid)), {"must_include": [r for r in sc.must_include if r != rid]},
                    {"drop_pick": rid}))
    for p in sc.pinned:
        out.append((t("Unpin {d} from {day} {m}", "不把{d}固定在{day}{m}", d=D(p["recipe_id"]), day=name(p["day"]), m=W(p["meal"])),
                    {"pinned": [q for q in sc.pinned if q is not p]}, {"drop_pick": p["recipe_id"]}))
    pinned_ids = list(dict.fromkeys(p["recipe_id"] for p in sc.pinned))
    if len(picks) + len(sc.pinned) > 1:
        out.append((t("Plan without your dish picks", "不带你选的菜来排"), {"must_include": [], "pinned": []},
                    {"drop_picks": picks + [r for r in pinned_ids if r not in picks]}))
    if sc.min_protein_g:
        for cut in (10, 20):
            v = max(0, sc.min_protein_g - cut)
            out.append((t("Lower protein to {v:g} g a day", "把每天蛋白质降到 {v:g} 克", v=v), {"min_protein_g": v}, {"min_protein_g": v}))
    if sc.min_kcal:
        v = max(0, sc.min_kcal - 100)
        out.append((t("Lower the calorie minimum to {v:g}", "把热量下限降到 {v:g}", v=v), {"min_kcal": v}, {"min_kcal": v}))
    if sc.max_kcal:
        v = sc.max_kcal + 150
        out.append((t("Raise the calorie cap to {v:g}", "把热量上限提高到 {v:g}", v=v), {"max_kcal": v}, {"max_kcal": v}))
    if sc.max_trips < len(sc.shop_days):
        out.append((t("Allow one more grocery trip", "多去一次超市"), {"max_trips": sc.max_trips + 1}, {"max_trips": sc.max_trips + 1}))
    for d in days:
        if d not in sc.shop_days:
            ch, pt = {"shop_days": sorted(sc.shop_days + [d])}, {"shop_day": d}
            if sc.max_trips == 0:
                ch["max_trips"] = pt["max_trips"] = 1
            out.append((t("Add {d} as a store day", "{d}也去超市", d=name(d)), ch, pt))
    # A day with little time: turn it into a Cook day (no time limit), so it can batch-cook for the busy days.
    if sc.cook_windows:
        for d in days:
            w = sc.cook_windows[d]
            if all((w.get(m) or 0) >= NO_LIMIT for m in sc.meals):
                continue
            wins = [dict(x) for x in sc.cook_windows]
            wins[d] = {m: NO_LIMIT for m in sc.meals}
            out.append((t("Make {d} a Cook day", "把{d}设成做饭日", d=name(d)),
                        {"cook_windows": wins, "cook_minutes": [sum(x.values()) for x in wins]}, {"cook_day": d}))
    # No time at all for some meals: a floor of cooking time before the main meal every day.
    meals = sorted(sc.meals, key=MEAL_ORDER.get)
    usable = [r.active_minutes for r in allowed(sc, RECIPES) if set(r.meal_types) & set(meals)]
    if usable:
        main = "dinner" if "dinner" in meals else meals[-1]
        for which in ([main], meals) if len(meals) > 1 and sc.cook_windows else ([main],):
            for floor in sorted({min(usable), 30, 45}):
                if sc.cook_windows:
                    wins = [dict(w) for w in sc.cook_windows]
                    for w in wins:
                        for m in which:
                            w[m] = max(int(w.get(m, 0) or 0), floor)
                    if wins == sc.cook_windows:
                        continue
                    mins = [sum(int(x or 0) for x in w.values()) for w in wins]
                    where = t("before {m}", "{m}前", m=W(main)) if which == [main] else t("before each meal", "每顿饭前")
                    out.append((t("Have at least {f} min to cook {w} every day", "每天{w}至少留 {f} 分钟做饭", f=floor, w=where),
                                {"cook_windows": wins, "cook_minutes": mins}, {"cook_windows": wins}))
                else:
                    mins = [max(m, floor) for m in sc.cook_minutes]
                    if mins == list(sc.cook_minutes):
                        continue
                    out.append((t("Have at least {f} min to cook every day", "每天至少留 {f} 分钟做饭", f=floor),
                                {"cook_minutes": mins}, {"cook_minutes": mins}))
    # Cooking time: try the bigger step first; alternatives() swaps in the smaller one when that is enough.
    for d in sorted(days, key=lambda d: sc.cook_minutes[d]):
        if sc.cook_windows:
            for m in sc.cook_options():
                steps = []
                for extra in (30, 15):
                    wins = [dict(w) for w in sc.cook_windows]
                    wins[d][m] = int(wins[d].get(m, 0) or 0) + extra
                    mins = [sum(int(x or 0) for x in w.values()) for w in wins]
                    steps.append((t("Cook {x} more minutes before {m} on {d}", "{d}{m}前多留 {x} 分钟做饭", x=extra, m=W(m), d=name(d)),
                                  {"cook_windows": wins, "cook_minutes": mins}, {"cook_windows": wins}))
                out.append(steps)
        else:
            steps = []
            for extra in (30, 15):
                mins = list(sc.cook_minutes)
                mins[d] += extra
                steps.append((t("Cook {x} more minutes on {d}", "{d}多留 {x} 分钟做饭", x=extra, d=name(d)), {"cook_minutes": mins}, {"cook_minutes": mins}))
            out.append(steps)
    busy = [d for d in days if sc.cook_minutes[d] > 0]
    if len(busy) > 1:  # when no single day is enough, a little more time on every cooking day
        if sc.cook_windows:
            wins = [dict(w) for w in sc.cook_windows]
            for d in busy:
                for m in sc.cook_options():
                    if int(wins[d].get(m, 0) or 0) > 0:
                        wins[d][m] = int(wins[d][m]) + 15
            mins = [sum(int(x or 0) for x in w.values()) for w in wins]
            out.append((t("Cook 15 more minutes before each meal you already cook for", "每个已经安排做饭的时段多留 15 分钟"),
                        {"cook_windows": wins, "cook_minutes": mins}, {"cook_windows": wins}))
        else:
            mins = [m + 30 if m > 0 else m for m in sc.cook_minutes]
            out.append((t("Cook 30 more minutes on each cooking day", "每个做饭日多留 30 分钟"), {"cook_minutes": mins}, {"cook_minutes": mins}))
    if sc.max_leftover_days < 3:  # your own leftover rule; each dish's safe limit still applies
        v = sc.max_leftover_days + 1
        out.append((t("Eat leftovers up to {v} day{s} after cooking", "剩菜可以放到做好后 {v} 天", v=v, s="s" if v != 1 else ""),
                    {"max_leftover_days": v}, {"max_leftover_days": v}))
    out.append((t("Allow one more wasted serving", "多允许浪费 1 份"), {"max_wasted_servings": sc.max_wasted_servings + 1},
                {"max_wasted_servings": sc.max_wasted_servings + 1}))
    if sc.max_servings_per_recipe:
        v = sc.max_servings_per_recipe + 1
        out.append((t("Allow {v} servings of one dish", "同一道菜最多可以吃 {v} 份", v=v), {"max_servings_per_recipe": v}, {"max_servings_per_recipe": v}))
    for tg in sc.exclude_tags:
        out.append((lang.t("Allow {k} dishes again", "重新允许{k}类的菜", k=W(tg)), {"exclude_tags": [x for x in sc.exclude_tags if x != tg]},
                    {"exclude_tags": [x for x in sc.exclude_tags if x != tg]}))
    for pr in sc.exclude_proteins:
        out.append((t("Allow {p} again", "重新允许{p}", p=W(pr)), {"exclude_proteins": [x for x in sc.exclude_proteins if x != pr]},
                    {"exclude_proteins": [x for x in sc.exclude_proteins if x != pr]}))
    return out


def _run(sc: Scenario, changes: dict, nodes: int):
    """(plan if it works else None, the failure reason as text)."""
    try:
        plan = plan_meals(replace(sc, **changes), RECIPES, SHELF, time_limit=3.0, node_limit=nodes)
    except ValueError as e:
        return None, f"error: {e}"
    if plan.status == "ok":
        return plan, ""
    return None, f"{plan.status}: {plan.stats.get('reason')}"


def _try(sc: Scenario, changes: dict, nodes: int):
    return _run(sc, changes, nodes)[0]


def _summary(label, patch, plan):
    return {"label": label, "patch": patch,
            "trips": len(set(plan.shopping.values())), "batches": len(set(plan.meals.values()))}


ONE_PER_KIND = ("shop_day", "cook_minutes", "cook_windows", "min_protein_g")


def alternatives(sc: Scenario, fixes=(), want: int = 3, budget: float = 10.0, nodes: int = 6_000, soft: float = 3.0) -> list:
    """The first few rule changes that make the week solvable (food-safety limits are never relaxed).

    First single changes. If none works, pairs: a change that got the search further (its failure
    reason differs from the week's own) combined with one more change.
    Each try is capped by search nodes, not seconds, so a slow phone finds the same suggestions as a laptop;
    the wall-clock budget is only a safety net.
    """
    found, seen, start = [], set(), time.perf_counter()
    base_reason = _run(sc, {}, nodes)[1]
    items = [f if isinstance(f, list) else [f] for f in fixes] + [item if isinstance(item, list) else [item] for item in _relaxations(sc)]
    progress = []  # single changes that did not work alone but changed why the week fails

    def out_of_time():
        spent = time.perf_counter() - start
        return len(found) >= want or spent > budget or (found and spent > soft)

    for steps in items:
        if out_of_time():
            break  # once something is found, don't keep a slow phone busy for long
        kind = next(iter(steps[0][2]))
        if kind in seen and kind in ONE_PER_KIND:
            continue  # one suggestion of each kind is enough
        label, changes, patch = steps[0]
        plan, reason = _run(sc, changes, nodes)
        if not plan:
            if reason != base_reason and not reason.startswith("error"):
                progress.append(steps[-1] if len(steps) > 1 else steps[0])
            continue
        for s_label, s_changes, s_patch in steps[1:]:  # a smaller step may be enough
            smaller = _try(sc, s_changes, nodes)
            if smaller:
                label, patch, plan = s_label, s_patch, smaller
        seen.add(kind)
        found.append(_summary(label, patch, plan))
    if found:
        return found

    seen_pairs = set()
    for a_label, a_changes, a_patch in progress[:4]:
        a_kind = next(iter(a_patch))
        for steps in items:
            if out_of_time():
                return found
            b_kind = next(iter(steps[0][2]))
            if (a_kind, b_kind) in seen_pairs and b_kind in ONE_PER_KIND:
                continue
            b_label, b_changes, b_patch = steps[0]
            if set(b_changes) & set(a_changes) or set(b_patch) & set(a_patch):
                continue  # both touch the same rule
            plan = _try(sc, {**a_changes, **b_changes}, nodes)
            if not plan:
                continue
            for s_label, s_changes, s_patch in steps[1:]:
                smaller = _try(sc, {**a_changes, **s_changes}, nodes)
                if smaller:
                    b_label, b_patch, plan = s_label, s_patch, smaller
            seen_pairs.add((a_kind, b_kind))
            found.append(_summary(t("{a}, and {b}", "{a}，并且{b}", a=a_label, b=b_label[0].lower() + b_label[1:] if not lang.zh() else b_label),
                                  {**a_patch, **b_patch}, plan))
    return found


def slot_options(request_json: str) -> str:
    """Every dish that can take one meal's place and still give a valid week.

    request: {"scenario": {...}, "day": 0, "meal": "lunch", "current": [{"day", "meal", "id"}, ...]}
    Each choice is tried first with the rest of the current week fixed ("keeps": true), and only if
    that fails with the rest of the week re-planned around it ("keeps": false). Dishes that can't give
    a valid week either way are left out.
    """
    req = json.loads(request_json)
    raw = req["scenario"]
    lang.set(raw.get("lang"))
    use_pool(raw)
    try:
        return _slot_options(req, raw)
    finally:
        reset_pool()


def _slot_options(req: dict, raw: dict) -> str:
    sc = _scenario(raw)
    slot = (int(req["day"]), req["meal"])
    current = {(int(c["day"]), c["meal"]): c["id"] for c in req.get("current", [])}
    base = [p for p in sc.pinned if (p["day"], p["meal"]) != slot]
    taken = {(p["day"], p["meal"]) for p in base}
    keep = base + [{"day": d, "meal": m, "recipe_id": rid} for (d, m), rid in current.items()
                   if (d, m) != slot and (d, m) not in taken]
    csp = MealSelectionCSP(replace(sc, must_include=[], pinned=base), RECIPES, SHELF)
    ids = sorted({v[0] for v in csp.domains.get(slot, [])} - {current.get(slot)},
                 key=lambda r: (lang.dish(RECIPES[r]).lower()))
    t0, budget = time.perf_counter(), float(req.get("budget", 12.0))
    out, skipped = [], 0
    for rid in ids:
        pin = {"day": slot[0], "meal": slot[1], "recipe_id": rid}
        plan = _try(replace(sc, pinned=keep + [pin]), {}, 2_000)
        keeps = plan is not None
        if not keeps:
            if time.perf_counter() - t0 > budget:
                skipped += 1
                continue
            plan = _try(replace(sc, pinned=base + [pin]), {}, 4_000)
        if plan is None:
            continue
        r = RECIPES[rid]
        out.append({"id": rid, "name": lang.dish(r), "minutes": r.active_minutes, "kcal": r.kcal,
                    "protein_g": r.protein_g, "protein": r.protein, "keeps": keeps})
    out.sort(key=lambda o: (not o["keeps"], o["name"].lower()))
    return json.dumps({"day": slot[0], "meal": slot[1], "options": out, "unchecked": skipped,
                       "keep_pins": keep})


def my_recipe(request_json: str) -> str:
    """The My recipes page: {"op": "catalog"} lists known ingredients; {"op": "estimate", "recipe": {...}}
    gives nutrition per serving; {"op": "parse", "text": "..."} reads a pasted recipe into ingredient rows."""
    req = json.loads(request_json)
    lang.set(req.get("lang"))
    op = req.get("op")
    if op == "catalog":
        return json.dumps(myrecipes.catalog(), ensure_ascii=False)
    if op == "parse":
        rows = myrecipes.parse(req.get("text", ""))
        return json.dumps({"rows": rows}, ensure_ascii=False)
    return json.dumps(myrecipes.estimate(req.get("recipe") or {}), ensure_ascii=False)
