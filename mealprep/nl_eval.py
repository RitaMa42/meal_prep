"""Plain-language test (paper Section 5.3): Claude alone vs. Claude translating for the CSP.

Files per test in nl_tests/:
  <name>.request.txt       the request in plain English
  <name>.truth.json        the correct formal scenario (written by hand)
  <name>.alone.txt         Way A: Claude's own plan
  <name>.translated.json   Way B: Claude's translation, solved by the CSP
"""
from __future__ import annotations

import json
from pathlib import Path

from .llm_baseline import SYSTEM, parse_response
from .models import Scenario, load_recipes, load_scenario, load_shelf_life
from .planner import plan_meals
from .validator import validate

# scenario fields compared between Claude's translation and the correct answer
COMPARE = ["days", "start_day", "meals", "cook_minutes", "shop_days", "max_trips", "max_leftover_days",
           "max_same_recipe_per_day", "max_wasted_servings", "max_servings_per_recipe", "min_protein_g",
           "min_kcal", "max_kcal", "exclude_proteins", "exclude_tags", "exclude_ingredients"]


def alone_prompt(request: str, recipes: dict, shelf: dict) -> str:
    rows = [{"id": r.id, "name": r.name, "protein": r.protein, "cuisine": r.cuisine,
             "meal_types": list(r.meal_types), "tags": list(r.tags), "min_servings": r.min_servings,
             "max_servings": r.max_servings, "active_minutes": r.active_minutes,
             "leftover_days": r.leftover_days, "kcal": r.kcal, "protein_g": r.protein_g,
             "ingredients": [{"item": i.item, "category": i.category} for i in r.ingredients]}
            for r in recipes.values()]
    return f"""Plan meal prep for ONE person, following the request below exactly. Days are numbered from 0 (the first day of the request).

DEFINITIONS (these always apply)
- A batch is one recipe cooked once on a cook_day. Every meal that names the same (recipe_id, cook_day) eats one serving from that batch.
- Servings cooked = max(meals eating from the batch, recipe min_servings). Wasted servings = max(0, min_servings - meals eating from it).
- A batch may feed at most max_servings meals.
- cook_day <= eating day, and eating day - cook_day <= the recipe's leftover_days (and the user's own leftover limit).
- Cooking time on a day = sum of active_minutes of all batches cooked that day.
- Nutrition: each meal counts one serving's kcal and protein_g.
- Exclusions apply to the recipe's protein, its tags, and words in its ingredient names.
- Shopping: each batch's ingredients are bought on the latest chosen shopping day <= its cook_day. For each ingredient whose
  category has a non-null shelf life, cook_day - shopping day must be <= that shelf life. "pantry" items need no shopping.

SHELF LIFE (days in the fridge after buying; null = pantry staple already at home)
{json.dumps(shelf)}

RECIPES
{json.dumps(rows)}

REQUEST
{request.strip()}

OUTPUT: only this JSON object, no other text (an empty "meals" list if no plan can satisfy the request):
{{"meals": [{{"day": 0, "meal": "lunch", "recipe_id": "r01", "cook_day": 0}}, ...], "shopping_days": [0, ...]}}
"""


def write_prompts(folder: Path):
    recipes, shelf = load_recipes(), load_shelf_life()
    for req in sorted(folder.glob("*.request.txt")):
        name = req.name.removesuffix(".request.txt")
        (folder / f"{name}.alone_prompt.txt").write_text(SYSTEM + "\n\n" + alone_prompt(req.read_text(), recipes, shelf))
        print(f"wrote {name}.alone_prompt.txt")


def score(folder: Path) -> str:
    recipes, shelf = load_recipes(), load_shelf_life()
    lines = ["# Natural-language test: Claude alone vs. Claude + CSP", "",
             "| Test | Solvable? (CSP on ground truth) | A: Claude alone | B: translation errors | B: CSP plan on translated input |",
             "|---|---|---|---|---|"]
    notes = []
    for truth_path in sorted(folder.glob("*.truth.json")):
        name = truth_path.name.removesuffix(".truth.json")
        truth = load_scenario(truth_path)
        gt = plan_meals(truth, recipes, shelf)
        solvable = "yes" if gt.status == "ok" else "no (proved)"

        a = "not run"
        alone = folder / f"{name}.alone.txt"
        if alone.exists():
            p = parse_response(alone.read_text(), truth, recipes, shelf, label="claude_alone")
            if p.status == "no_solution":
                a = "said no plan" + (" (correct)" if gt.status != "ok" else " (WRONG: a plan exists)")
            elif p.status != "ok":
                a = "unreadable answer"
            else:
                vs = validate(p, truth, recipes, shelf)
                a = "valid plan" if not vs else f"{len(vs)} violations"
                if vs:
                    notes.append(f"**{name}, Claude alone:** " + "; ".join(str(x) for x in vs[:6])
                                 + (" ..." if len(vs) > 6 else ""))

        b1 = b2 = "not run"
        tr = folder / f"{name}.translated.json"
        if tr.exists():
            try:
                raw = json.loads(tr.read_text()[tr.read_text().find("{"):tr.read_text().rfind("}") + 1])
                sc = Scenario(**{k: v for k, v in raw.items() if k in Scenario.__dataclass_fields__})
                diffs = [f"{k}: {getattr(sc, k)!r} vs {getattr(truth, k)!r}" for k in COMPARE
                         if _norm(getattr(sc, k)) != _norm(getattr(truth, k))]
                b1 = "none" if not diffs else f"{len(diffs)} field(s)"
                if diffs:
                    notes.append(f"**{name}, translation:** " + "; ".join(diffs))
                p = plan_meals(sc, recipes, shelf)
                if p.status != "ok":
                    b2 = "said no plan" + (" (correct)" if gt.status != "ok" else " (WRONG: a plan exists)")
                else:
                    vs = validate(p, truth, recipes, shelf)  # judged against what the user MEANT
                    b2 = "valid plan" if not vs else f"{len(vs)} violations vs. ground truth"
                    if vs:
                        notes.append(f"**{name}, CSP on translated input:** " + "; ".join(str(x) for x in vs[:6]))
            except Exception as e:  # malformed translation
                b1, b2 = "unreadable", f"error: {e}"
        lines.append(f"| {name} | {solvable} | {a} | {b1} | {b2} |")
    out = "\n".join(lines + [""] + notes) + "\n"
    (folder / "summary.md").write_text(out)
    return out


def _norm(v):
    if isinstance(v, list):
        return sorted(str(x).lower() for x in v)
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v
