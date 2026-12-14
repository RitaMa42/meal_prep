"""Grams and nutrition for recipe ingredients.

Free recipe sites give ingredients as text ("2 tbsp soy sauce", "1 lb chicken thighs") and often no
nutrition. This module turns a line into grams and looks up kcal, protein, carbs and fat per 100 g:
first in a small built-in table of common foods (approximate USDA FoodData Central values), then,
if a key is available, in FoodData Central itself. Lookups are cached in a JSON file so repeated
imports don't spend the API quota.
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from fractions import Fraction
from pathlib import Path

# kcal, protein g, carbs g, fat g per 100 g (raw unless noted). Approximate USDA values.
TABLE = {
    "chicken breast": (120, 22.5, 0, 2.6), "chicken thigh": (177, 19.7, 0, 10.9), "chicken": (190, 19, 0, 12),
    "chicken wing": (191, 17.5, 0, 12.9), "chicken leg": (184, 18, 0, 12), "shallot": (72, 2.5, 17, 0.1),
    "raisins": (299, 3.1, 79, 0.5), "couscous": (376, 12.8, 77, 0.6), "macaroni": (371, 13, 75, 1.5),
    "fettuccine": (371, 13, 75, 1.5), "linguine": (371, 13, 75, 1.5), "mirin": (240, 0.2, 43, 0),
    "squid": (92, 15.6, 3.1, 1.4), "maple syrup": (260, 0, 67, 0.1), "starch": (381, 0.3, 91, 0.1),
    "chorizo": (455, 24, 1.9, 38), "halloumi": (321, 21, 2.2, 25), "freekeh": (325, 13, 72, 2.5), "sweetcorn": (86, 3.3, 19, 1.4), "red onion": (40, 1.1, 9.3, 0.1), "chicken drumstick": (161, 19.3, 0, 8.7), "ground chicken": (143, 17.4, 0, 8.1),
    "turkey": (148, 19.7, 0, 7.7), "ground turkey": (148, 19.7, 0, 7.7),
    "beef": (217, 26, 0, 12), "ground beef": (254, 17.2, 0, 20), "minced beef": (254, 17.2, 0, 20),
    "steak": (217, 26, 0, 12), "beef brisket": (251, 18, 0, 20), "beef shank": (201, 21, 0, 12.5),
    "pork": (242, 21, 0, 17), "ground pork": (263, 16.9, 0, 21.2), "minced pork": (263, 16.9, 0, 21.2),
    "pork belly": (518, 9.3, 0, 53), "pork chop": (172, 21, 0, 9.4), "pork shoulder": (236, 17, 0, 18),
    "bacon": (417, 13, 1.4, 40), "sausage": (301, 12, 2, 27), "ham": (145, 21, 1.5, 6),
    "lamb": (282, 16.6, 0, 23.4), "minced lamb": (282, 16.6, 0, 23.4),
    "salmon": (208, 20, 0, 13), "cod": (82, 18, 0, 0.7), "white fish": (90, 19, 0, 1.2), "tuna": (116, 25.5, 0, 0.8),
    "shrimp": (85, 20, 0, 0.5), "prawn": (85, 20, 0, 0.5), "fish": (100, 19, 0, 2.5),
    "egg": (143, 12.6, 0.7, 9.5), "tofu": (144, 15.8, 2.8, 8.7),
    "milk": (61, 3.2, 4.8, 3.3), "butter": (717, 0.9, 0.1, 81), "cream": (340, 2.8, 2.7, 36),
    "greek yogurt": (97, 9, 3.9, 5), "yogurt": (61, 3.5, 4.7, 3.3), "cheddar": (403, 23, 3.1, 33),
    "parmesan": (431, 38, 4.1, 29), "mozzarella": (280, 28, 3.1, 17), "feta": (264, 14, 4.1, 21), "cheese": (380, 24, 3, 31),
    "rice": (365, 7.1, 80, 0.7), "basmati rice": (365, 7.1, 80, 0.7), "pasta": (371, 13, 75, 1.5),
    "spaghetti": (371, 13, 75, 1.5), "noodles": (384, 14, 71, 4.4), "egg noodles": (384, 14, 71, 4.4),
    "flour": (364, 10, 76, 1), "bread": (265, 9, 49, 3.2), "tortilla": (306, 8, 50, 8), "potato": (77, 2, 17, 0.1),
    "sweet potato": (86, 1.6, 20, 0.1), "oats": (389, 16.9, 66, 6.9), "quinoa": (368, 14, 64, 6),
    "lentils": (352, 24.6, 63, 1.1), "chickpeas": (139, 7, 22, 2.6), "beans": (127, 8.7, 22.8, 0.5),
    "kidney beans": (127, 8.7, 22.8, 0.5), "black beans": (132, 8.9, 23.7, 0.5),
    "onion": (40, 1.1, 9.3, 0.1), "garlic": (149, 6.4, 33, 0.5), "ginger": (80, 1.8, 18, 0.8),
    "tomato": (18, 0.9, 3.9, 0.2), "chopped tomatoes": (32, 1.6, 7, 0.3), "tomato puree": (38, 1.7, 9, 0.2),
    "tomato paste": (82, 4.3, 19, 0.5), "carrot": (41, 0.9, 9.6, 0.2), "celery": (16, 0.7, 3, 0.2),
    "bell pepper": (26, 1, 6, 0.3), "pepper": (26, 1, 6, 0.3), "chilli": (40, 1.9, 8.8, 0.4),
    "broccoli": (34, 2.8, 6.6, 0.4), "spinach": (23, 2.9, 3.6, 0.4), "cabbage": (25, 1.3, 5.8, 0.1),
    "mushroom": (22, 3.1, 3.3, 0.3), "zucchini": (17, 1.2, 3.1, 0.3), "courgette": (17, 1.2, 3.1, 0.3),
    "eggplant": (25, 1, 5.9, 0.2), "aubergine": (25, 1, 5.9, 0.2), "peas": (81, 5.4, 14.5, 0.4),
    "green beans": (31, 1.8, 7, 0.2), "corn": (86, 3.3, 19, 1.4), "cucumber": (15, 0.7, 3.6, 0.1),
    "lettuce": (15, 1.4, 2.9, 0.2), "leek": (61, 1.5, 14, 0.3), "spring onion": (32, 1.8, 7.3, 0.2),
    "scallion": (32, 1.8, 7.3, 0.2), "lemon": (29, 1.1, 9.3, 0.3), "lime": (30, 0.7, 10.5, 0.2),
    "avocado": (160, 2, 8.5, 14.7), "banana": (89, 1.1, 23, 0.3), "apple": (52, 0.3, 14, 0.2),
    "coconut milk": (230, 2.3, 6, 24), "olive oil": (884, 0, 0, 100), "oil": (884, 0, 0, 100),
    "vegetable oil": (884, 0, 0, 100), "sesame oil": (884, 0, 0, 100), "sugar": (387, 0, 100, 0),
    "brown sugar": (380, 0.1, 98, 0), "honey": (304, 0.3, 82, 0), "soy sauce": (53, 8, 4.9, 0.6),
    "oyster sauce": (51, 1.4, 11, 0.3), "fish sauce": (35, 5, 3.6, 0), "vinegar": (18, 0, 0.04, 0),
    "stock": (5, 0.5, 0.4, 0.2), "chicken stock": (5, 0.5, 0.4, 0.2), "beef stock": (5, 0.5, 0.4, 0.2),
    "peanuts": (567, 25.8, 16, 49), "peanut butter": (588, 25, 20, 50), "cashews": (553, 18, 30, 44),
    "almonds": (579, 21, 22, 50), "mayonnaise": (680, 1, 0.6, 75), "ketchup": (101, 1, 27, 0.1),
    "salsa": (36, 1.5, 7, 0.2), "curry paste": (120, 2, 10, 8), "curry powder": (325, 14, 56, 14),
    "breadcrumbs": (395, 13, 72, 5.3), "coconut": (354, 3.3, 15, 33),
}
# Seasonings that add almost nothing per serving.
NEGLIGIBLE = ("salt", "black pepper", "pepper flakes", "paprika", "cumin", "coriander", "turmeric", "oregano",
              "thyme", "basil", "parsley", "cilantro", "bay leaf", "bay leaves", "cinnamon", "chilli powder",
              "chili powder", "garam masala", "five spice", "star anise", "water", "nutmeg", "rosemary",
              "mint", "dill", "sage", "cayenne", "mustard seeds", "cardamom", "cloves", "allspice")

UNIT_G = {"g": 1, "gram": 1, "grams": 1, "kg": 1000, "oz": 28.35, "ounce": 28.35, "ounces": 28.35,
          "lb": 453.6, "lbs": 453.6, "pound": 453.6, "pounds": 453.6,
          "ml": 1, "l": 1000, "litre": 1000, "liter": 1000, "cup": 240, "cups": 240,
          "tbsp": 15, "tbs": 15, "tblsp": 15, "tablespoon": 15, "tablespoons": 15,
          "tsp": 5, "teaspoon": 5, "teaspoons": 5, "pinch": 0.5, "dash": 0.5, "handful": 30, "bunch": 60,
          "clove": 5, "cloves": 5, "knob": 15, "leaves": 10, "leaf": 10, "can": 400, "tin": 400, "slice": 30, "slices": 30, "stick": 113}
# Grams per cup where the food is far from water.
CUP_G = {"rice": 185, "flour": 125, "sugar": 200, "oats": 90, "quinoa": 170, "lentils": 190, "peas": 145,
         "cheese": 110, "parmesan": 100, "breadcrumbs": 110, "spinach": 30, "lettuce": 50, "peanuts": 145, "raisins": 145, "sweetcorn": 165}
# Grams for one whole item ("2 onions").
PIECE_G = {"egg": 50, "onion": 150, "garlic": 5, "potato": 200, "sweet potato": 200, "carrot": 60,
           "tomato": 120, "bell pepper": 150, "pepper": 150, "chilli": 15, "lemon": 60, "lime": 45,
           "chicken breast": 200, "chicken thigh": 110, "chicken drumstick": 120, "chicken wing": 90,
           "zucchini": 200, "courgette": 200, "red onion": 150, "eggplant": 300, "aubergine": 300, "avocado": 150,
           "banana": 120, "apple": 180, "tortilla": 45, "spring onion": 15, "scallion": 15, "leek": 90,
           "celery": 40, "cucumber": 300, "salmon": 150, "cod": 150, "pork chop": 180, "shallot": 30,
           "chicken": 250, "chicken leg": 250, "mushroom": 20, "cabbage": 900, "corn": 150, "egg noodles": 75,
           "bread": 40, "bacon": 25, "shrimp": 15, "prawn": 15, "lamb": 100, "fish": 150, "white fish": 150,
           "lettuce": 300, "sausage": 70, "pork": 150, "steak": 200}

FRACTION = re.compile(r"(\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)")
VULGAR = {"½": "1/2", "¼": "1/4", "¾": "3/4", "⅓": "1/3", "⅔": "2/3", "⅛": "1/8"}


def match_food(name: str) -> str | None:
    """The longest table key contained in the ingredient name ("boneless chicken thighs" -> chicken thigh)."""
    n = name.lower().replace("chillies", "chilli").replace("chilies", "chilli")
    n = re.sub(r"(es|s)\b", "", n) + " " + n
    best = None
    for key in TABLE:
        if re.search(rf"\b{re.escape(key)}", n) and (best is None or len(key) > len(best)):
            best = key
    spice = max((x for x in NEGLIGIBLE if re.search(rf"\b{re.escape(x)}\b", n)), key=len, default=None)
    if best and spice and len(spice) >= len(best) and best in spice:
        return None  # "black pepper" is a seasoning, not a bell pepper
    if best and re.search(r"\b(powder|flakes|seeds|extract|essence)\b", n) and best not in ("curry powder",):
        return None  # "garlic powder", "chilli flakes": a pinch, not the vegetable
    return best


def is_negligible(name: str) -> bool:
    n = name.lower()
    if re.search(r"\b(powder|flakes|seeds|extract|essence)\b", n) and "curry powder" not in n:
        return True
    return any(re.search(rf"\b{re.escape(x)}\b", n) for x in NEGLIGIBLE) and not match_food(n)


def to_grams(measure: str, name: str) -> tuple[float | None, str]:
    """('1 1/2 cups', 'rice') -> (277.5, ''). Returns (None, why) when it can't tell."""
    m = (measure or "").strip().lower()
    for k, v in VULGAR.items():
        m = m.replace(k, " " + v)
    if not m or m in ("to taste", "as required", "garnish", "to serve", "for frying", "dusting"):
        return (0.0 if is_negligible(name) or m else None), ("" if m else "no amount given")
    num = FRACTION.search(m)
    qty = float(sum(Fraction(p) for p in num.group(1).split())) if num else 1.0
    rest = (m[num.end():] if num else m).strip()
    unit = re.match(r"[a-z]+", rest)
    unit = unit.group(0) if unit else ""
    food = match_food(name)
    if unit in ("cup", "cups") and food:
        per = next((g for k, g in CUP_G.items() if k in food), 240)
        return qty * per, ""
    if unit in UNIT_G:
        return qty * UNIT_G[unit], ""
    describing = unit in ("large", "medium", "small", "whole", "", "chopped", "sliced", "diced", "finely",
                          "minced", "grated", "crushed", "halved", "quartered", "skinless", "boneless", "fresh",
                          "red", "green", "yellow", "piece", "pieces", "x", "thinly", "roughly", "peeled")
    if unit in ("fillet", "fillets", "strip", "strips", "head", "heads", "chops", "chop", "rashers", "rasher",
                "breasts", "breast", "thighs", "legs", "beaten", "skinned", "ancho") and food:
        describing = True
    if describing and food:
        if food == "chicken" and unit == "whole":
            return qty * 1500, ""
        size = {"large": 1.3, "small": 0.7}.get(unit, 1)
        piece = next((g for k, g in sorted(PIECE_G.items(), key=lambda kv: -len(kv[0])) if k in food), None)
        if piece:
            return qty * piece * size, ""
    if is_negligible(name):
        return 0.0, ""
    return None, f"can't read the amount '{measure}'"


class Nutrition:
    """Per-100 g lookups: built-in table first, then USDA FoodData Central (cached)."""

    def __init__(self, cache_path: str | Path | None = None, api_key: str | None = None, online: bool = True):
        self.cache_path = Path(cache_path) if cache_path else None
        self.cache = json.loads(self.cache_path.read_text()) if self.cache_path and self.cache_path.exists() else {}
        self.api_key = api_key if api_key is not None else os.environ.get("FDC_API_KEY", "")
        self.online = online and bool(self.api_key)
        self.calls = 0

    def per_100g(self, name: str) -> tuple[tuple | None, str]:
        food = match_food(name)
        if food:
            return TABLE[food], "table"
        key = name.lower().strip()
        if key in self.cache:
            v = self.cache[key]
            return (tuple(v) if v else None), "usda"
        if not self.online:
            return None, "missing"
        v = self._usda(key)
        self.cache[key] = list(v) if v else None
        return v, "usda" if v else "missing"

    def _usda(self, query: str):
        url = "https://api.nal.usda.gov/fdc/v1/foods/search?" + urllib.parse.urlencode(
            {"api_key": self.api_key, "query": query, "dataType": "Foundation,SR Legacy", "pageSize": 1})
        try:
            self.calls += 1
            with urllib.request.urlopen(url, timeout=20) as r:
                foods = json.load(r).get("foods") or []
        except Exception:
            return None
        return usda_values(foods[0]) if foods else None

    def save(self):
        if self.cache_path:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(self.cache, indent=1, sort_keys=True) + "\n")


def usda_values(food: dict):
    """kcal, protein, carbs, fat per 100 g from one FoodData Central search result."""
    by = {}
    for n in food.get("foodNutrients", []):
        num = str(n.get("nutrientNumber", ""))
        if num in ("208", "203", "205", "204") and num not in by:
            by[num] = float(n.get("value") or 0)
    if "208" not in by:
        return None
    return (by["208"], by.get("203", 0.0), by.get("205", 0.0), by.get("204", 0.0))
