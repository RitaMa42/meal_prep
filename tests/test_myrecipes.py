"""Your own recipes: nutrition estimates, reading a pasted recipe, and planning with them."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import lang  # noqa: E402
import myrecipes as M  # noqa: E402
import webapi  # noqa: E402

PORK = {"id": "m_pork", "name": "Red-braised pork", "meals": ["lunch", "dinner"], "minutes": 25, "makes": 4, "keeps": 3,
        "cuisine": "chinese", "protein": "auto",
        "ingredients": [{"item": "pork belly", "qty": 500, "unit": "g"}, {"item": "soy sauce", "qty": 2, "unit": "tbsp"},
                        {"item": "eggs", "qty": 4, "unit": "pcs"}, {"item": "rice", "qty": 300, "unit": "g"}]}
BOWL = {"id": "m_bowl", "name": "Chicken rice bowl", "meals": ["lunch", "dinner"], "minutes": 25, "makes": 2, "keeps": 2,
        "ingredients": [{"item": "chicken thigh", "qty": 300, "unit": "g"}, {"item": "rice", "qty": 160, "unit": "g"},
                        {"item": "broccoli", "qty": 200, "unit": "g"}]}
EGGS = {"id": "m_eggs", "name": "Tomato egg noodles", "meals": ["lunch", "dinner"], "minutes": 15, "makes": 2, "keeps": 1,
        "ingredients": [{"item": "eggs", "qty": 4, "unit": "pcs"}, {"item": "tomato", "qty": 2, "unit": "pcs"},
                        {"item": "egg noodles", "qty": 150, "unit": "g"}]}
WEEK = {"name": "t", "start_day": "Mon", "days": 4, "meals": ["lunch", "dinner"], "cook_minutes": [60] * 4,
        "cook_windows": [{"lunch": 30, "dinner": 30}] * 4, "shop_days": [0, 2], "max_trips": 2, "min_protein_g": 30,
        "min_kcal": 500, "max_kcal": 2200, "max_leftover_days": 3, "max_wasted_servings": 4}


def test_every_ingredient_has_a_category_nutrition_and_chinese_name():
    zh = json.load(open(os.path.join(os.path.dirname(__file__), "..", "web", "zh.json")))["item"]
    for item, k in M.ING.items():
        assert k["unit"] in ("g", "ml", "pcs") and len(k["n"]) == 4, item
        assert k["cat"] in webapi.SHELF, item
        assert item in zh, item


def test_estimate_per_serving_adds_up():
    e = M.estimate(PORK)
    # pork belly 500 g (518 kcal/100 g), soy 30 ml, 4 eggs, 300 g rice; per serving of 4
    assert 900 < e["kcal"] < 1050 and 20 < e["protein_g"] < 30
    assert e["protein"] == "pork" and not e["unknown"]
    own = {**BOWL, "ingredients": BOWL["ingredients"] + [{"item": "my chilli oil", "qty": 1, "unit": "tbsp"}]}
    assert M.estimate(own)["unknown"] == ["my chilli oil"]
    counted = {**BOWL, "ingredients": BOWL["ingredients"] + [{"item": "my chilli oil", "qty": 1, "unit": "tbsp", "n": [800, 0, 0, 90]}]}
    assert M.estimate(counted)["kcal"] - M.estimate(BOWL)["kcal"] == 60  # 15 g at 800 kcal/100 g over 2 servings


def test_saved_recipe_becomes_a_planner_recipe_per_serving():
    r = M.to_recipe(PORK)
    by = {i.item: i for i in r.ingredients}
    assert by["pork belly"].qty_per_serving == 125 and by["pork belly"].category == "pork_raw"
    assert by["soy sauce"].qty_per_serving == 7.5 and by["soy sauce"].unit == "ml"
    assert by["eggs"].qty_per_serving == 1 and r.leftover_days == 3 and r.max_servings == 4


def test_reading_a_pasted_recipe_in_english_and_chinese():
    rows = {r["line"]: r for r in M.parse("Ingredients:\n- 500 g pork belly\n2 tbsp soy sauce\n1 lb boneless chicken thighs, diced\n"
                                           "2 large eggs\n1 can coconut milk\nmy secret chilli oil 1 tbsp\n鸡胸肉 200克\n鸡蛋两个\n半斤五花肉\n姜 3片")}
    got = {k: (r["item"], r["qty"], r["unit"]) for k, r in rows.items()}
    assert got["- 500 g pork belly"] == ("pork belly", 500, "g")
    assert got["2 tbsp soy sauce"] == ("soy sauce", 2, "tbsp")
    assert got["1 lb boneless chicken thighs, diced"] == ("chicken thigh", 1, "lb")
    assert got["2 large eggs"] == ("eggs", 2, "pcs")
    assert got["1 can coconut milk"] == ("coconut milk", 400, "ml")
    assert got["my secret chilli oil 1 tbsp"][0] == "my secret chilli oil" and not rows["my secret chilli oil 1 tbsp"]["known"]
    assert got["鸡胸肉 200克"] == ("chicken breast", 200, "g")
    assert got["鸡蛋两个"] == ("eggs", 2, "pcs")
    assert got["半斤五花肉"] == ("pork belly", 250, "g")
    assert got["姜 3片"] == ("ginger", 15, "g")
    assert "Ingredients:" not in rows


def _plan(**kw):
    return json.loads(webapi.make_plan(json.dumps({**WEEK, "mine": [PORK, BOWL, EGGS], **kw})))


def test_plan_with_only_my_recipes():
    out = _plan(pool="mine")
    assert out["status"] == "ok" and not out["check"]["violations"]
    assert {e["id"] for d in out["days"] for e in d["eat"]} <= {"m_pork", "m_bowl", "m_eggs"}
    assert len(webapi.RECIPES) == len(webapi.SITE_RECIPES)  # the pool is put back after each request


def test_plan_with_site_recipes_ignores_mine_and_both_can_mix():
    site = _plan(pool="site", must_include=["m_pork"])
    assert site["status"] == "ok"
    assert not any(e["id"].startswith("m_") for d in site["days"] for e in d["eat"])
    both = _plan(pool="both", must_include=["m_pork"])
    assert both["status"] == "ok" and any(e["id"] == "m_pork" for d in both["days"] for e in d["eat"])


def test_an_empty_book_says_so():
    lang.set("en")
    out = json.loads(webapi.make_plan(json.dumps({**WEEK, "pool": "mine", "mine": []})))
    assert out["status"] == "error" and "My recipes" in out["reason"][0]


def test_page_api_estimates_and_parses():
    e = json.loads(webapi.my_recipe(json.dumps({"op": "estimate", "recipe": PORK})))
    assert e["kcal"] > 0
    rows = json.loads(webapi.my_recipe(json.dumps({"op": "parse", "text": "3 eggs\n2 tomatoes"})))["rows"]
    assert [r["item"] for r in rows] == ["eggs", "tomato"]
