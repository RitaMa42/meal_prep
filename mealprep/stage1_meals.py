"""Stage 1: give every meal slot a batch (recipe, cook day).

Variables: meal slots (day, meal). Values: batches (recipe_id, cook_day).
Constraints (paper Section 4.2):
    C1 cooking time per day   C2 batch size   C3 variety
    C4 daily nutrition        C5 waste        C6 grocery trips
    C7 must-include dishes (each chosen recipe appears at least once)
"""
from __future__ import annotations

import random
from collections import defaultdict

from .csp import CSP
from .models import Recipe, Scenario


def min_trips(windows: list) -> int:
    """Fewest shopping days that cover every window (greedy interval stabbing)."""
    count, last = 0, None
    for lo, hi in sorted(((w[0], w[-1]) for w in windows), key=lambda x: x[1]):
        if last is not None and lo <= last:
            continue  # already covered by the last trip
        last, count = hi, count + 1
    return count


class MealSelectionCSP(CSP):
    def __init__(self, scenario: Scenario, recipes: dict, shelf: dict, smart_order: bool = True):
        self.sc, self.recipes, self.shelf = scenario, recipes, shelf
        self.smart_order = smart_order
        self.pins = scenario.pinned_map()
        self.empty_reasons: dict = {}
        self.window_cache: dict = {}
        slots = scenario.slots
        domains = {s: self._unary_domain(s) for s in slots}
        super().__init__(slots, domains)

        # precomputed for the nutrition and waste bounds
        self.day_slots = defaultdict(list)
        for s in slots:
            self.day_slots[s[0]].append(s)
        self.slot_max_p = {s: max((recipes[r].protein_g for r, _ in domains[s]), default=0) for s in slots}
        self.slot_max_k = {s: max((recipes[r].kcal for r, _ in domains[s]), default=0) for s in slots}
        self.slot_min_k = {s: min((recipes[r].kcal for r, _ in domains[s]), default=0) for s in slots}
        self.value_slots = defaultdict(set)  # batch -> slots that could eat from it
        for s in slots:
            for v in domains[s]:
                self.value_slots[v].add(s)
        # C7: recipes the user asked for, and the slots that could still serve each one
        self.required = list(dict.fromkeys(scenario.must_include))
        self.required_slots = {rid: {s for s in slots if any(v[0] == rid for v in domains[s])}
                               for rid in self.required}
        for rid in self.required:
            if not self.required_slots[rid]:
                self.empty_reasons[f"dish:{recipes[rid].name}"] = (
                    "this dish can't fit any meal (cooking time, meal type, skips or freshness)")
        have = {h.lower() for h in scenario.have_ingredients}
        self.have_count = {rid: sum(1 for i in r.ingredients if i.item.lower() in have and shelf.get(i.category) is not None)
                           for rid, r in recipes.items()}
        rng = random.Random(scenario.seed)
        ids = sorted(recipes)
        rng.shuffle(ids)
        self.rank = {r: i for i, r in enumerate(ids)}  # seeded tie-break

    def window(self, recipe_id: str, cook_day: int):
        """Days on which this batch's ingredients can be bought fresh."""
        key = (recipe_id, cook_day)
        if key not in self.window_cache:
            self.window_cache[key] = self.sc.shop_window(self.recipes[recipe_id], cook_day, self.shelf)
        return self.window_cache[key]

    def _unary_domain(self, slot) -> list:
        """Node consistency: keep only batches that fit this slot on their own."""
        day, meal = slot
        pinned = self.pins.get(slot)
        values = []
        for rid in sorted(self.recipes):
            r: Recipe = self.recipes[rid]
            if pinned and rid != pinned:
                continue
            if meal not in r.meal_types or self.sc.is_excluded(r):
                continue
            for c in range(max(0, day - self.sc.leftover_limit(r)), day + 1):
                if r.active_minutes > self.sc.cook_minutes[c]:
                    continue
                w = self.window(rid, c)
                if w is not None and not w:
                    continue  # ingredients can't be bought fresh in time
                values.append((rid, c))
        if not values:
            self.empty_reasons[slot] = (f"pinned recipe {pinned} cannot be made safely for this slot"
                                        if pinned else "no recipe fits this slot's time/meal/safety limits")
        return values

    def _aggregate(self, assignment: dict):
        """Totals of the current assignment, used by the constraint checks."""
        batch_count = defaultdict(int)
        recipe_day = defaultdict(int)
        recipe_total = defaultdict(int)
        day_p = defaultdict(float)
        day_k = defaultdict(float)
        for (d, _), (rid, c) in assignment.items():
            r = self.recipes[rid]
            batch_count[(rid, c)] += 1
            recipe_day[(rid, d)] += 1
            recipe_total[rid] += 1
            day_p[d] += r.protein_g
            day_k[d] += r.kcal
        cook_used = defaultdict(int)
        for (rid, c) in batch_count:
            cook_used[c] += self.recipes[rid].active_minutes
        return batch_count, recipe_day, recipe_total, day_p, day_k, cook_used

    def consistent(self, assignment: dict) -> bool:
        """Check C1-C6; open slots use optimistic bounds."""
        sc = self.sc
        batch_count, recipe_day, recipe_total, day_p, day_k, cook_used = self._aggregate(assignment)

        # C1 cooking time
        for c, mins in cook_used.items():
            if mins > sc.cook_minutes[c]:
                return False
        # C2 batch size
        for (rid, _), n in batch_count.items():
            if n > self.recipes[rid].max_servings:
                return False
        # C3 variety
        if any(n > sc.max_same_recipe_per_day for n in recipe_day.values()):
            return False
        if sc.max_servings_per_recipe and any(n > sc.max_servings_per_recipe for n in recipe_total.values()):
            return False
        # C4 nutrition
        for d, slots in self.day_slots.items():
            open_slots = [s for s in slots if s not in assignment]
            if sc.min_protein_g and day_p[d] + sum(self.slot_max_p[s] for s in open_slots) < sc.min_protein_g:
                return False
            if sc.min_kcal and day_k[d] + sum(self.slot_max_k[s] for s in open_slots) < sc.min_kcal:
                return False
            if sc.max_kcal and day_k[d] + sum(self.slot_min_k[s] for s in open_slots) > sc.max_kcal:
                return False
        # C5 waste
        waste = 0
        for b, n in batch_count.items():
            need = self.recipes[b[0]].min_servings - n
            if need > 0:
                could = sum(1 for s in self.value_slots[b] if s not in assignment)
                waste += max(0, need - could)
        if waste > sc.max_wasted_servings:
            return False
        # C6 grocery trips
        windows = [w for b in batch_count if (w := self.window(*b))]
        if min_trips(windows) > sc.max_trips:
            return False
        # C7 must-include: every missing dish needs an open slot that can still serve it
        if self.required:
            missing = [rid for rid in self.required if rid not in recipe_total]
            open_slots = [s for s in self.variables if s not in assignment]
            if len(missing) > len(open_slots):
                return False
            if any(not (self.required_slots[rid] - assignment.keys()) for rid in missing):
                return False
        return True

    def value_checker(self, assignment: dict):
        """Fast C1-C4 test used by forward checking (C5-C6 stay in consistent)."""
        sc = self.sc
        batch_count, recipe_day, recipe_total, day_p, day_k, cook_used = self._aggregate(assignment)
        open_p = defaultdict(float)
        open_kmax = defaultdict(float)
        open_kmin = defaultdict(float)
        for d, slots in self.day_slots.items():
            for s in slots:
                if s not in assignment:
                    open_p[d] += self.slot_max_p[s]
                    open_kmax[d] += self.slot_max_k[s]
                    open_kmin[d] += self.slot_min_k[s]

        def ok(var, value):
            d = var[0]
            rid, c = value
            r = self.recipes[rid]
            n = batch_count.get(value, 0)
            if n == 0 and cook_used.get(c, 0) + r.active_minutes > sc.cook_minutes[c]:
                return False
            if n + 1 > r.max_servings:
                return False
            if recipe_day.get((rid, d), 0) + 1 > sc.max_same_recipe_per_day:
                return False
            if sc.max_servings_per_recipe and recipe_total.get(rid, 0) + 1 > sc.max_servings_per_recipe:
                return False
            if sc.min_protein_g and day_p[d] + r.protein_g + open_p[d] - self.slot_max_p[var] < sc.min_protein_g:
                return False
            if sc.min_kcal and day_k[d] + r.kcal + open_kmax[d] - self.slot_max_k[var] < sc.min_kcal:
                return False
            if sc.max_kcal and day_k[d] + r.kcal + open_kmin[d] - self.slot_min_k[var] > sc.max_kcal:
                return False
            return True
        return ok

    def order_values(self, var, values, assignment):
        """Try values in this order: unfinished batch, existing batch (oldest first),
        a must-include dish not yet used, preferred protein/cuisine or fridge items,
        least-used recipe, freshest, seeded rank."""
        if not self.smart_order:
            return sorted(values, key=lambda v: (self.rank[v[0]], v[1]))
        batch_count = defaultdict(int)
        uses = defaultdict(int)
        for v in assignment.values():
            batch_count[v] += 1
            uses[v[0]] += 1
        prefer_p, prefer_c = set(self.sc.prefer_proteins), set(self.sc.prefer_cuisines)
        missing = {rid for rid in self.required if rid not in uses}

        def key(v):
            rid, c = v
            r = self.recipes[rid]
            n = batch_count.get(v, 0)
            below_min = 0 if 0 < n < r.min_servings else 1
            existing = 0 if n > 0 else 1
            wanted = 0 if rid in missing else 1
            pref = -((r.protein in prefer_p) + (r.cuisine in prefer_c) + self.have_count[rid])
            age = c if n > 0 else -c
            used = 0 if n > 0 else uses.get(rid, 0)
            return (below_min, existing, wanted, pref, used, age, self.rank[rid])
        return sorted(values, key=key)
