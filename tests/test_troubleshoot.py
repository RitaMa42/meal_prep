"""Common weeks with no plan: each must get a clear reason and at least one suggestion that really works.

These are the mistakes and tight spots people hit most: store days after the week starts, no trips,
targets no dish mix can reach, no cooking time, skips that empty the menu, dish picks that clash.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import webapi  # noqa: E402

L,D=[30,0,30,0,45,30,30],[30,30,30,30,45,30,30]
BASE={"name":"t","start_day":"Mon","days":7,"meals":["lunch","dinner"],
 "cook_minutes":[a+b for a,b in zip(L,D)],"cook_windows":[{"lunch":a,"dinner":b} for a,b in zip(L,D)],
 "shop_days":[0,3],"max_trips":2,"min_protein_g":70,"min_kcal":1000,"max_kcal":1600,
 "exclude_tags":["soup"],"max_leftover_days":3,"max_wasted_servings":1,"max_servings_per_recipe":4}
def win(l,d,days=7): return {"cook_windows":[{"lunch":l,"dinner":d}]*days,"cook_minutes":[l+d]*days}
CASES={
 "late_first_store_day":{"shop_days":[2,6],"have_ingredients":["milk"]},
 "no_store_days":{"shop_days":[],"max_trips":0},
 "zero_trips":{"max_trips":0},
 "one_store_day_end":{"shop_days":[6],"max_trips":1,"have_ingredients":["milk"]},
 "protein_too_high":{"min_protein_g":150},
 "kcal_min_above_cap":{"min_kcal":1800,"max_kcal":1500},
 "kcal_cap_low":{"max_kcal":700},
 "no_cook_time":win(0,0),
 "five_minutes":win(5,5),
 "only_turkey":{"exclude_proteins":["chicken","seafood","vegetarian","eggs","beef","pork","tofu"]},
 "skip_staples":{"exclude_ingredients":["rice","eggs","garlic","onion","olive oil","soy sauce"]},
 "breakfast_on":{"meals":["breakfast","lunch","dinner"],"cook_windows":[{"breakfast":10,"lunch":a,"dinner":b} for a,b in zip(L,D)],"cook_minutes":[10+a+b for a,b in zip(L,D)]},
 "no_leftovers":{"max_leftover_days":0},
 "no_waste_one_serving":{"max_wasted_servings":0,"max_servings_per_recipe":1},
 "pin_before_store":{"shop_days":[2],"max_trips":1,"pinned":[{"day":0,"meal":"dinner","recipe_id":"r06"}],"have_ingredients":["milk"]},
 "pin_excluded":{"exclude_proteins":["tofu"],"pinned":[{"day":2,"meal":"dinner","recipe_id":"r06"}]},
 "pin_too_long":{"pinned":[{"day":1,"meal":"dinner","recipe_id":"r01"}],**win(10,10)},
 "pick_excluded":{"exclude_tags":["soup","noodles"],"must_include":["r43"]},
 "many_picks":{"must_include":["r42","r43","r06","r01","r02"]},
 "fridge_only":{"shop_days":[],"max_trips":0,"have_ingredients":["eggs","rice","spinach","firm tofu","chicken thigh"]},
 "three_days_tight":{"days":3,"cook_windows":[{"lunch":0,"dinner":15}]*3,"cook_minutes":[15]*3,"shop_days":[0]},
}

OK = {"skip_staples", "breakfast_on"}  # tricky but still possible
# Tight only because of how many dishes there are: these may start to work as recipes are added.
MAY_SOLVE = {"many_picks", "only_turkey", "no_waste_one_serving", "fridge_only"}
GENERIC = "Each of your rules can be met on its own"


def apply(week: dict, patch: dict) -> dict:
    """What the page does when someone presses "Use this"."""
    week = json.loads(json.dumps(week))
    for k, v in patch.items():
        if k == "drop_pick":
            week["must_include"] = [r for r in week.get("must_include", []) if r != v]
            week["pinned"] = [p for p in week.get("pinned", []) if p["recipe_id"] != v]
        elif k == "drop_picks":
            week["must_include"] = [r for r in week.get("must_include", []) if r not in v]
            week["pinned"] = [p for p in week.get("pinned", []) if p["recipe_id"] not in v]
        elif k == "shop_day":
            week["shop_days"] = sorted(set(week["shop_days"]) | {v})
        elif k == "cook_day":  # the page sets that day to the Cook day preset: no time limit
            wins = [dict(w) for w in week["cook_windows"]]
            wins[v] = {m: 999 for m in week["meals"]}
            week["cook_windows"] = wins
            week["cook_minutes"] = [sum(int(x or 0) for x in w.values()) for w in wins]
        elif k == "cook_windows":
            week["cook_windows"] = v
            week["cook_minutes"] = [sum(int(x or 0) for x in w.values()) for w in v]
        else:
            week[k] = v
    return week


@pytest.mark.parametrize("name", sorted(CASES))
def test_no_plan_explains_and_suggests(name):
    week = {**BASE, **CASES[name]}
    out = json.loads(webapi.make_plan(json.dumps(week)))
    if name in OK:
        assert out["status"] == "ok"
        return
    if name in MAY_SOLVE and out["status"] == "ok":
        return
    assert out["status"] in ("no_solution", "limit")
    assert out["reason"], "always say why"
    assert not any(r.startswith(GENERIC) for r in out["reason"]), out["reason"]
    assert out["alternatives"], f"no suggestion for {name}: {out['reason']}"
    for alt in out["alternatives"]:
        fixed = json.loads(webapi.make_plan(json.dumps(apply(week, alt["patch"]))))
        assert fixed["status"] == "ok", (name, alt["label"])
