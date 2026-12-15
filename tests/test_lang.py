"""English / Chinese: the page sends "lang": "zh" and everything the planner says comes back in Chinese."""
import json
import os
import re
import sys

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "web"))
import webapi  # noqa: E402

CJK = re.compile(r"[一-鿿]")
ZH = json.load(open(os.path.join(HERE, "..", "web", "zh.json"), encoding="utf-8"))
RECIPES = json.load(open(os.path.join(HERE, "..", "mealprep", "data", "recipes.json"), encoding="utf-8"))["recipes"]
WEEK = {"name": "t", "start_day": "Mon", "days": 5, "meals": ["lunch", "dinner"],
        "cook_minutes": [60, 30, 60, 30, 90], "shop_days": [0, 2, 4], "max_trips": 2,
        "min_protein_g": 70, "min_kcal": 1000, "max_kcal": 1600}


def _plan(**kw):
    return json.loads(webapi.make_plan(json.dumps({**WEEK, **kw})))


def test_every_dish_ingredient_and_word_has_a_chinese_name():
    for r in RECIPES:
        assert CJK.search(ZH["dish"][r["id"]]), r["id"]
        for g in r["ingredients"]:
            assert g["item"] in ZH["item"], g["item"]
        for o in r.get("optional", []):
            assert o in ZH["optional"], o
        for w in [r["protein"], r["cuisine"], *r["tags"], *r["meal_types"]]:
            assert w in ZH["word"], w


def test_plan_in_chinese():
    out = _plan(lang="zh")
    assert out["status"] == "ok"
    d = out["days"][0]
    assert d["name"] == "周一"
    assert all(CJK.search(k["name"]) for day in out["days"] for k in day["cook"])
    assert all(e["meal"] in ("lunch", "dinner") for day in out["days"] for e in day["eat"])  # keys stay English
    assert all(CJK.search(t["title"]) for t in out["shopping"])


def test_english_by_default_has_no_chinese():
    out = _plan()
    assert not CJK.search(json.dumps(out, ensure_ascii=False))
    bad = _plan(min_protein_g=300)
    assert not CJK.search(json.dumps(bad, ensure_ascii=False))


def test_no_plan_reasons_and_fixes_in_chinese():
    out = _plan(min_protein_g=300, lang="zh")
    assert out["status"] == "no_solution"
    assert out["reason"] and all(CJK.search(r) for r in out["reason"])
    assert out["alternatives"] and all(CJK.search(a["label"]) for a in out["alternatives"])


def test_swap_options_in_chinese():
    out = json.loads(webapi.slot_options(json.dumps({"scenario": {**WEEK, "lang": "zh"}, "day": 0, "meal": "lunch", "current": []})))
    assert out["options"] and all(CJK.search(o["name"]) for o in out["options"])
