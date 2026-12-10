"""Stage 4 Family 2: max-min robust plan selection for Plan B Part 2 (OPTIMIZATION engine; SYNTHETIC DECK SCENARIO).

Chooses at most one route per zone from the candidate routes, under: units <= available and baseline cents >= min_cents.
The plan is scored on a FIXED-PLAN basis: for each closure L in `optimized_links` a served zone keeps its demand iff L is not on
its route. Nothing is re-routed or re-solved under a closure; the closure set is an INPUT (this module does not define it).

Lexicographic objective (all integer cents), solved as staged CP-SAT problems, each fixing the previous optimum (no weights):
  1 maximize worst-case coverage over `optimized_links`
  2 maximize the sum over `optimized_links` of coverage (ranks plans exactly like the optimized-set mean and the all-candidate mean)
  3 maximize baseline coverage A
  4 minimize total route minutes (x100, rounded)
  5 minimize units used
  6 final tie-break: over zones in sorted id order, the lexicographically smallest route; an unserved zone sorts AFTER any route.
status is solved_optimal only if every stage was optimal. `brute_force_robust` is an independent oracle using the same key.
"""
from __future__ import annotations
from dataclasses import dataclass
from itertools import product
from ortools.sat.python import cp_model
from .allocation import Candidate, units_needed, _cents, TIME_LIMIT_S


@dataclass(frozen=True)
class RobustObjective:
    worst_cents: int
    sum_cents: int            # sum over the optimized set (NOT divided; labelled optimized-set quantity)
    baseline_cents: int
    minutes_x100: int
    units: int


def _rank_tables(cands):
    """zone -> {route: rank}; routes ordered lexicographically; unserved rank = len(routes) (after every route)."""
    return {z: ({cd.route: i for i, cd in enumerate(sorted(cs, key=lambda c: c.route))}, len(cs)) for z, cs in cands.items()}


def _key(chosen, cands, demand, c, opt_links):
    cov = [sum(_cents(demand[z]) for z, cd in chosen.items() if l not in cd.links) for l in opt_links]
    ranks = _rank_tables(cands)
    tie = tuple(-(ranks[z][0][chosen[z].route] if z in chosen else ranks[z][1]) for z in sorted(cands))
    return (min(cov), sum(cov), sum(_cents(demand[z]) for z in chosen), -sum(round(cd.minutes * 100) for cd in chosen.values()),
            -sum(units_needed(demand[z], c) for z in chosen), tie)


def brute_force_robust(cands: dict, demand: dict, c: float, units: int, opt_links, min_cents: int = 0):
    """Independent oracle: (best key, chosen) over every zone-subset x route choice. None if nothing is feasible."""
    zones = sorted(cands)
    best = None
    for pick in product(*[[None] + list(cands[z]) for z in zones]):
        chosen = {z: p for z, p in zip(zones, pick) if p is not None}
        if sum(units_needed(demand[z], c) for z in chosen) > units:
            continue
        if sum(_cents(demand[z]) for z in chosen) < min_cents:
            continue
        k = _key(chosen, cands, demand, c, opt_links)
        if best is None or k > best[0]:
            best = (k, chosen)
    return best


def solve_robust(cands: dict, demand: dict, c: float, units: int, optimized_links, min_cents: int = 0):
    """Return (status, chosen, RobustObjective | None). status: solved_optimal | solved_feasible | solver_failure | undefined.
    `undefined` = the optimized set is empty, so worst-case coverage has no value (never reported as 0)."""
    opt = tuple(optimized_links)
    if not opt:
        return "undefined", {}, None
    m = cp_model.CpModel()
    zones = sorted(cands)
    x = {(z, i): m.NewBoolVar(f"x_{z}_{i}") for z in zones for i in range(len(cands[z]))}
    items = [(z, i, cd) for z in zones for i, cd in enumerate(cands[z])]
    for z in zones:
        if cands[z]:
            m.Add(sum(x[(z, i)] for i in range(len(cands[z]))) <= 1)
    need = {z: units_needed(demand[z], c) for z in zones}
    cc = {z: _cents(demand[z]) for z in zones}
    m.Add(sum(need[z] * x[(z, i)] for z, i, _ in items) <= units)
    m.Add(sum(cc[z] * x[(z, i)] for z, i, _ in items) >= min_cents)
    cov = {l: sum(cc[z] * x[(z, i)] for z, i, cd in items if l not in cd.links) for l in opt}
    D = sum(cc.values())
    W = m.NewIntVar(0, D, "worst")
    for l in opt:
        m.Add(W <= cov[l])
    base = sum(cc[z] * x[(z, i)] for z, i, _ in items)
    tmin = sum(round(cd.minutes * 100) * x[(z, i)] for z, i, cd in items)
    uns = sum(need[z] * x[(z, i)] for z, i, _ in items)
    ranks = _rank_tables(cands)
    zrank = {z: sum(ranks[z][0][cd.route] * x[(z, i)] for i, cd in enumerate(cands[z]))
                + ranks[z][1] * (1 - sum(x[(z, i)] for i in range(len(cands[z])))) for z in zones}
    stages = [("max", W), ("max", sum(cov.values())), ("max", base), ("min", tmin), ("min", uns)] + \
             [("min", zrank[z]) for z in zones]
    all_optimal, solver = True, None
    for sense, expr in stages:
        (m.Maximize if sense == "max" else m.Minimize)(expr)
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = TIME_LIMIT_S
        solver.parameters.num_workers = 1
        solver.parameters.random_seed = 0
        st = solver.Solve(m)
        if st == cp_model.FEASIBLE:
            all_optimal = False
        elif st != cp_model.OPTIMAL:
            return "solver_failure", {}, None
        v = int(round(solver.ObjectiveValue()))
        m.Add(expr >= v) if sense == "max" else m.Add(expr <= v)
    chosen = {z: cands[z][i] for z in zones for i in range(len(cands[z])) if solver.Value(x[(z, i)]) == 1}
    k = _key(chosen, cands, demand, c, opt)
    obj = RobustObjective(k[0], k[1], k[2], -k[3], -k[4])
    return ("solved_optimal" if all_optimal else "solved_feasible"), chosen, obj
