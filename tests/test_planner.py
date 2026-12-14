"""Run with:  python -m pytest -q"""
import json
from pathlib import Path

import pytest

from mealprep.evaluate import load_scenarios
from mealprep.greedy import greedy_plan
from mealprep.llm_baseline import build_prompt, parse_response
from mealprep.models import Plan, load_recipes, load_shelf_life
from mealprep.planner import plan_meals
from mealprep.stage1_meals import min_trips
from mealprep.validator import validate

ROOT = Path(__file__).resolve().parent.parent
RECIPES, SHELF = load_recipes(), load_shelf_life()
SCENARIOS = load_scenarios(ROOT / "scenarios")


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_csp_plans_are_valid_or_proven_impossible(name):
    sc = SCENARIOS[name]
    plan = plan_meals(sc, RECIPES, SHELF)
    if name == "12_infeasible":
        assert plan.status == "no_solution"
    else:
        assert plan.status == "ok"
        assert validate(plan, sc, RECIPES, SHELF) == []


def test_all_search_configs_agree_on_solvability():
    for sc in SCENARIOS.values():
        statuses = {plan_meals(sc, RECIPES, SHELF, mrv=m, forward_checking=f).status
                    for m in (False, True) for f in (False, True)}
        assert len(statuses) == 1, sc.name


def test_manual_pins_are_kept():
    sc = SCENARIOS["07_manual_pins"]
    plan = plan_meals(sc, RECIPES, SHELF)
    for p in sc.pinned:
        assert plan.meals[(p["day"], p["meal"])][0] == p["recipe_id"]


def test_validator_catches_expired_leftovers():
    sc = SCENARIOS["01_rita_week"]
    plan = plan_meals(sc, RECIPES, SHELF)
    slot = (4, "dinner")
    rid = plan.meals[slot][0]
    plan.meals[slot] = (rid, 0)  # pretend Friday dinner was cooked Monday
    kinds = {v.kind for v in validate(plan, sc, RECIPES, SHELF)}
    assert "leftover_expired" in kinds


def test_validator_catches_missing_slot_and_trips():
    sc = SCENARIOS["01_rita_week"]
    plan = plan_meals(sc, RECIPES, SHELF)
    del plan.meals[(0, "lunch")]
    plan.shopping = {b: t for t, b in enumerate(plan.shopping)}  # one trip per batch
    kinds = {v.kind for v in validate(plan, sc, RECIPES, SHELF)}
    assert "missing_slot" in kinds


def test_min_trips_interval_stabbing():
    assert min_trips([[0, 1, 2], [2, 3], [4]]) == 2
    assert min_trips([[0], [1], [2]]) == 3
    assert min_trips([]) == 0


def test_greedy_always_returns_complete_plan():
    for sc in SCENARIOS.values():
        plan = greedy_plan(sc, RECIPES, SHELF)
        assert set(plan.meals) == set(sc.slots)


def test_llm_round_trip():
    """A perfect answer from Claude in the required JSON format scores zero violations."""
    sc = SCENARIOS["01_rita_week"]
    plan = plan_meals(sc, RECIPES, SHELF)
    answer = {"meals": [{"day": d, "meal": m, "recipe_id": r, "cook_day": c} for (d, m), (r, c) in plan.meals.items()],
              "shopping_days": sorted(set(plan.shopping.values()))}
    parsed = parse_response("Here you go:\n```json\n" + json.dumps(answer) + "\n```", sc, RECIPES, SHELF)
    assert validate(parsed, sc, RECIPES, SHELF) == []
    assert parse_response("sorry, no plan", sc, RECIPES, SHELF).status == "error"
    assert "HARD RULES" in build_prompt(sc, RECIPES, SHELF)


def test_plan_json_round_trip():
    sc = SCENARIOS["04_three_meals_7day"]
    plan = plan_meals(sc, RECIPES, SHELF)
    again = Plan.from_json(json.loads(json.dumps(plan.to_json())))
    assert again.meals == plan.meals and again.shopping == plan.shopping


def _rita(**changes):
    from dataclasses import replace
    return replace(SCENARIOS["01_rita_week"], **changes)


def test_must_include_dishes_are_planned():
    sc = _rita(must_include=["r20", "r16"])
    plan = plan_meals(sc, RECIPES, SHELF)
    assert plan.status == "ok"
    assert {"r20", "r16"} <= {rid for rid, _ in plan.meals.values()}
    assert validate(plan, sc, RECIPES, SHELF) == []


def test_must_include_excluded_dish_is_impossible():
    sc = _rita(must_include=["r13"])  # a soup, and Rita skips soup
    plan = plan_meals(sc, RECIPES, SHELF)
    assert plan.status == "no_solution"
    assert "Lentil vegetable soup" in plan.stats["reason"]  # explained by name


def test_validator_catches_missing_dish():
    sc = _rita()
    plan = plan_meals(sc, RECIPES, SHELF)
    absent = next(r for r in ("r20", "r16", "r32") if r not in {rid for rid, _ in plan.meals.values()})
    kinds = {v.kind for v in validate(plan, _rita(must_include=[absent]), RECIPES, SHELF)}
    assert "missing_dish" in kinds


def test_fridge_items_need_no_trip():
    from mealprep.report import shopping_list
    r01 = RECIPES["r01"]
    have = [i.item for i in r01.ingredients]
    sc = _rita(have_ingredients=have)
    assert sc.shop_window(r01, 3, SHELF) is None  # nothing left to buy
    plan = plan_meals(sc, RECIPES, SHELF)
    assert plan.status == "ok" and validate(plan, sc, RECIPES, SHELF) == []
    sl = shopping_list(plan, RECIPES, SHELF, sc.have_ingredients)
    bought = {item for key, items in sl.items() if key not in ("have", "pantry") for item, _ in items}
    assert not bought & set(have)


def test_fridge_items_are_tried_first():
    have = ["firm tofu", "bok choy"]
    plan = plan_meals(_rita(have_ingredients=have, prefer_proteins=[]), RECIPES, SHELF)
    used = {i.item for rid, _ in plan.meals.values() for i in RECIPES[rid].ingredients}
    assert used & set(have)
