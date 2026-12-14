"""Generic CSP and backtracking search (Ch. 6), with optional MRV and forward checking.

Both planner stages subclass CSP and override consistent(), value_checker()
and order_values().
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass


@dataclass
class SearchStats:
    nodes: int = 0          # number of variable=value assignments tried
    backtracks: int = 0     # number of times a variable ran out of values
    pruned: int = 0         # values removed by forward checking
    seconds: float = 0.0
    hit_limit: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


class SearchLimit(Exception):
    """Raised when the node or time budget is exhausted."""


class CSP:
    def __init__(self, variables: list, domains: dict):
        self.variables = list(variables)
        self.domains = {v: list(domains[v]) for v in self.variables}

    def consistent(self, assignment: dict) -> bool:
        return True

    def value_checker(self, assignment: dict):
        """Return ok(var, value) for forward checking (default: full check)."""
        def ok(var, value):
            assignment[var] = value
            try:
                return self.consistent(assignment)
            finally:
                del assignment[var]
        return ok

    def order_values(self, var, values: list, assignment: dict) -> list:
        return list(values)


def backtracking_search(csp: CSP, mrv: bool = True, forward_checking: bool = True,
                        node_limit: int = 500_000, time_limit: float | None = 60.0):
    """Return (solution or None, stats); stats.hit_limit marks a timeout."""
    stats = SearchStats()
    start = time.perf_counter()
    assignment: dict = {}

    def select_variable(domains):
        unassigned = [v for v in csp.variables if v not in assignment]
        if mrv:
            return min(unassigned, key=lambda v: len(domains[v]))  # ties -> earliest variable
        return unassigned[0]

    def forward_check(domains):
        ok = csp.value_checker(assignment)
        new_domains = dict(domains)
        for v in csp.variables:
            if v in assignment:
                continue
            kept = [x for x in domains[v] if ok(v, x)]
            stats.pruned += len(domains[v]) - len(kept)
            if not kept:
                return None  # some slot has no options left -> dead end
            new_domains[v] = kept
        return new_domains

    def recurse(domains):
        if len(assignment) == len(csp.variables):
            return dict(assignment)
        var = select_variable(domains)
        for value in csp.order_values(var, domains[var], assignment):
            stats.nodes += 1
            if stats.nodes > node_limit or (time_limit and time.perf_counter() - start > time_limit):
                raise SearchLimit
            assignment[var] = value
            if csp.consistent(assignment):
                next_domains = forward_check(domains) if forward_checking else domains
                if next_domains is not None:
                    result = recurse(next_domains)
                    if result is not None:
                        return result
            del assignment[var]  # undo and try the next value
        stats.backtracks += 1
        return None

    try:
        initial = {v: list(csp.domains[v]) for v in csp.variables}
        if any(not d for d in initial.values()):
            solution = None
        else:
            solution = recurse(initial)
    except SearchLimit:
        solution = None
        stats.hit_limit = True
    stats.seconds = time.perf_counter() - start
    return solution, stats
