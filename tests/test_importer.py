"""The recipe importer, offline: made-up responses in each site's documented shape."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools", "recipe_import"))
import importer  # noqa: E402
import merge  # noqa: E402
from nutrition import Nutrition, to_grams  # noqa: E402

MEAL = {"idMeal": "1", "strMeal": "Garlic Chicken Thighs", "strCategory": "Chicken", "strArea": "Chinese",
        "strTags": "Dinner", "strInstructions": "Brown the chicken. Add garlic and soy sauce. Simmer 20 minutes.",
        "strIngredient1": "Chicken Thighs", "strMeasure1": "1 lb", "strIngredient2": "Garlic",
        "strMeasure2": "4 cloves", "strIngredient3": "Soy Sauce", "strMeasure3": "3 tbs",
        "strIngredient4": "Rice", "strMeasure4": "1 1/2 cups", "strIngredient5": "Black Pepper",
        "strMeasure5": "to taste", "strIngredient6": "", "strMeasure6": ""}


def fake_fetch(url):
    if "filter.php" in url:
        return {"meals": [{"idMeal": "1", "strMeal": "Garlic Chicken Thighs"}]}
    if "lookup.php" in url:
        return {"meals": [MEAL]}
    raise AssertionError(url)


def test_units():
    assert to_grams("1 lb", "chicken thighs")[0] == 453.6
    assert to_grams("½ cup", "rice")[0] == 92.5
    assert to_grams("2", "onions")[0] == 300
    assert to_grams("to taste", "salt")[0] == 0
    assert to_grams("a splash", "mystery sauce")[0] is None


def test_themealdb_to_planner_recipe():
    [c] = importer.themealdb(["Chicken"], [], 5, fetch=fake_fetch)
    out = importer.to_recipe(c, Nutrition(online=False))
    r = out["recipe"]
    assert r["protein"] == "chicken" and r["cuisine"] == "chinese" and "rice" in r["tags"]
    assert r["meal_types"] == ["lunch", "dinner"]
    cats = {i["item"]: i["category"] for i in r["ingredients"]}
    assert cats["chicken thighs"] == "poultry_raw" and cats["soy sauce"] == "pantry" and cats["rice"] == "pantry"
    assert "black pepper" not in cats  # seasoning to taste: nothing to buy
    n = r["nutrition_per_serving"]
    assert 400 < n["kcal"] < 900 and n["protein_g"] > 20
    assert any("servings guessed" in f for f in out["flags"])


def test_spoonacular_and_edamam_shapes():
    s = importer.from_spoonacular({"id": 7, "title": "Beef Bowl", "servings": 2, "readyInMinutes": 30,
                                   "cuisines": ["Korean"], "dishTypes": ["main course"],
                                   "nutrition": {"nutrients": [{"name": "Calories", "amount": 610},
                                                               {"name": "Protein", "amount": 38}]},
                                   "extendedIngredients": [{"nameClean": "beef sirloin",
                                                            "measures": {"metric": {"amount": 300, "unitShort": "g"}}}]})
    r = importer.to_recipe(s, Nutrition(online=False))["recipe"]
    assert r["nutrition_per_serving"]["kcal"] == 610 and r["protein"] == "beef" and r["active_minutes"] == 18
    e = importer.from_edamam({"label": "Lentil Curry", "yield": 4, "cuisineType": ["indian"], "mealType": ["lunch/dinner"],
                              "totalNutrients": {"ENERC_KCAL": {"quantity": 2000}, "PROCNT": {"quantity": 80}},
                              "ingredients": [{"food": "lentils", "weight": 400}, {"food": "onion", "weight": 150}]})
    r = importer.to_recipe(e, Nutrition(online=False))["recipe"]
    assert r["nutrition_per_serving"]["kcal"] == 500 and "curry" in r["tags"] and r["leftover_days"] == 4


def test_merge_adds_kept_candidates(tmp_path):
    recipes = tmp_path / "recipes.json"
    recipes.write_text(json.dumps({"note": "", "recipes": [{"id": "r01", "name": "Old"}]}))
    [c] = importer.themealdb(["Chicken"], [], 5, fetch=fake_fetch)
    cand = importer.to_recipe(c, Nutrition(online=False))
    cand["id"] = "c001"
    cands = tmp_path / "c.json"
    cands.write_text(json.dumps({"candidates": [cand]}))
    added = merge.merge(["c001"], recipes, cands)
    assert added[0]["id"] == "r02" and json.loads(recipes.read_text())["recipes"][1]["name"] == "Garlic Chicken Thighs"
