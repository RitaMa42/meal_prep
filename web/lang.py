"""English or Simplified Chinese for everything the planner says to the page.

The page sends "lang": "zh" with a request; set() switches this module for that request.
Names (dishes, ingredients, days, meals, proteins) come from zh.json next to this file.
"""
from __future__ import annotations

import json
from pathlib import Path

_ZH_PATH = Path(__file__).resolve().parent / "zh.json"
ZH = json.loads(_ZH_PATH.read_text(encoding="utf-8")) if _ZH_PATH.exists() else {}
_state = {"lang": "en"}


def set(lang) -> None:  # noqa: A001 - module-level switch, used as lang.set("zh")
    _state["lang"] = "zh" if lang == "zh" else "en"


def zh() -> bool:
    return _state["lang"] == "zh"


def t(en: str, cn: str, **kw) -> str:
    """Pick the sentence for the current language and fill in {placeholders}."""
    return (cn if zh() else en).format(**kw)


def dish(r) -> str:
    return ZH.get("dish", {}).get(r.id, r.name) if zh() else r.name


def item(name: str) -> str:
    return ZH.get("item", {}).get(name, name) if zh() else name


def optional(name: str) -> str:
    return ZH.get("optional", {}).get(name, name) if zh() else name


def word(w: str) -> str:
    """Days, meals, proteins, cuisines and dish kinds."""
    return ZH.get("word", {}).get(w, w) if zh() else w


def day(sc, d: int) -> str:
    return word(sc.day_name(d))


def names(items: list) -> str:
    """'a, b and c' / 'a、b和c'."""
    items = list(items)
    if zh():
        return "、".join(items[:-1]) + ("和" + items[-1] if len(items) > 1 else (items[-1] if items else ""))
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]
