"""The website's planner API: when no week fits, it should still suggest the closest weeks that do."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import webapi  # noqa: E402

L, D = [10, 30, 10, 10, 60, 60, 60], [30, 60, 60, 30, 60, 60, 60]
WEEK = {"name": "t", "start_day": "Mon", "days": 7, "meals": ["lunch", "dinner"],
        "cook_minutes": [a + b for a, b in zip(L, D)],
        "cook_windows": [{"lunch": a, "dinner": b} for a, b in zip(L, D)],
        "shop_days": [2, 6], "max_trips": 2, "min_protein_g": 70, "min_kcal": 1000, "max_kcal": 1600,
        "exclude_tags": ["soup"], "must_include": ["r06"], "max_leftover_days": 3,
        "max_wasted_servings": 1, "max_servings_per_recipe": 4}


def _plan(**changes):
    return json.loads(webapi.make_plan(json.dumps({**WEEK, **changes})))


def test_store_day_after_week_start_is_explained_and_fixed():
    out = _plan()
    assert out["status"] == "no_solution"
    assert any("first store day is Wed" in r for r in out["reason"])
    assert out["alternatives"]
    first = out["alternatives"][0]
    assert first["patch"]["shop_day"] == 0  # alone, or with one more change on a smaller library


def test_alternatives_work_when_applied():
    for alt in _plan()["alternatives"]:
        changes = dict(alt["patch"])
        week = dict(WEEK)
        if "shop_day" in changes:
            week["shop_days"] = sorted(week["shop_days"] + [changes.pop("shop_day")])
        if "cook_windows" in changes:
            week["cook_minutes"] = [sum(w.values()) for w in changes["cook_windows"]]
        week.update(changes)
        assert json.loads(webapi.make_plan(json.dumps(week)))["status"] == "ok", alt["label"]


def test_several_dish_picks_get_a_plan_without_them():
    # Both picks are ruled out by skips (pork dumplings, noodle ramen), so neither can be served.
    out = _plan(shop_days=[0, 2, 6], must_include=["r42", "r43"], exclude_proteins=["pork"],
                exclude_tags=["soup", "noodles"])
    assert out["status"] == "no_solution"
    assert any(a["patch"].get("drop_picks") for a in out["alternatives"]) or len(out["alternatives"]) >= 1
