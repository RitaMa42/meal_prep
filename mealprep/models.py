"""Data model: Recipe, Scenario (one user's problem) and Plan, loaded from JSON.

slot  = (day, meal), e.g. (0, "lunch")
batch = (recipe_id, cook_day); slots that share a batch eat leftovers
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parent
DATA_DIR = PKG_DIR / "data"
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MEAL_ORDER = {"breakfast": 0, "lunch": 1, "dinner": 2}

Slot = tuple  # (day: int, meal: str)
Batch = tuple  # (recipe_id: str, cook_day: int)


@dataclass(frozen=True)
class Ingredient:
    item: str
    qty_per_serving: float
    unit: str
    category: str  # key into shelf_life.json


@dataclass(frozen=True)
class Recipe:
    id: str
    name: str
    protein: str
    cuisine: str
    meal_types: tuple
    tags: tuple
    min_servings: int      # smallest batch that makes sense to cook
    max_servings: int      # largest batch (pot / pan size)
    active_minutes: int    # hands-on prep + cooking time for one batch
    leftover_days: int     # cooked food may be eaten up to this many days after cooking
    kcal: float
    protein_g: float
    carbs_g: float
    fat_g: float
    ingredients: tuple


def load_recipes(path: str | Path | None = None) -> dict[str, Recipe]:
    path = Path(path) if path else DATA_DIR / "recipes.json"
    raw = json.loads(Path(path).read_text())
    recipes = {}
    for r in raw["recipes"]:
        n = r["nutrition_per_serving"]
        recipes[r["id"]] = Recipe(
            id=r["id"], name=r["name"], protein=r["protein"], cuisine=r["cuisine"],
            meal_types=tuple(r["meal_types"]), tags=tuple(r.get("tags", [])),
            min_servings=int(r["min_servings"]), max_servings=int(r["max_servings"]),
            active_minutes=int(r["active_minutes"]), leftover_days=int(r["leftover_days"]),
            kcal=n["kcal"], protein_g=n["protein_g"], carbs_g=n["carbs_g"], fat_g=n["fat_g"],
            ingredients=tuple(Ingredient(i["item"], float(i["qty_per_serving"]), i["unit"], i["category"])
                              for i in r["ingredients"]),
        )
    return recipes


def load_shelf_life(path: str | Path | None = None) -> dict[str, int | None]:
    path = Path(path) if path else DATA_DIR / "shelf_life.json"
    return json.loads(Path(path).read_text())["categories"]


def perishable_shelf(recipe: Recipe, shelf: dict, have=()) -> int | None:
    """Fridge days of the most perishable ingredient still to buy (None = nothing to buy).

    Items in `have` are already at home, so like pantry staples they need no trip.
    """
    have = {h.lower() for h in have}
    limits = [shelf[i.category] for i in recipe.ingredients
              if shelf.get(i.category) is not None and i.item.lower() not in have]
    return min(limits) if limits else None


@dataclass
class Scenario:
    name: str
    days: int                      # planning window length (2-7)
    meals: list                    # meal slots per day, e.g. ["lunch", "dinner"]
    cook_minutes: list             # hands-on cooking minutes available each day
    shop_days: list                # days the user can get to a grocery store
    max_trips: int                 # maximum grocery trips in the window
    start_day: str = "Mon"
    description: str = ""
    max_leftover_days: int = 3     # user's food-safety limit for leftovers
    max_same_recipe_per_day: int = 1
    max_servings_per_recipe: int | None = None  # variety over the whole window
    max_wasted_servings: int = 2   # servings cooked but never eaten (whole window)
    min_protein_g: float = 0       # per day
    min_kcal: float = 0            # per day
    max_kcal: float | None = None  # per day
    exclude_proteins: list = field(default_factory=list)
    exclude_tags: list = field(default_factory=list)
    exclude_ingredients: list = field(default_factory=list)
    prefer_proteins: list = field(default_factory=list)
    prefer_cuisines: list = field(default_factory=list)
    pinned: list = field(default_factory=list)  # [{"day": 0, "meal": "dinner", "recipe_id": "r05"}]
    must_include: list = field(default_factory=list)      # recipe ids that must appear at least once
    have_ingredients: list = field(default_factory=list)  # items already in the fridge: no trip needed
    seed: int = 0

    @property
    def slots(self) -> list:
        meals = sorted(self.meals, key=MEAL_ORDER.get)
        return [(d, m) for d in range(self.days) for m in meals]

    def day_name(self, d: int) -> str:
        start = WEEKDAYS.index(self.start_day)
        return WEEKDAYS[(start + d) % 7]

    def slot_name(self, slot: Slot) -> str:
        return f"{self.day_name(slot[0])}-{slot[1]}"

    def pinned_map(self) -> dict:
        return {(p["day"], p["meal"]): p["recipe_id"] for p in self.pinned}

    def leftover_limit(self, recipe: Recipe) -> int:
        return min(recipe.leftover_days, self.max_leftover_days)

    def is_excluded(self, recipe: Recipe) -> bool:
        if recipe.protein in self.exclude_proteins:
            return True
        if set(recipe.tags) & set(self.exclude_tags):
            return True
        items = [i.item.lower() for i in recipe.ingredients]
        return any(x.lower() in it for x in self.exclude_ingredients for it in items)

    def shop_window(self, recipe: Recipe, cook_day: int, shelf: dict) -> list | None:
        """Days this batch could be shopped for (None = no shopping, [] = impossible)."""
        s = perishable_shelf(recipe, shelf, self.have_ingredients)
        if s is None:
            return None
        return [t for t in sorted(self.shop_days) if t <= cook_day and cook_day - t <= s]

    def check(self, recipes: dict) -> None:
        """Raise ValueError if the scenario itself is malformed."""
        if not 2 <= self.days <= 7:
            raise ValueError("days must be between 2 and 7")
        if len(self.cook_minutes) != self.days:
            raise ValueError("cook_minutes needs one entry per day")
        if not self.meals or any(m not in MEAL_ORDER for m in self.meals):
            raise ValueError(f"meals must be a subset of {list(MEAL_ORDER)}")
        if any(not 0 <= t < self.days for t in self.shop_days):
            raise ValueError("shop_days must be day indices inside the window")
        for rid in self.must_include:
            if rid not in recipes:
                raise ValueError(f"must-include recipe {rid} not in dataset")
        for p in self.pinned:
            if p["recipe_id"] not in recipes:
                raise ValueError(f"pinned recipe {p['recipe_id']} not in dataset")
            if (p["day"], p["meal"]) not in self.slots:
                raise ValueError(f"pinned slot {p} not in the window")


def load_scenario(path: str | Path) -> Scenario:
    raw = json.loads(Path(path).read_text())
    return Scenario(**raw)


@dataclass
class Plan:
    planner: str
    meals: dict = field(default_factory=dict)     # slot -> (recipe_id, cook_day)
    shopping: dict = field(default_factory=dict)  # batch -> shop_day
    status: str = "ok"                            # ok | no_solution | limit | error
    stats: dict = field(default_factory=dict)

    def batches(self) -> dict:
        """batch -> list of slots it feeds, slots in chronological order."""
        out: dict = {}
        for slot, value in sorted(self.meals.items(), key=lambda kv: (kv[0][0], MEAL_ORDER[kv[0][1]])):
            out.setdefault(tuple(value), []).append(slot)
        return out

    def to_json(self) -> dict:
        return {
            "planner": self.planner, "status": self.status, "stats": self.stats,
            "meals": [{"day": d, "meal": m, "recipe_id": r, "cook_day": c}
                      for (d, m), (r, c) in sorted(self.meals.items(), key=lambda kv: (kv[0][0], MEAL_ORDER[kv[0][1]]))],
            "shopping": [{"recipe_id": r, "cook_day": c, "shop_day": t}
                         for (r, c), t in sorted(self.shopping.items(), key=lambda kv: kv[0][1])],
        }

    @classmethod
    def from_json(cls, data: dict) -> "Plan":
        return cls(
            planner=data.get("planner", "unknown"), status=data.get("status", "ok"),
            stats=data.get("stats", {}),
            meals={(m["day"], m["meal"]): (m["recipe_id"], m["cook_day"]) for m in data.get("meals", [])},
            shopping={(s["recipe_id"], s["cook_day"]): s["shop_day"] for s in data.get("shopping", [])},
        )
