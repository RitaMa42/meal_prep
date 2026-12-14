"""Import recipes from free recipe sites into candidates for the planner's recipe file.

Sources (each is optional; the importer uses the ones it can reach):
  themealdb   free, no key. Recipes with ingredients, no nutrition.
  spoonacular needs SPOONACULAR_KEY. Recipes with nutrition, servings and time.
  edamam      needs EDAMAM_APP_ID and EDAMAM_APP_KEY. Recipes with nutrition and weights.
Nutrition for recipes without it comes from nutrition.py (built-in table, then USDA FoodData Central
with FDC_API_KEY, or the shared DEMO_KEY for a few lookups).

The planner needs fields no site has (hands-on minutes, batch size, leftover days, fridge categories),
so those are estimated by rules and every guess is listed in the review file. Nothing is added to
recipes.json until merge.py is run with the ids you keep.

    python tools/recipe_import/importer.py --sources themealdb --categories Chicken,Beef --limit 40
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from itertools import zip_longest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from normalize import normalize  # noqa: E402
from nutrition import Nutrition, is_negligible, match_food, to_grams  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "tools" / "recipe_import" / "out"
UA = {"User-Agent": "meal-prep-planner-importer/1.0"}

# ---------------------------------------------------------------- fetching

def get_json(url: str, retries: int = 3):
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:  # network hiccup or rate limit: back off and retry
            err = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"{url.split('?')[0]}: {err}")


def themealdb(categories: list, areas: list, limit: int, fetch=get_json) -> list:
    base = "https://www.themealdb.com/api/json/v1/1/"
    lists = []
    for c in categories:
        lists.append([m["idMeal"] for m in (fetch(base + "filter.php?c=" + urllib.parse.quote(c)).get("meals") or [])])
    for a in areas:
        lists.append([m["idMeal"] for m in (fetch(base + "filter.php?a=" + urllib.parse.quote(a)).get("meals") or [])])
    ids = [x for row in zip_longest(*lists) for x in row if x]  # take turns, so every category gets a share
    out = []
    for mid in list(dict.fromkeys(ids))[:limit]:
        meals = fetch(base + "lookup.php?i=" + mid).get("meals") or []
        if meals:
            out.append(from_themealdb(meals[0]))
    return out


def from_themealdb(m: dict) -> dict:
    ings = []
    for i in range(1, 21):
        name = (m.get(f"strIngredient{i}") or "").strip()
        if name:
            ings.append({"name": name, "measure": (m.get(f"strMeasure{i}") or "").strip()})
    return {"source": "themealdb", "source_id": m["idMeal"], "name": m["strMeal"].strip(),
            "category": m.get("strCategory") or "", "area": m.get("strArea") or "",
            "tags": [t.strip().lower() for t in (m.get("strTags") or "").split(",") if t.strip()],
            "instructions": m.get("strInstructions") or "", "ingredients": ings,
            "url": f"https://www.themealdb.com/meal/{m['idMeal']}"}


def spoonacular(queries: list, limit: int, key: str, fetch=get_json) -> list:
    out = []
    for q in queries:
        url = "https://api.spoonacular.com/recipes/complexSearch?" + urllib.parse.urlencode({
            "query": q, "number": min(limit, 100), "addRecipeInformation": "true", "addRecipeNutrition": "true",
            "fillIngredients": "true", "apiKey": key})
        for r in fetch(url).get("results") or []:
            out.append(from_spoonacular(r))
    return out[:limit]


def from_spoonacular(r: dict) -> dict:
    nut = {n["name"]: n["amount"] for n in (r.get("nutrition") or {}).get("nutrients", [])}
    ings = []
    for i in r.get("extendedIngredients") or []:
        met = (i.get("measures") or {}).get("metric") or {}
        ings.append({"name": i.get("nameClean") or i.get("name") or "",
                     "measure": f"{met.get('amount', i.get('amount', ''))} {met.get('unitShort', i.get('unit', ''))}".strip()})
    return {"source": "spoonacular", "source_id": str(r.get("id")), "name": r.get("title", "").strip(),
            "category": ",".join(r.get("dishTypes") or []), "area": ",".join(r.get("cuisines") or []),
            "tags": [t.lower() for t in r.get("diets") or []], "instructions": "", "ingredients": ings,
            "servings": r.get("servings"), "minutes": r.get("readyInMinutes"),
            "nutrition": {"kcal": nut.get("Calories"), "protein_g": nut.get("Protein"),
                          "carbs_g": nut.get("Carbohydrates"), "fat_g": nut.get("Fat")} if nut else None,
            "url": r.get("sourceUrl") or ""}


def edamam(queries: list, limit: int, app_id: str, app_key: str, fetch=get_json) -> list:
    out = []
    for q in queries:
        url = "https://api.edamam.com/api/recipes/v2?" + urllib.parse.urlencode(
            {"type": "public", "q": q, "app_id": app_id, "app_key": app_key})
        for h in fetch(url).get("hits") or []:
            out.append(from_edamam(h["recipe"]))
    return out[:limit]


def from_edamam(r: dict) -> dict:
    serv = max(1, round(r.get("yield") or 1))
    tn = r.get("totalNutrients") or {}
    per = lambda k: round((tn.get(k) or {}).get("quantity", 0) / serv, 1)
    ings = [{"name": i.get("food", ""), "grams": i.get("weight")} for i in r.get("ingredients") or []]
    return {"source": "edamam", "source_id": (r.get("uri") or "").split("#recipe_")[-1], "name": r.get("label", ""),
            "category": ",".join(r.get("dishType") or []), "area": ",".join(r.get("cuisineType") or []),
            "tags": [], "instructions": "", "ingredients": ings, "servings": serv,
            "minutes": r.get("totalTime") or None,
            "nutrition": {"kcal": per("ENERC_KCAL"), "protein_g": per("PROCNT"), "carbs_g": per("CHOCDF"),
                          "fat_g": per("FAT")},
            "meal_types": [m.split("/")[0] for m in r.get("mealType") or []], "url": r.get("url") or ""}

# ---------------------------------------------------------------- planner fields

PROTEIN_WORDS = [("chicken", "chicken"), ("turkey", "turkey"), ("beef", "beef"), ("steak", "beef"),
                 ("pork", "pork"), ("bacon", "pork"), ("ham", "pork"), ("sausage", "pork"), ("lamb", "lamb"),
                 ("salmon", "seafood"), ("tuna", "seafood"), ("cod", "seafood"), ("prawn", "seafood"),
                 ("shrimp", "seafood"), ("fish", "seafood"), ("mackerel", "seafood"), ("tofu", "tofu"),
                 ("egg", "eggs")]
CUISINE = {"chinese": "chinese", "japanese": "japanese", "korean": "korean", "thai": "thai",
           "indian": "indian", "italian": "italian", "mexican": "mexican", "greek": "mediterranean",
           "turkish": "mediterranean", "moroccan": "mediterranean", "tunisian": "mediterranean",
           "egyptian": "mediterranean", "croatian": "mediterranean", "spanish": "mediterranean",
           "portuguese": "mediterranean", "mediterranean": "mediterranean", "american": "american",
           "british": "american", "canadian": "american", "irish": "american", "vietnamese": "vietnamese",
           "malaysian": "malaysian", "filipino": "filipino", "french": "french", "jamaican": "caribbean",
           "united states": "american", "united kingdom": "american", "france": "french", "india": "indian",
           "china": "chinese", "japan": "japanese", "thailand": "thai", "mexico": "mexican", "italy": "italian",
           "greece": "mediterranean", "spain": "mediterranean", "turkey": "mediterranean", "morocco": "mediterranean",
           "vietnam": "vietnamese", "malaysia": "malaysian", "philippines": "filipino", "korea": "korean",
           "south korea": "korean", "saudi arabian": "middle eastern", "saudi arabia": "middle eastern",
           "lebanese": "middle eastern", "syrian": "middle eastern", "algerian": "north african",
           "caribbean": "caribbean"}
SKIP_CATEGORIES = {"dessert", "starter", "side", "side dish", "appetizer", "drink", "beverage", "sauce",
                   "condiment", "snack", "fingerfood", "bread"}
# shelf_life.json category for an ingredient (first match wins).
FRIDGE = [("frozen", "frozen"), ("chicken", "poultry_raw"), ("turkey", "poultry_raw"),
          ("ground beef", "ground_meat_raw"), ("minced", "ground_meat_raw"), ("mince", "ground_meat_raw"),
          ("ground", "ground_meat_raw"), ("beef", "beef_raw"), ("steak", "beef_raw"), ("lamb", "lamb_raw"),
          ("pork", "pork_raw"), ("bacon", "pork_raw"), ("sausage", "pork_raw"), ("ham", "pork_raw"),
          ("salmon", "fish_raw"), ("cod", "fish_raw"), ("fish", "fish_raw"), ("prawn", "frozen"),
          ("shrimp", "frozen"), ("tofu", "tofu"), ("egg", "eggs"), ("cheddar", "cheese"),
          ("parmesan", "cheese"), ("mozzarella", "cheese"), ("feta", "cheese"), ("cheese", "cheese"),
          ("milk", "dairy"), ("cream", "dairy"), ("yogurt", "dairy"), ("yoghurt", "dairy"), ("butter", "dairy"),
          ("spinach", "leafy_greens"), ("lettuce", "leafy_greens"), ("kale", "leafy_greens"),
          ("parsley", "herbs"), ("coriander leaves", "herbs"), ("cilantro", "herbs"), ("basil", "herbs"),
          ("mint", "herbs"), ("spring onion", "herbs"), ("scallion", "herbs"),
          ("lemon", "fruit"), ("lime", "fruit"), ("avocado", "fruit"), ("banana", "fruit"), ("apple", "fruit"),
          ("bread", "bread"), ("tortilla", "bread"), ("pitta", "bread"), ("naan", "bread")]
FRESH_VEG = ("onion", "garlic", "ginger", "tomato", "carrot", "celery", "pepper", "chilli", "broccoli",
             "cabbage", "mushroom", "courgette", "zucchini", "aubergine", "eggplant", "potato", "leek",
             "cucumber", "beans", "peas", "corn", "squash", "pumpkin", "cauliflower", "bok choy")
PANTRY_FIRST = ("tinned", "canned", "can ", "chopped tomatoes", "tomato puree", "tomato paste", "stock",
                "sauce", "oil", "vinegar", "flour", "sugar", "rice", "pasta", "spaghetti", "noodle", "lentil",
                "dried", "powder", "spice", "salt", "pepper flakes", "black pepper", "paste", "honey",
                "coconut milk", "peanut butter", "breadcrumbs", "oats", "quinoa", "chickpeas", "kidney beans",
                "black beans", "baked beans", "stock cube", "wine", "water")


def fridge_category(name: str) -> str:
    n = name.lower()
    if any(p in n for p in PANTRY_FIRST) and not any(w in n for w in ("fresh", "frozen")):
        return "pantry"
    for word, cat in FRIDGE:
        if word in n:
            return cat
    if any(v in n for v in FRESH_VEG):
        return "vegetables"
    return "pantry"


def to_recipe(c: dict, nut: Nutrition) -> dict:
    """A planner recipe from one imported candidate, plus the list of things that were guessed."""
    flags = []
    cat = c.get("category", "").lower()
    text = " ".join([c["name"], cat, c.get("instructions", "")]).lower()
    # Ingredients in grams for the whole recipe.
    items = []
    for i in c["ingredients"]:
        name = i["name"].strip()
        g = i.get("grams")
        if g is None:
            g, why = to_grams(i.get("measure", ""), name)
            if g is None:
                flags.append(f"{name}: {why}")
                continue
        items.append((name, float(g)))
    # Nutrition for the whole recipe, then per serving.
    total = [0.0, 0.0, 0.0, 0.0]
    if c.get("nutrition") and c.get("servings"):
        per_serving = {k: float(v or 0) for k, v in c["nutrition"].items()}
        servings = int(c["servings"])
    else:
        for name, g in items:
            if g == 0 or is_negligible(name):
                continue
            v, how = nut.per_100g(name)
            if v is None:
                flags.append(f"{name}: no nutrition found")
                continue
            for k in range(4):
                total[k] += v[k] * g / 100
        servings = max(1, min(8, round(total[0] / 650))) if total[0] else 4
        flags.append(f"servings guessed as {servings} from total calories")
        per_serving = dict(zip(("kcal", "protein_g", "carbs_g", "fat_g"), (round(x / servings, 1) for x in total)))
    # Main protein: the protein food with the most grams.
    prot, best = "vegetarian", 0.0
    unread = [(i["name"].strip(), 1.0) for i in c["ingredients"] if i["name"].strip() not in {n for n, _ in items}]
    for name, g in items + unread:
        for word, p in PROTEIN_WORDS:
            if re.search(rf"\b{word}", name.lower()) and g > best and not (p == "eggs" and g < 100):
                prot, best = p, g
                break
    if prot == "vegetarian":
        for word, p in PROTEIN_WORDS:
            if p != "eggs" and re.search(rf"\b{word}", c["name"].lower()):
                prot = p
                flags.append(f"main protein taken from the dish name ({p})")
                break
    if per_serving.get("protein_g", 0) > 70:
        flags.append("protein looks high: check amounts")
    # Cuisine and meals.
    area = c.get("area", "").lower().split(",")[0].strip()
    cuisine = CUISINE.get(area, area or "other")
    if area and area not in CUISINE:
        flags.append(f"cuisine '{area}' kept as is")
    meals = c.get("meal_types") or (["breakfast"] if "breakfast" in cat else ["lunch", "dinner"])
    meals = [m for m in meals if m in ("breakfast", "lunch", "dinner")] or ["lunch", "dinner"]
    # Tags the planner understands.
    tags = set()
    for word, tag in (("soup", "soup"), ("curry", "curry"), ("stew", "stew"), ("salad", "salad"),
                      ("noodle", "noodles"), ("ramen", "noodles"), ("wrap", "wrap"), ("burrito", "wrap")):
        if word in text:
            tags.add(tag)
    if "pasta" in cat or any(w in text for w in ("pasta", "spaghetti", "penne", "lasagne")):
        tags.add("pasta")
    if any("rice" in n.lower() for n, _ in items):
        tags.add("rice")
    if any(w in text for w in ("oven", "bake", "roast")):
        tags.add("oven")
    if any(w in " ".join(n.lower() for n, _ in items) for w in ("chilli", "chili", "cayenne", "jalapeno", "gochujang")):
        tags.add("spicy")
    # Hands-on minutes: given by the site, or estimated from the work involved.
    if c.get("minutes"):
        active = int(min(60, max(5, round(c["minutes"] * 0.6))))
        flags.append(f"hands-on time taken as 60% of the site's {c['minutes']} min total")
    else:
        steps = len(re.findall(r"[.!?]\s", c.get("instructions", ""))) + 1
        active = int(min(45, max(10, 5 * round((5 + 1.5 * len(items) + 0.5 * steps) / 5))))
        flags.append(f"hands-on time estimated at {active} min")
    # Leftovers and batch size.
    if prot == "seafood":
        left = 2
    elif tags & {"salad"}:
        left = 1
    elif tags & {"soup", "stew", "curry"}:
        left = 4
    else:
        left = 3
    big = bool(tags & {"soup", "stew", "curry", "oven"})
    mn, mx = (2, 6) if big else (1, 4)
    merged = {}
    for name, g in items:
        if g == 0:
            continue
        n, q, u, cat_ = normalize(name, g / servings, "g", fridge_category(name))
        if (n, u) in merged:
            merged[(n, u)]["qty_per_serving"] = round(merged[(n, u)]["qty_per_serving"] + q, 1)
        else:
            merged[(n, u)] = {"item": n, "qty_per_serving": q, "unit": u, "category": cat_}
    ings = list(merged.values())
    if cat.split(",")[0].strip() in SKIP_CATEGORIES:
        flags.append(f"category '{c.get('category')}' is not a main meal")
    if per_serving.get("kcal", 0) < 250:
        flags.append("light for a meal (under 250 kcal a serving)")
    return {
        "recipe": {"name": c["name"], "protein": prot, "cuisine": cuisine, "meal_types": meals,
                   "tags": sorted(tags), "min_servings": mn, "max_servings": mx, "active_minutes": active,
                   "leftover_days": left,
                   "nutrition_per_serving": {k: round(v) for k, v in per_serving.items()},
                   "ingredients": ings, "source": c.get("url", "")},
        "source": f"{c['source']}:{c['source_id']}",
        "flags": flags,
    }


def is_duplicate(name: str, existing: list) -> bool:
    key = lambda s: set(re.findall(r"[a-z]+", s.lower())) - {"with", "and", "the", "a", "of", "in", "style"}
    k = key(name)
    return any(len(k & key(e)) >= max(2, int(0.75 * len(k))) for e in existing)

# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sources", default="themealdb,spoonacular,edamam")
    ap.add_argument("--categories", default="Chicken,Beef,Pork,Lamb,Seafood,Vegetarian,Breakfast,Pasta")
    ap.add_argument("--areas", default="Chinese,Japanese,Thai,Indian,Malaysian,Vietnamese,Mexican")
    ap.add_argument("--queries", default="high protein meal prep,chicken rice bowl,beef stir fry,tofu,lentil curry")
    ap.add_argument("--limit", type=int, default=60, help="most recipes to fetch per source")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    srcs = [s.strip() for s in args.sources.split(",") if s.strip()]
    split = lambda s: [x.strip() for x in s.split(",") if x.strip()]
    raw, notes = [], []
    if "themealdb" in srcs:
        try:
            raw += themealdb(split(args.categories), split(args.areas), args.limit)
        except Exception as e:
            notes.append(f"TheMealDB failed: {e}")
    if "spoonacular" in srcs:
        key = os.environ.get("SPOONACULAR_KEY")
        if key:
            try:
                raw += spoonacular(split(args.queries), args.limit, key)
            except Exception as e:
                notes.append(f"Spoonacular failed: {e}")
        else:
            notes.append("Spoonacular skipped: no SPOONACULAR_KEY")
    if "edamam" in srcs:
        aid, akey = os.environ.get("EDAMAM_APP_ID"), os.environ.get("EDAMAM_APP_KEY")
        if aid and akey:
            try:
                raw += edamam(split(args.queries), args.limit, aid, akey)
            except Exception as e:
                notes.append(f"Edamam failed: {e}")
        else:
            notes.append("Edamam skipped: no EDAMAM_APP_ID / EDAMAM_APP_KEY")
    nut = Nutrition(cache_path=out / "usda_cache.json",
                    api_key=os.environ.get("FDC_API_KEY") or "DEMO_KEY")
    existing = [r["name"] for r in json.loads((ROOT / "mealprep" / "data" / "recipes.json").read_text())["recipes"]]
    cands, seen = [], set()
    for c in raw:
        if c["name"].lower() in seen:
            continue
        seen.add(c["name"].lower())
        if c.get("category", "").lower().split(",")[0].strip() in SKIP_CATEGORIES:
            continue  # desserts, sides and drinks aren't meals the planner can place
        r = to_recipe(c, nut)
        r["duplicate_of_existing"] = is_duplicate(c["name"], existing)
        r["id"] = f"c{len(cands) + 1:03d}"
        cands.append(r)
    nut.save()
    (out / "candidates.json").write_text(json.dumps({"notes": notes, "candidates": cands}, indent=1,
                                                    ensure_ascii=False) + "\n")
    (out / "review.md").write_text(review_md(cands, notes))
    print(f"{len(cands)} candidates from {len(raw)} fetched; USDA calls: {nut.calls}")
    for n in notes:
        print(" -", n)


def review_md(cands: list, notes: list) -> str:
    lines = ["# Imported recipe candidates", "",
             "Pick the ids to keep, then run `python tools/recipe_import/merge.py c001 c004 ...`.",
             "Hands-on time, batch size, leftover days and servings are estimates: check the flags.", ""]
    lines += [f"- {n}" for n in notes] + ([""] if notes else [])
    lines += ["| id | dish | protein | cuisine | min | kcal | protein g | flags |",
              "|---|---|---|---|---|---|---|---|"]
    for c in cands:
        r = c["recipe"]
        n = r["nutrition_per_serving"]
        fl = "; ".join(c["flags"][:4]) + (f" (+{len(c['flags']) - 4})" if len(c["flags"]) > 4 else "")
        dup = " **(similar dish already in)**" if c["duplicate_of_existing"] else ""
        lines.append(f"| {c['id']} | [{r['name']}]({r['source']}){dup} | {r['protein']} | {r['cuisine']} | "
                     f"{r['active_minutes']} | {n.get('kcal', 0):g} | {n.get('protein_g', 0):g} | {fl} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
