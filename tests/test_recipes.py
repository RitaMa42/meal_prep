"""Every recipe lists real, buyable ingredients, and every one of them reaches the shopping list."""
import glob
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import webapi  # noqa: E402
from mealprep.models import Scenario  # noqa: E402

RECIPES, SHELF = webapi.RECIPES, webapi.SHELF
NAMES = {r.name.lower() for r in RECIPES.values()}
PROTEIN_WORDS = {"chicken": ["chicken"], "beef": ["beef", "steak"], "pork": ["pork"], "lamb": ["lamb"],
                 "turkey": ["turkey"], "tofu": ["tofu"], "eggs": ["egg"],
                 "seafood": ["shrimp", "salmon", "cod", "tuna", "fish", "prawn"]}


@pytest.mark.parametrize("rid", sorted(RECIPES))
def test_recipe_has_buyable_ingredients(rid):
    r = RECIPES[rid]
    assert r.ingredients, f"{r.name} has no ingredients"
    for i in r.ingredients:
        assert i.item.strip() and i.item.lower() not in NAMES, f"{r.name}: '{i.item}' is a dish, not an ingredient"
        assert i.qty_per_serving > 0, f"{r.name}: no amount for {i.item}"
        assert i.unit in ("g", "ml", "pcs"), f"{r.name}: unit {i.unit}"
        assert i.category in SHELF, f"{r.name}: unknown category {i.category}"
    words = PROTEIN_WORDS.get(r.protein)
    if words:
        assert any(w in i.item.lower() for i in r.ingredients for w in words), \
            f"{r.name} is a {r.protein} dish but lists no {r.protein} ingredient"
    if r.protein != "vegetarian":
        assert any(SHELF.get(i.category) is not None for i in r.ingredients), f"{r.name}: nothing to buy fresh"


def _plans():
    for path in sorted(glob.glob(os.path.join(os.path.dirname(__file__), "..", "scenarios", "*.json"))):
        raw = json.load(open(path))
        out = json.loads(webapi.make_plan(json.dumps(raw)))
        if out["status"] == "ok":
            yield os.path.basename(path), raw, out


def test_every_ingredient_reaches_the_shopping_list():
    seen = 0
    for name, raw, out in _plans():
        listed = {i["item"] for g in out["shopping"] for i in g["items"]}
        day_items = " | ".join(x for d in out["days"] for x in d["shop"] + d.get("check", []))
        for d in out["days"]:
            for c in d["cook"]:
                for ing in RECIPES[c["id"]].ingredients:
                    assert ing.item in listed, f"{name}: {ing.item} for {c['name']} missing from the shopping list"
                    if ing.item.lower() not in {h.lower() for h in raw.get("have_ingredients", [])}:
                        assert ing.item in day_items, f"{name}: {ing.item} for {c['name']} not on any Shop day"
        trips = [g for g in out["shopping"] if g["kind"] == "trip"]
        for g in trips:  # each trip's items show on that day's card, as ingredients with amounts
            day = next(d for d in out["days"] if d["name"] == g["title"])
            assert len(day["shop"]) == len(g["items"]) and all(any(ch.isdigit() for ch in x) for x in day["shop"])
        seen += 1
    assert seen >= 10
