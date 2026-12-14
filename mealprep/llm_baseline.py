"""Claude baseline: Claude gets the same data and rules as the CSP and writes the plan itself.

build_prompt() writes the prompt; Claude's answers are pasted into
results/llm/all_answers.txt and read back by load_llm_plans().
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .models import Plan, Scenario

SYSTEM = ("You are a careful meal-prep planner. Follow every rule exactly. "
          "Answer with a single JSON object and nothing else.")


def build_prompt(sc: Scenario, recipes: dict, shelf: dict) -> str:
    recipe_rows = [{
        "id": r.id, "name": r.name, "protein": r.protein, "cuisine": r.cuisine,
        "meal_types": list(r.meal_types), "tags": list(r.tags),
        "min_servings": r.min_servings, "max_servings": r.max_servings,
        "active_minutes": r.active_minutes, "leftover_days": r.leftover_days,
        "kcal": r.kcal, "protein_g": r.protein_g,
        "ingredients": [{"item": i.item, "category": i.category} for i in r.ingredients],
    } for r in recipes.values()]
    slots = [{"day": d, "day_name": sc.day_name(d), "meal": m} for d, m in sc.slots]
    problem = {
        "days": sc.days, "slots": slots,
        "cook_minutes_per_day": {str(d): sc.cook_minutes[d] for d in range(sc.days)},
        "allowed_shopping_days": sc.shop_days, "max_grocery_trips": sc.max_trips,
        "max_leftover_days": sc.max_leftover_days,
        "max_same_recipe_per_day": sc.max_same_recipe_per_day,
        "max_servings_per_recipe_in_window": sc.max_servings_per_recipe,
        "max_wasted_servings": sc.max_wasted_servings,
        "daily_min_protein_g": sc.min_protein_g, "daily_min_kcal": sc.min_kcal,
        "daily_max_kcal": sc.max_kcal,
        "exclude_proteins": sc.exclude_proteins, "exclude_tags": sc.exclude_tags,
        "exclude_ingredients": sc.exclude_ingredients,
        "prefer_proteins": sc.prefer_proteins, "prefer_cuisines": sc.prefer_cuisines,
        "pinned_meals": sc.pinned,
    }
    return f"""Plan meal prep for ONE person. Days are numbered 0..{sc.days - 1}.

DEFINITIONS
- A batch is one recipe cooked once on a cook_day. Every slot that names the same
  (recipe_id, cook_day) eats one serving from that same batch.
- Servings cooked = max(number of slots eating from the batch, recipe min_servings).
  Wasted servings of a batch = max(0, min_servings - slots eating from it).

HARD RULES (all must hold)
1. Every slot gets exactly one (recipe_id, cook_day). The recipe's meal_types must include the slot's meal.
2. Never use a recipe whose protein is in exclude_proteins, that has a tag in exclude_tags,
   or whose ingredient names contain a word in exclude_ingredients.
3. Pinned meals must use exactly the pinned recipe.
4. cook_day <= eating day, and eating day - cook_day <= min(recipe leftover_days, max_leftover_days).
5. Slots eating from one batch <= recipe max_servings.
6. For each day, the sum of active_minutes of all batches cooked that day <= cook_minutes_per_day.
7. The same recipe is eaten at most max_same_recipe_per_day times on any day, and (if not null)
   at most max_servings_per_recipe_in_window times over the whole plan.
8. Each day's total protein_g >= daily_min_protein_g and kcal >= daily_min_kcal
   (and <= daily_max_kcal if given), counting one serving per slot.
9. Total wasted servings over all batches <= max_wasted_servings.
10. Shopping: choose shopping days from allowed_shopping_days, at most max_grocery_trips of them.
    Each batch's ingredients are bought on the latest chosen shopping day <= its cook_day.
    For every ingredient whose category has a non-null shelf life, cook_day - shopping day <= that shelf life.
    Batches whose ingredients are all "pantry" need no shopping.
Soft goal: prefer prefer_proteins / prefer_cuisines when the rules allow.

SHELF LIFE (days in the fridge after buying; null = pantry staple already at home)
{json.dumps(shelf)}

PROBLEM
{json.dumps(problem)}

RECIPES
{json.dumps(recipe_rows)}

OUTPUT: only this JSON object, no other text:
{{"meals": [{{"day": 0, "meal": "lunch", "recipe_id": "r01", "cook_day": 0}}, ...],
  "shopping_days": [0, ...]}}
"""


def parse_response(text: str, sc: Scenario, recipes: dict, shelf: dict, label: str = "llm") -> Plan:
    """Turn Claude's JSON answer into a Plan."""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        data = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        data = None
    if not data or "meals" not in data:
        return Plan(label, status="error", stats={"reason": "unparseable response"})
    meals = {}
    for row in data["meals"]:
        try:
            b = (str(row["recipe_id"]), int(row["cook_day"]))
            meals[(int(row["day"]), str(row["meal"]))] = b + (str(row["cook_before"]),) if row.get("cook_before") else b
        except (KeyError, ValueError, TypeError):
            continue
    if not meals:  # the model says no valid plan exists
        return Plan(label, status="no_solution", stats={"reason": "model reported that no plan exists"})
    days = sorted({int(t) for t in data.get("shopping_days", [])})
    shopping = {}
    for b in set(meals.values()):
        rid, c = b[0], b[1]
        if rid not in recipes or sc.shop_window(recipes[rid], c, shelf) is None:
            continue
        before = [t for t in days if t <= c]
        if before:
            shopping[b] = before[-1]
    return Plan(label, meals=meals, shopping=shopping)


def run_claude(scenarios: dict, recipes: dict, shelf: dict, out_dir: Path, runs: int = 3,
               model: str = "claude-opus-5-5", max_tokens: int = 8000, export_only: bool = False):
    """Write the prompts; without export_only, also call the API (not used in the paper)."""
    out_dir = Path(out_dir)
    (out_dir / "prompts").mkdir(parents=True, exist_ok=True)
    client = None
    if not export_only:
        import anthropic  # pip install anthropic
        client = anthropic.Anthropic()
    for name, sc in scenarios.items():
        prompt = build_prompt(sc, recipes, shelf)
        (out_dir / "prompts" / f"{name}.txt").write_text(SYSTEM + "\n\n" + prompt)
        if export_only:
            continue
        for k in range(1, runs + 1):
            path = out_dir / f"{name}__run{k}.json"
            if path.exists():
                print(f"skip {path.name} (exists)")
                continue
            t0 = time.perf_counter()
            msg = client.messages.create(model=model, max_tokens=max_tokens, system=SYSTEM,
                                         messages=[{"role": "user", "content": prompt}])
            text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
            path.write_text(json.dumps({"scenario": name, "run": k, "model": model,
                                        "seconds": time.perf_counter() - t0,
                                        "usage": {"input_tokens": msg.usage.input_tokens,
                                                  "output_tokens": msg.usage.output_tokens},
                                        "response": text}, indent=1))
            print(f"saved {path.name} ({time.perf_counter() - t0:.1f}s)")


def load_llm_plans(out_dir: Path, scenarios: dict, recipes: dict, shelf: dict) -> list:
    """Return [(scenario_name, Plan)] for every saved Claude answer."""
    plans = []
    for path in sorted(Path(out_dir).glob("*__run*.json")):
        rec = json.loads(path.read_text())
        sc = scenarios.get(rec["scenario"])
        if sc is None:
            continue
        plan = parse_response(rec["response"], sc, recipes, shelf, label="claude")
        plan.stats.update({"seconds": rec.get("seconds"), "run": rec.get("run"), "model": rec.get("model")})
        plans.append((rec["scenario"], plan))
    # answers pasted from the Claude app; each section starts with "=== <scenario> ==="
    combined = Path(out_dir) / "all_answers.txt"
    if combined.exists():
        parts = re.split(r"^===\s*(\S+?)\s*===\s*$", combined.read_text(), flags=re.M)
        for header, body in zip(parts[1::2], parts[2::2]):
            name, _, run = header.partition("__run")  # "__run2" marks a second run
            sc = scenarios.get(name)
            if sc is None:
                print(f"skipping section {header}: no scenario with that name")
                continue
            plan = parse_response(body, sc, recipes, shelf, label="claude")
            plan.stats.update({"seconds": None, "run": int(run) if run.isdigit() else 1,
                               "model": "claude app (manual)"})
            plans.append((name, plan))
    return plans
