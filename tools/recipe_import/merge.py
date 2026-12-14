"""Add the imported candidates you keep to mealprep/data/recipes.json.

    python tools/recipe_import/merge.py c001 c004 c010

Each kept dish gets the next free id (r73, r74, ...) and keeps a link to where it came from.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECIPES = ROOT / "mealprep" / "data" / "recipes.json"
CANDS = ROOT / "tools" / "recipe_import" / "out" / "candidates.json"


def merge(keep: list, recipes_path: Path = RECIPES, cands_path: Path = CANDS) -> list:
    data = json.loads(recipes_path.read_text())
    cands = {c["id"]: c for c in json.loads(cands_path.read_text())["candidates"]}
    missing = [k for k in keep if k not in cands]
    if missing:
        raise SystemExit(f"not in candidates: {', '.join(missing)}")
    names = {r["name"].lower() for r in data["recipes"]}
    n = max(int(r["id"][1:]) for r in data["recipes"])
    added = []
    for k in keep:
        r = dict(cands[k]["recipe"])
        if r["name"].lower() in names:
            continue
        n += 1
        added.append({"id": f"r{n:02d}", **r})
        names.add(r["name"].lower())
    data["recipes"] += added
    recipes_path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    return added


if __name__ == "__main__":
    for r in merge(sys.argv[1:]):
        print(r["id"], r["name"])
