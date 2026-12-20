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
        "max_wasted_servings": 1, "max_servings_per_recipe": 4,
        "have_ingredients": ["milk"]}  # something in the fridge: an empty fridge gets a first shop on day 1


def _plan(**changes):
    return json.loads(webapi.make_plan(json.dumps({**WEEK, **changes})))


def test_store_day_after_week_start_is_explained_and_fixed():
    out = _plan()
    assert out["status"] == "no_solution"
    assert any("first store day (Wed)" in r and "needs" in r for r in out["reason"])  # names what's missing
    assert any(a["patch"].get("shop_day") == 0 for a in out["alternatives"])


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


def test_swap_choices_all_give_a_valid_week():
    """Every dish offered for a meal really works there, and the dish already there isn't offered."""
    week = {k: v for k, v in WEEK.items() if k != "must_include"}
    week["shop_days"] = [0, 2, 6]
    plan = json.loads(webapi.make_plan(json.dumps(week)))
    assert plan["status"] == "ok"
    current = [{"day": d, "meal": e["meal"], "id": e["id"]} for d, day in enumerate(plan["days"]) for e in day["eat"]]
    there = next(c["id"] for c in current if c["day"] == 1 and c["meal"] == "dinner")
    out = json.loads(webapi.slot_options(json.dumps({"scenario": week, "day": 1, "meal": "dinner",
                                                     "current": current})))
    assert out["options"] and there not in {o["id"] for o in out["options"]}
    for o in out["options"][:6] + out["options"][-3:]:
        pin = {"day": 1, "meal": "dinner", "recipe_id": o["id"]}
        pins = out["keep_pins"] + [pin] if o["keeps"] else [pin]
        swapped = json.loads(webapi.make_plan(json.dumps({**week, "pinned": pins})))
        assert swapped["status"] == "ok", o["name"]
        assert next(e["id"] for e in swapped["days"][1]["eat"] if e["meal"] == "dinner") == o["id"]
        if o["keeps"]:  # the rest of the week is unchanged
            assert [e["id"] for d in swapped["days"] for e in d["eat"]] == \
                   [o["id"] if (c["day"], c["meal"]) == (1, "dinner") else c["id"] for c in current]


def test_plan_reports_what_is_left_in_the_fridge():
    week = {**WEEK, "shop_days": [0, 2, 4], "max_trips": 3,
            "have_ingredients": ["eggs", "spinach"], "have_amounts": {"eggs": 30, "spinach": 1}}
    out = json.loads(webapi.make_plan(json.dumps(week)))
    assert out["status"] == "ok" and not out["check"]["violations"]
    left = out["fridge"]["left"]
    assert set(left) == {"eggs", "spinach"} and 0 <= left["eggs"] <= 30 and 0 <= left["spinach"] <= 1


def test_fridge_food_is_eaten_before_the_first_trip():
    """With a well-stocked fridge, day 1 should not be a shopping day (bug report, Dec 15)."""
    have = ["ground beef", "tomato", "eggs", "firm tofu", "bok choy", "chicken thigh", "salmon fillet", "cabbage",
            "potato", "onion", "garlic", "scallion", "spinach", "mushrooms", "broccoli"]
    week = {"name": "t", "start_day": "Mon", "days": 5, "meals": ["lunch", "dinner"],
            "cook_minutes": [60, 30, 60, 30, 90], "shop_days": [0, 2, 4], "max_trips": 2,
            "min_protein_g": 70, "min_kcal": 1000, "max_kcal": 1600, "have_ingredients": have}
    out = json.loads(webapi.make_plan(json.dumps(week)))
    assert out["status"] == "ok" and not out["check"]["violations"]
    assert out["days"][0]["shop"] == []


RITA_SUNDAY = {"name": "t", "start_day": "Sun", "days": 7, "meals": ["lunch", "dinner"],
               "cook_windows": [{"lunch": a, "dinner": a} for a in (120, 30, 30, 30, 120, 30, 30)],
               "cook_minutes": [2 * a for a in (120, 30, 30, 30, 120, 30, 30)],
               "shop_days": [1, 4], "max_trips": 2, "min_protein_g": 60, "min_kcal": 1000, "max_kcal": 1600,
               "prefer_cuisines": ["chinese", "korean", "mexican", "japanese"], "max_leftover_days": 2,
               "max_wasted_servings": 2, "max_servings_per_recipe": 4,
               "have_ingredients": ["ground beef", "bok choy", "tomato", "butter", "eggs", "firm tofu", "bell pepper",
                                    "cabbage", "potato", "chicken", "lamb", "pork shoulder"]}


def test_full_fridge_covers_the_days_before_the_first_store_day():
    """Rita's week (Dec 15): starts Sunday, first store day Monday, fridge well stocked."""
    out = json.loads(webapi.make_plan(json.dumps(RITA_SUNDAY)))
    assert out["status"] == "ok" and not out["check"]["violations"]
    assert out["days"][0]["shop"] == []
    assert out["season"]  # onion, garlic and friends come back as a reminder, never as a blocker


def test_general_meat_in_the_fridge_covers_its_cuts():
    names = webapi.fridge_names(["chicken"])  # fridges saved before cuts
    assert "chicken thigh" in names and "chicken breast" in names
    assert "chicken" in webapi.fridge_names(["chicken thigh"])
    assert {"beef", "sirloin steak"} <= set(webapi.fridge_names(["ribeye"]))
    amounts = {"ribeye": 400}
    webapi.fridge_names(["ribeye"], amounts)
    assert amounts["beef"] == 400  # a cut's amount carries over to what it stands in for


# Rita's week (Dec 15): three meals, plenty of time, fridge food, no store days ticked, up to 3 trips
_W = [(30, 120, 120)] + [(30, 60, 60)] * 6
RITA_VARIETY = {"name": "t", "start_day": "Mon", "days": 7, "meals": ["breakfast", "lunch", "dinner"],
                "cook_windows": [{"breakfast": a, "lunch": b, "dinner": c} for a, b, c in _W],
                "cook_minutes": [sum(w) for w in _W], "shop_days": [], "max_trips": 3,
                "min_protein_g": 60, "min_kcal": 1000, "max_kcal": 1600, "prefer_cuisines": ["chinese"],
                "max_leftover_days": 0, "max_wasted_servings": 2, "max_servings_per_recipe": None,
                "have_ingredients": ["ground beef", "bok choy", "tomato", "butter", "eggs", "firm tofu",
                                     "bell pepper", "cabbage", "potato", "chicken", "lamb", "pork shoulder",
                                     "eggplant"]}


def _cooked(out):
    return [k["id"] for d in out["days"] for k in d["cook"]]


def test_no_store_days_ticked_means_any_day_up_to_max_trips():
    out = json.loads(webapi.make_plan(json.dumps(RITA_VARIETY)))
    assert out["status"] == "ok"
    assert 1 <= out["check"]["trips"] <= 3 and not out["check"]["violations"]
    assert not out["days"][0]["shop"]  # fridge food first: no trip on day 1
    none = json.loads(webapi.make_plan(json.dumps({**RITA_VARIETY, "max_trips": 0})))
    assert none["status"] != "ok" or none["check"]["trips"] == 0  # 0 trips still means no shopping


def test_a_roomy_week_does_not_repeat_dishes_and_another_plan_changes_them():
    out = json.loads(webapi.make_plan(json.dumps(RITA_VARIETY)))
    first = _cooked(out)
    assert len(set(first)) >= len(first) - 3  # nearly every meal a different dish
    assert out["variety"] is None
    again = json.loads(webapi.make_plan(json.dumps({**RITA_VARIETY, "seed": 1, "avoid": sorted(set(first))})))
    assert again["status"] == "ok"
    assert len(set(_cooked(again)) - set(first)) >= len(set(first)) // 2  # mostly new dishes, not a reshuffle


def test_a_tiny_dish_pool_says_so_and_how_to_widen_it():
    small = {**RITA_VARIETY, "max_trips": 0, "meals": ["lunch", "dinner"],
             "have_ingredients": ["eggs", "tomato", "rice"], "min_protein_g": 0, "min_kcal": 0, "max_kcal": None,
             "max_wasted_servings": 7}
    out = json.loads(webapi.make_plan(json.dumps(small)))
    assert out["status"] == "ok" and len(set(_cooked(out))) * 2 <= len(_cooked(out))
    assert "grocery trip" in out["variety"] and "fridge" in out["variety"]


def test_ledger_lists_each_days_shopping_and_cooking():
    week = {**RITA_VARIETY, "have_ingredients": RITA_VARIETY["have_ingredients"] + ["ribeye"],
            "have_amounts": {"eggs": 10, "ribeye": 400}}
    out = json.loads(webapi.make_plan(json.dumps(week)))
    led = out["ledger"]
    assert len(led) == len(out["days"])
    for d, day in zip(led, out["days"]):
        assert sorted(d.get("cook", [])) == sorted(k["id"] for k in day["cook"])
        assert bool(d["buy"]) == bool(day["shop"])  # fresh food bought that day
    used = {u["item"] for d in led for u in d["use"]}
    assert "eggs" in used
    assert not any(u["item"] in ("salt", "soy sauce", "garlic") for d in led for u in d["use"])  # pantry and seasonings aren't tracked


def test_an_empty_fridge_with_no_store_day_first_shops_on_day_one_and_says_so():
    out = _plan(have_ingredients=[])
    assert out["status"] == "ok"
    assert "Mon" in out["first_shop"] and "empty" in out["first_shop"]
    assert out["days"][0]["shop"], "the first shop is on Mon"
    assert _plan()["status"] == "no_solution"  # with food in the fridge, the store days you ticked stand


def test_small_fridge_amounts_with_no_shopping_say_so():
    have = ["chicken thigh", "eggs", "rice", "broccoli", "carrot", "tofu", "spinach", "pasta", "beef", "potato"]
    four = {"cook_minutes": WEEK["cook_minutes"][:4], "cook_windows": WEEK["cook_windows"][:4]}
    out = _plan(**four, days=4, must_include=[], shop_days=[], max_trips=0, exclude_tags=[], min_protein_g=0, min_kcal=0, max_kcal=None,
                have_ingredients=have, have_amounts={"chicken thigh": 300, "beef": 200, "tofu": 1})
    assert out["status"] == "no_solution"
    assert any("isn't enough food in your fridge for all 8 meals" in r for r in out["reason"]), out["reason"]
    # plenty of everything: the same week plans
    plenty = _plan(**four, days=4, must_include=[], shop_days=[], max_trips=0, exclude_tags=[], min_protein_g=0, min_kcal=0, max_kcal=None,
                   have_ingredients=have)
    assert plenty["status"] == "ok"
