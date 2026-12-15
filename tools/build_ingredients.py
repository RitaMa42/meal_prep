"""Build mealprep/data/ingredients.json: every ingredient the site knows, with its fridge category,
recipe unit and approximate nutrition, so people can build their own recipes and see an estimate.

Sources: the items used in recipes.json (category, unit), the fridge's meat cuts, a few common extras,
and approximate USDA values per 100 g from tools/recipe_import/nutrition.py (TABLE), with fixes below
where a name match would be wrong. Run again after adding recipes:  python3 tools/build_ingredients.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "recipe_import"))
import nutrition as N  # noqa: E402

# kcal, protein, carbs, fat per 100 g where the table has no entry or a name match would be wrong
FIX = {
    "teriyaki sauce": (89, 5.9, 15.6, 0), "doubanjiang": (150, 7, 15, 7), "gochujang": (210, 4.5, 45, 1.5),
    "frozen mixed vegetables": (65, 3, 13, 0.5), "berries": (57, 0.7, 14, 0.3), "granola": (471, 10, 64, 20),
    "stir-fry sauce": (100, 2, 20, 1), "edamame (frozen)": (121, 11.9, 8.9, 5.2), "bok choy": (13, 1.5, 2.2, 0.2),
    "pesto (jar)": (420, 5, 6, 42), "romaine": (17, 1.2, 3.3, 0.3), "croutons": (407, 12, 74, 6.6),
    "caesar dressing": (540, 2, 3.5, 58), "miso paste": (198, 12, 26, 6), "marinara sauce": (50, 1.4, 8, 1.5),
    "hummus": (166, 7.9, 14, 9.6), "sesame sauce": (590, 17, 21, 50), "choy sum": (20, 2, 3, 0.3),
    "lotus root": (74, 2.6, 17, 0.1), "dried chili": (0, 0, 0, 0), "curry roux": (510, 6, 45, 34),
    "cola": (42, 0, 10.6, 0), "black tea": (0, 0, 0, 0), "shawarma spice": (0, 0, 0, 0), "sake": (134, 0.5, 5, 0),
    "bean sprouts": (30, 3, 6, 0.2), "dry sherry": (140, 0.2, 8, 0), "sesame seed": (573, 17.7, 23, 50),
    "cayenne pepper": (0, 0, 0, 0), "sichuan peppercorn": (0, 0, 0, 0), "whole black peppercorns": (0, 0, 0, 0),
    "banana leaves": (0, 0, 0, 0), "lemongrass": (0, 0, 0, 0), "lime leaves": (0, 0, 0, 0),
    "ginger cordial": (200, 0, 50, 0), "sweet chilli sauce": (230, 0.5, 55, 0.5), "pasta sauce (jar)": (50, 1.4, 8, 1.5),
    "cornstarch": (381, 0.3, 91, 0.1), "chicken broth": (5, 0.5, 0.4, 0.2), "coconut oil": (884, 0, 0, 100),
    "frozen pork dumplings": (220, 9, 24, 9), "century eggs": (149, 13.7, 1.1, 10),
    "sliced fatty beef rolls (frozen)": (280, 17, 0, 23), "chia seeds": (486, 17, 42, 31),
    # fridge cuts
    "ribeye": (291, 24, 0, 21), "tenderloin": (218, 26, 0, 12), "strip steak": (224, 23, 0, 14),
    "skirt steak": (228, 24, 0, 14), "chuck": (215, 19, 0, 15), "short ribs": (388, 15, 0, 36),
    "oxtail": (262, 30, 0, 14), "stewing beef": (190, 21, 0, 11), "pork butt": (250, 17, 0, 20),
    "pork belly": (518, 9.3, 0, 53), "pork loin": (172, 21, 0, 9), "pork tenderloin": (120, 21, 0, 3.5),
    "lamb leg": (230, 18, 0, 17), "lamb shoulder": (264, 17, 0, 21), "lamb chops": (282, 17, 0, 23),
    "rack of lamb": (300, 16, 0, 26), "lamb shank": (200, 19, 0, 13), "ground lamb": (282, 16.6, 0, 23.4),
    "yellow bean paste": (150, 12, 15, 5),
    "whole chicken": (215, 18.6, 0, 15), "chicken tenders": (120, 22.5, 0, 2.6), "turkey breast": (114, 23.7, 0, 1.5),
}
# grams in one piece, for items counted in pieces (and to let "2 tomatoes" work for items weighed in grams)
EACH = {"eggs": 50, "century eggs": 60, "lemon": 60, "lime": 45, "tortilla": 45, "bread": 35, "banana": 120,
        "pita bread": 60, "bell pepper": 150, "green pepper": 150, "zucchini": 200, "potato": 200,
        # so a recipe can say "1 broccoli", "2 bok choy", "a bunch of cilantro", "1 steak", "a block of tofu"
        "bok choy": 100, "broccoli": 300, "cabbage": 900, "lettuce": 300, "romaine": 300, "chinese broccoli": 250,
        "choy sum": 250, "spinach": 250, "lotus root": 300, "firm tofu": 400, "ginger": 30, "cilantro": 30,
        "parsley": 30, "basil": 20, "mint": 20, "thai basil": 20, "ribeye": 300, "tenderloin": 200,
        "turkey breast": 500, "squid": 150, "pork chop": 180, "sirloin steak": 250, "strip steak": 280}
# common foods no recipe uses yet: (category, unit)
EXTRA = {
    "shallot": ("seasoning", "g"), "red onion": ("seasoning", "g"), "couscous": ("pantry", "g"),
    "macaroni": ("pantry", "g"), "mirin": ("pantry", "ml"), "squid": ("fish_raw", "g"), "maple syrup": ("pantry", "ml"),
    "chorizo": ("refrigerated", "g"), "halloumi": ("cheese", "g"), "bacon": ("refrigerated", "g"),
    "sausage": ("refrigerated", "g"), "ham": ("refrigerated", "g"), "shrimp": ("fish_raw", "g"),
    "white fish": ("fish_raw", "g"), "tuna": ("fish_raw", "g"), "yogurt": ("dairy", "g"), "mozzarella": ("cheese", "g"),
    "basmati rice": ("pantry", "g"), "avocado": ("vegetables", "g"), "apple": ("fruit", "g"),
    "almonds": ("pantry", "g"), "cashews": ("pantry", "g"), "ketchup": ("pantry", "g"), "sesame oil": ("pantry", "ml"),
    "yellow bean paste": ("pantry", "g"),
}
MEAT_CUTS = {
    "poultry_raw": ["chicken breast", "chicken thigh", "chicken drumsticks", "chicken wings", "whole chicken",
                    "bone-in chicken pieces", "chicken tenders", "turkey breast"],
    "beef_raw": ["sirloin steak", "ribeye", "tenderloin", "strip steak", "flank steak", "skirt steak", "chuck",
                 "beef brisket", "beef shank", "short ribs", "oxtail", "stewing beef"],
    "pork_raw": ["pork shoulder", "pork butt", "pork belly", "pork loin", "pork tenderloin", "pork chop",
                 "pork ribs", "pork knuckle", "pork trotters"],
    "lamb_raw": ["lamb leg", "lamb shoulder", "lamb chops", "rack of lamb", "lamb shank", "lamb (bone-in pieces)"],
    "ground_meat_raw": ["ground chicken", "ground beef", "ground pork", "ground lamb", "ground turkey"],
}


def per100(item: str):
    if item in FIX:
        return FIX[item]
    m = N.match_food(item)
    if m:
        return N.TABLE[m]
    if N.is_negligible(item):
        return (0, 0, 0, 0)
    return None


def build() -> dict:
    recipes = json.loads((ROOT / "mealprep/data/recipes.json").read_text())["recipes"]
    out = {}
    for r in recipes:
        for i in r["ingredients"]:
            out.setdefault(i["item"], {"cat": i["category"], "unit": i["unit"]})
    for cat, cuts in MEAT_CUTS.items():
        for c in cuts:
            out.setdefault(c, {"cat": cat, "unit": "g"})
    for k, (cat, unit) in EXTRA.items():
        out.setdefault(k, {"cat": cat, "unit": unit})
    missing = []
    for k, v in out.items():
        n = per100(k)
        if n is None:
            missing.append(k)
            continue
        v["n"] = [round(x, 1) for x in n]
        m = N.match_food(k)
        each = EACH.get(k) or (N.PIECE_G.get(m) if m else None)
        if each:
            v["each"] = each
    if missing:
        raise SystemExit(f"no nutrition for: {missing}")
    return dict(sorted(out.items()))


if __name__ == "__main__":
    data = build()
    path = ROOT / "mealprep/data/ingredients.json"
    note = ("Per item: fridge category, recipe unit, approx. kcal/protein/carbs/fat per 100 g (or 100 ml), "
            "grams per piece. Built by tools/build_ingredients.py.")
    rows = ",\n".join(f" {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}" for k, v in data.items())
    path.write_text(f'{{"note": {json.dumps(note)},\n "items": {{\n{rows}\n}}}}\n')
    print(len(data), "ingredients ->", path)
