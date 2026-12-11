"""Allocation of indivisible response units to zones (contract: docs/STAGE4_CONTRACT.md).

RESOURCE MODEL (one unambiguous rule, tested):
  * a unit is indivisible and goes WHOLE to exactly one zone (one unit's capacity is never split);
  * a zone MAY receive several units, and their capacities POOL for that zone;
  * a zone is served all-or-nothing: it needs ceil(demand / c) units (at least 1);
  * c = D_ref / divisor is a calibration convention for SIMULATED demand capacity, not people or vehicles.
CP-SAT is the solver of record; brute_force() is an independent oracle used by the tests.
"""
from __future__ import annotations
import math
from dataclasses import dataclass
from itertools import product
from ortools.sat.python import cp_model

TIME_LIMIT_S = 10.0
W_B, W_A, W_T = 10**12, 10**6, 10          # lexicographic weights: B, then A (cents), then time (x100 min); then units


@dataclass(frozen=True)
class Candidate:
    zone: str
    route: tuple[str, ...]
    links: frozenset
    minutes: float


def units_needed(demand: float, c: float) -> int:
    return max(1, math.ceil(demand / c - 1e-9))


def _cents(x: float) -> int:
    return int(round(x * 100))


def plan_key(chosen: dict, demand: dict, c: float, exposure: dict | None = None):
    """Lexicographic score (higher better): (B-term, A cents, -time, -units). Same function scores both solvers."""
    b = sum(_cents(demand[z]) * exposure[(z, cand.route)] for z, cand in chosen.items()) if exposure else 0
    a = sum(_cents(demand[z]) for z in chosen)
    t = sum(round(cand.minutes * 100) for cand in chosen.values())
    u = sum(units_needed(demand[z], c) for z in chosen)
    return (b, a, -t, -u)


def solve(cands: dict[str, list[Candidate]], demand: dict, c: float, units: int,
          exposure: dict | None = None, min_cents: int | None = None):
    """Return (status, chosen{zone: Candidate}). exposure[(zone, route)] = number of stress cases the route survives."""
    m = cp_model.CpModel()
    x = {(z, i): m.NewBoolVar(f"x_{z}_{i}") for z, cs in cands.items() for i in range(len(cs))}
    for z, cs in cands.items():
        if cs:
            m.Add(sum(x[(z, i)] for i in range(len(cs))) <= 1)
    need = {z: units_needed(demand[z], c) for z in cands}
    m.Add(sum(need[z] * x[(z, i)] for z, cs in cands.items() for i in range(len(cs))) <= units)
    if min_cents is not None:
        m.Add(sum(_cents(demand[z]) * x[(z, i)] for z, cs in cands.items() for i in range(len(cs))) >= min_cents)
    terms = []
    for z, cs in cands.items():
        for i, cd in enumerate(cs):
            b = _cents(demand[z]) * exposure[(z, cd.route)] if exposure else 0
            terms.append((W_B * b + W_A * _cents(demand[z]) - W_T * round(cd.minutes * 100) - need[z]) * x[(z, i)])
    m.Maximize(sum(terms))
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = TIME_LIMIT_S
    s.parameters.num_workers = 1
    s.parameters.random_seed = 0
    st = s.Solve(m)
    if st == cp_model.OPTIMAL:
        status = "solved_optimal"
    elif st == cp_model.FEASIBLE:
        status = "solved_feasible"
    else:
        return "solver_failure", {}
    chosen = {z: cs[i] for z, cs in cands.items() for i in range(len(cs)) if s.Value(x[(z, i)]) == 1}
    return status, chosen


def brute_force(cands: dict[str, list[Candidate]], demand: dict, c: float, units: int,
                exposure: dict | None = None, min_cents: int | None = None):
    """Independent oracle: enumerate every zone-subset x route choice. Returns best plan_key (or None)."""
    zones = list(cands)
    opts = [[None] + list(cands[z]) for z in zones]
    best = None
    for pick in product(*opts):
        chosen = {z: p for z, p in zip(zones, pick) if p is not None}
        if sum(units_needed(demand[z], c) for z in chosen) > units:
            continue
        if min_cents is not None and sum(_cents(demand[z]) for z in chosen) < min_cents:
            continue
        k = plan_key(chosen, demand, c, exposure)
        if best is None or k > best:
            best = k
    return best
