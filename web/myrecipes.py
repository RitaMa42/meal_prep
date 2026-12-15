"""Your own recipes: estimate nutrition from the ingredients, read a pasted recipe, and turn a saved
recipe into a planner Recipe so it is planned like the built-in ones.

A saved recipe (as the page keeps it, per profile):
    {"id": "m_k3x9", "name": "Mum's red-braised pork", "meals": ["lunch", "dinner"], "minutes": 40,
     "makes": 4, "keeps": 3, "cuisine": "chinese", "protein": "auto", "tags": [],
     "ingredients": [{"item": "pork belly", "qty": 500, "unit": "g"},
                     {"item": "my chilli oil", "qty": 2, "unit": "tbsp", "cat": "pantry", "n": [800, 0, 0, 90]}]}
Amounts are for the whole recipe ("makes" servings). An item the site doesn't know carries its own fridge
category ("cat") and, if known, nutrition per 100 g ("n"); without "n" it counts as zero and is reported.
"""
from __future__ import annotations

import json
import re
from fractions import Fraction
from pathlib import Path

from mealprep.models import Ingredient, Recipe

import lang

_DATA = Path(__file__).resolve().parent / "mealprep" / "data" / "ingredients.json"
if not _DATA.exists():  # running from the repo (tests) rather than the site's /app folder
    _DATA = Path(__file__).resolve().parent.parent / "mealprep" / "data" / "ingredients.json"
ING: dict = json.loads(_DATA.read_text())["items"]

MASS = {"g": 1, "kg": 1000, "oz": 28.35, "lb": 453.6}
VOLUME = {"ml": 1, "l": 1000, "tsp": 5, "tbsp": 15, "cup": 240}
UNITS = list(MASS) + list(VOLUME) + ["pcs", "taste"]
MEALS = ("breakfast", "lunch", "dinner")
PROTEIN_OF = {"poultry_raw": "chicken", "beef_raw": "beef", "pork_raw": "pork", "lamb_raw": "lamb",
              "fish_raw": "seafood", "tofu": "tofu", "eggs": "eggs"}


def info(item: str, row: dict | None = None) -> dict:
    """What the site knows about an item; a custom item uses the row's own category and nutrition."""
    if item in ING:
        return ING[item]
    row = row or {}
    return {"cat": row.get("cat") or "pantry", "unit": row.get("base") or "g", "n": row.get("n"),
            "each": row.get("each")}


def to_base(item: str, qty: float, unit: str, row: dict | None = None) -> float:
    """The amount in the item's own recipe unit (g, ml or pcs). 1 ml counts as 1 g."""
    k = info(item, row)
    base, each = k["unit"], k.get("each") or 50
    unit = (unit or base).lower()
    if unit == "taste":  # "to taste": a teaspoon or so for the whole dish
        return 5 / each if base == "pcs" else 5
    if unit == "pcs":
        return qty if base == "pcs" else qty * each
    per = MASS.get(unit) or VOLUME.get(unit) or 1
    grams = qty * per
    return grams / each if base == "pcs" else grams


def grams(item: str, qty_base: float, row: dict | None = None) -> float:
    k = info(item, row)
    return qty_base * (k.get("each") or 50) if k["unit"] == "pcs" else qty_base


def estimate(d: dict) -> dict:
    """Nutrition per serving: each ingredient's weight × its values per 100 g, divided by servings."""
    makes = max(1, int(d.get("makes") or 1))
    tot = [0.0, 0.0, 0.0, 0.0]
    unknown, weight = [], {}
    for row in d.get("ingredients") or []:
        item = (row.get("item") or "").strip()
        if not item:
            continue
        g = grams(item, to_base(item, float(row.get("qty") or 0), row.get("unit"), row), row)
        n = info(item, row).get("n")
        if n is None:
            unknown.append(item)
            n = (0, 0, 0, 0)
        for i in range(4):
            tot[i] += g * n[i] / 100
        weight[item] = weight.get(item, 0) + g
    kcal, p, c, f = (x / makes for x in tot)
    return {"kcal": round(kcal), "protein_g": round(p, 1), "carbs_g": round(c, 1), "fat_g": round(f, 1),
            "protein": main_protein(d, weight), "unknown": unknown}


def main_protein(d: dict, weight: dict | None = None) -> str:
    """The protein label the planner's likes and skips use: the heaviest protein food, else vegetarian."""
    if d.get("protein") and d["protein"] != "auto":
        return d["protein"]
    if weight is None:
        weight = {}
        for row in d.get("ingredients") or []:
            item = row.get("item") or ""
            weight[item] = weight.get(item, 0) + grams(item, to_base(item, float(row.get("qty") or 0), row.get("unit"), row), row)
    best, kind = 0, "vegetarian"
    for item, g in weight.items():
        cat = info(item).get("cat")
        k = PROTEIN_OF.get(cat)
        if cat in ("ground_meat_raw", "frozen", "refrigerated"):
            k = next((w for w in ("chicken", "beef", "pork", "lamb", "turkey") if w in item), None) or \
                ("seafood" if re.search(r"shrimp|prawn|fish|tuna|salmon|cod|squid", item) else None)
        if k == "chicken" and "turkey" in item:
            k = "turkey"
        if k and g > best:
            best, kind = g, k
    return kind


def to_recipe(d: dict) -> Recipe:
    makes = max(1, int(d.get("makes") or 1))
    est = estimate(d)
    ings = []
    for row in d.get("ingredients") or []:
        item = (row.get("item") or "").strip()
        qty = float(row.get("qty") or 0)
        if not item or (qty <= 0 and row.get("unit") != "taste"):
            continue
        k = info(item, row)
        ings.append(Ingredient(item, round(to_base(item, qty, row.get("unit"), row) / makes, 2), k["unit"], k["cat"]))
    meals = tuple(m for m in MEALS if m in (d.get("meals") or [])) or ("lunch", "dinner")
    return Recipe(
        id=d["id"], name=(d.get("name") or "").strip() or lang.t("My dish", "我的菜"),
        protein=est["protein"], cuisine=d.get("cuisine") or "other", meal_types=meals,
        tags=tuple(d.get("tags") or ()), min_servings=1, max_servings=max(makes, int(d.get("max") or 0), 1),
        active_minutes=max(1, int(d.get("minutes") or 30)), leftover_days=max(0, int(d.get("keeps") or 0)),
        kcal=est["kcal"], protein_g=est["protein_g"], carbs_g=est["carbs_g"], fat_g=est["fat_g"],
        ingredients=tuple(ings))


# ---- reading a pasted recipe ------------------------------------------------------------------
_VULGAR = {"½": " 1/2", "¼": " 1/4", "¾": " 3/4", "⅓": " 1/3", "⅔": " 2/3", "⅛": " 1/8"}
_NUM = re.compile(r"(\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)")
_UNIT_WORDS = {
    "g": "g", "gram": "g", "grams": "g", "kg": "kg", "oz": "oz", "ounce": "oz", "ounces": "oz",
    "lb": "lb", "lbs": "lb", "pound": "lb", "pounds": "lb", "ml": "ml", "l": "l", "litre": "l", "liter": "l",
    "tsp": "tsp", "teaspoon": "tsp", "teaspoons": "tsp", "tbsp": "tbsp", "tablespoon": "tbsp",
    "tablespoons": "tbsp", "cup": "cup", "cups": "cup", "pcs": "pcs", "piece": "pcs", "pieces": "pcs",
    "clove": "pcs", "cloves": "pcs", "slice": "pcs", "slices": "pcs", "can": "can", "cans": "can", "tin": "can", "tins": "can",
}
# Chinese measures, with how many base units each is
_ZH_UNITS = [("毫升", "ml", 1), ("千克", "kg", 1), ("公斤", "kg", 1), ("克", "g", 1), ("斤", "g", 500), ("两", "g", 50),
             ("汤匙", "tbsp", 1), ("大勺", "tbsp", 1), ("勺", "tbsp", 1), ("茶匙", "tsp", 1), ("小勺", "tsp", 1),
             ("杯", "cup", 1), ("个", "pcs", 1), ("只", "pcs", 1), ("根", "pcs", 1), ("片", "pcs", 1),
             ("颗", "pcs", 1), ("瓣", "pcs", 1), ("块", "pcs", 1)]
_ZH_NUM = {"半": 0.5, "一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


# everyday Chinese names that differ from the site's own (姜 for 生姜, 酱油 for 生抽 ...)
_ZH_ALIAS = {"姜": "ginger", "姜片": "ginger", "蒜": "garlic", "蒜瓣": "garlic", "大葱": "scallion", "小葱": "scallion",
             "葱花": "scallion", "酱油": "soy sauce", "油": "oil", "米饭": "rice", "米": "rice", "番茄": "tomato",
             "鸡腿": "chicken thigh", "鸡胸": "chicken breast", "醋": "black vinegar", "香醋": "black vinegar",
             "淀粉": "cornstarch", "生粉": "cornstarch", "白糖": "sugar", "猪肉": "pork shoulder", "肉末": "ground pork",
             "牛肉末": "ground beef", "青菜": "bok choy", "辣椒": "fresh chilli", "鸡蛋": "eggs", "蛋": "eggs", "玉米": "canned corn", "玉米粒": "canned corn"}


def _zh_names() -> dict:
    out = {v: k for k, v in lang.ZH.get("item", {}).items() if k in ING}
    for cn, k in _ZH_ALIAS.items():
        if k in ING:
            out.setdefault(cn, k)
    return out


def match(name: str) -> tuple[str | None, bool]:
    """('2 boneless chicken thighs' →) ('chicken thigh', sure). Longest known item inside the text."""
    n = name.lower().strip()
    if n in ING:
        return n, True
    zh = _zh_names()
    if name.strip() in zh:
        return zh[name.strip()], True
    cands = []
    plain = re.sub(r"\b(\w+?)(es|s)\b", r"\1", n)
    for key in ING:
        for txt in (n, plain):
            if re.search(rf"(?<![a-z]){re.escape(key)}(?![a-z])", txt) or \
               re.search(rf"(?<![a-z]){re.escape(re.sub(r'(es|s)$', '', key))}(?![a-z])", txt):
                cands.append(key)
                break
    for cn, key in zh.items():
        if cn in name:
            cands.append(key)
    if not cands:
        return None, False
    best = max(cands, key=len)
    return best, False


_DESCRIBE = re.compile(r"\b(large|small|medium|big|fresh|freshly|boneless|skinless|skin-on|chopped|diced|sliced|minced|"
                       r"finely|roughly|thinly|grated|crushed|peeled|organic|raw|cooked|about|approx|optional|to|taste|"
                       r"cut|into|pieces|cubes|strips|and|or|a|of|the)\b")
_CUP_G = {"rice": 185, "flour": 125, "sugar": 200, "oats": 90, "lentils": 190, "quinoa": 170}
_UNIT_RE = "|".join(sorted(_UNIT_WORDS, key=len, reverse=True))


def parse_line(line: str) -> dict | None:
    s = re.sub(r"^\s*(?:[-•*·]|\d+[.)、])\s+", "", line).strip()
    if not s or s.endswith(":") or s.endswith("：") or len(s) > 120:
        return None
    for k, v in _VULGAR.items():
        s = s.replace(k, v)
    qty, unit, word, rest = None, None, "", s
    if re.search(r"[\u4e00-\u9fff]", s):  # Chinese: "鸡胸肉 200克", "鸡蛋两个", "半斤五花肉"
        zm = re.search(r"(\d+(?:\.\d+)?|[半一两二三四五六七八九十])\s*(" + "|".join(u for u, _, _ in _ZH_UNITS) + ")", s)
        m = _NUM.search(s)
        if zm:
            num = zm.group(1)
            q = float(num) if num[0].isdigit() else _ZH_NUM[num]
            _, unit, mult = next(x for x in _ZH_UNITS if x[0] == zm.group(2))
            word = "slice" if zm.group(2) in ("片", "瓣") else ""
            qty, rest = q * mult, (s[:zm.start()] + " " + s[zm.end():]).strip()
        elif m:
            qty, rest = float(m.group(1)), (s[:m.start()] + s[m.end():]).strip()
    else:  # "2 tbsp soy sauce", "1 lb chicken thighs", "my sauce 2 tbsp", "eggs x4"
        m = re.search(rf"(?<![\w/])({_NUM.pattern})\s*(?:({_UNIT_RE})\b\.?)?(\s+of\b)?", s, re.I)
        if m:
            qty = float(sum(Fraction(p) for p in m.group(1).split()))
            word = (m.group(3) or "").lower()
            unit = _UNIT_WORDS.get(word)
            rest = (s[:m.start()] + " " + s[m.end():]).strip()
    rest = re.sub(r"\(.*?\)|（.*?）|,.*$|，.*$", "", rest).strip(" ,;:-x×") or rest
    taste = qty is None and bool(re.search(r"to taste|as needed|适量|少许|一点", s))
    rest = re.sub(r"\b(to taste|as needed)\b|适量|少许|一点", "", rest).strip(" ,;:-") or rest
    item, sure = match(rest)
    plain = re.sub(_DESCRIBE, " ", rest.lower()).strip()
    if item and not sure and len(item) * 2 < len(re.sub(r"\s+", " ", plain)) and not re.search(r"[\u4e00-\u9fff]", rest):
        item = None  # "my secret chilli oil" is the cook's own, not plain "oil"
    if item is None and qty is None and not taste:
        return None
    k = ING.get(item, {})
    if word in ("clove", "cloves", "slice", "slices") and k.get("unit") != "pcs":
        unit, qty = "g", (qty or 1) * 5  # a clove of garlic, a slice of ginger
    elif unit == "can":
        unit, qty = (k.get("unit") if k.get("unit") in ("g", "ml") else "g"), (qty or 1) * 400  # a standard can
    elif unit == "cup" and k.get("unit") == "g":
        unit, qty = "g", (qty or 1) * next((g for w, g in _CUP_G.items() if w in (item or "")), 240)
    if qty is None and (taste or k.get("cat") in ("pantry", "seasoning", None)):
        unit, qty = "taste", 0  # "soy sauce", "salt to taste", "葱 适量"
    if qty is None:  # "tomato", "2nd line: chicken" with no amount: one of it, or 100 g
        qty = 1 if (k.get("unit") == "pcs" or k.get("each")) else 100
    if unit is None:
        unit = "pcs" if (k.get("unit") == "pcs" or k.get("each")) else k.get("unit", "g")
    return {"item": item or rest, "qty": round(qty, 2) if qty is not None else 1, "unit": unit,  # taste: qty 0
            "known": item is not None, "sure": sure, "line": line.strip()}


def parse(text: str) -> list:
    rows = []
    for line in (text or "").splitlines():
        r = parse_line(line)
        if r:
            rows.append(r)
    return rows


def catalog() -> list:
    """Every known ingredient for the page's search box: item, Chinese name, unit, units that make sense."""
    out = []
    for item, k in ING.items():
        units = ["pcs"] if k["unit"] == "pcs" else (["g", "kg", "oz", "lb"] if k["unit"] == "g" else ["ml", "l", "tsp", "tbsp", "cup"])
        if k["unit"] == "pcs":
            units += ["g"]
        elif k.get("each"):
            units += ["pcs"]
        if k["unit"] == "g" and k["cat"] in ("pantry", "seasoning"):
            units += ["tsp", "tbsp", "cup"]
        out.append({"item": item, "zh": lang.ZH.get("item", {}).get(item, ""), "unit": k["unit"], "units": units,
                    "cat": k["cat"]})
    return out
