"""Stage 4, Family 2: the Plan B Part 2 solver (OPTIMIZATION engine).

WHAT IT DECIDES. Among plans on the network after the two named failures, choose the plan that is most robust to ONE
ADDITIONAL link closure, evaluated on the plan held FIXED (a closure only removes links: nothing is re-routed or re-solved).
`closures` is an INPUT: the optimizer does not define the stress set (`stress_eval.closure_sets` does, on the
validation/stress side). Only the non-depot-isolating closures are passed in (the "optimized set").

FEASIBILITY. units used <= units available; at most one candidate route per zone; a zone is served all-or-nothing
(`allocation.units_needed`); baseline coverage cents >= `min_cents` (the 2 pp loss cap against Plan B Part 1, computed by
the caller with exact rational arithmetic).

LEXICOGRAPHIC OBJECTIVE (approved; every level is an integer, in cents or hundredths of a minute):
  1. maximize worst-case coverage over the closures (min over the optimized set of the surviving demand cents);
  2. maximize the summed coverage over the optimized set (ranks plans exactly as the optimized-set mean does);
  3. maximize baseline coverage A (cents);
  4. minimize total route minutes (rounded to 0.01 min, as `allocation.plan_key`);
  5. minimize total units used;
  6. final tie-break: over zones in sorted id order, prefer the lexicographically smallest route (a tuple of node ids);
     a zone left unserved sorts AFTER any route. Routes of one zone are distinct, so the final plan is unique.
Solved as six CP-SAT stages, each fixing the previous optimum, so no weights can overflow. The status is `solved_optimal`
only if EVERY stage was proven optimal. `brute_force_robust` is an independent oracle used by the tests; it enumerates every
zone-subset x route choice and applies the same key.

NOT HERE: the stress set definition, fixed-plan evaluation, the Part 1 vs Part 2 comparison (all `stress_eval.py`), the
Plan B Part 1 plan (`planning.py`), adaptation, gates, policy, runner, sweep. `allocation.py` is untouched and unchanged.
"""
from __future__ import annotations
from itertools import product
from ortools.sat.python import cp_model
from .allocation import Candidate, units_needed, _cents, TIME_LIMIT_S

TIE_BREAK_LEVELS = ("worst_case_cents", "optimized_sum_cents", "baseline_cents", "minutes_x100", "units_used", "tie_rank")


def route_ranks(cands: dict[str, list[Candidate]]) -> dict[str, list[int]]:
    """zone -> rank of each candidate by lexicographic route (0 = smallest). An unserved zone has rank len(candidates)."""
    out = {}
    for z, cs in cands.items():
        order = sorted(range(len(cs)), key=lambda i: cs[i].route)
        r = [0] * len(cs)
        for rank, i in enumerate(order):
            r[i] = rank
        out[z] = r
    return out


def robust_key(chosen: dict[str, Candidate], cands: dict[str, list[Candidate]], demand: dict, c: float, closures) -> tuple:
    """Lexicographic score of a plan (higher is better). Used by the brute-force oracle and by the tests."""
    cov = [sum(_cents(demand[z]) for z, cd in chosen.items() if lk not in cd.links) for lk in closures]
    ranks = route_ranks(cands)
    tie = tuple(-(ranks[z][cands[z].index(chosen[z])] if z in chosen else len(cands[z])) for z in sorted(cands))
    return (min(cov), sum(cov), sum(_cents(demand[z]) for z in chosen),
            -sum(round(cd.minutes * 100) for cd in chosen.values()),
            -sum(units_needed(demand[z], c) for z in chosen), tie)


def brute_force_robust(cands: dict[str, list[Candidate]], demand: dict, c: float, units: int, closures, min_cents: int):
    """Independent oracle: (best key, best plan) over every zone-subset x route choice, or (None, None) if infeasible."""
    zones = sorted(cands)
    opts = [[None] + list(cands[z]) for z in zones]
    best_key, best = None, None
    for pick in product(*opts):
        chosen = {z: p for z, p in zip(zones, pick) if p is not None}
        if sum(units_needed(demand[z], c) for z in chosen) > units:
            continue
        if sum(_cents(demand[z]) for z in chosen) < min_cents:
            continue
        k = robust_key(chosen, cands, demand, c, closures)
        if best_key is None or k > best_key:
            best_key, best = k, chosen
    return best_key, best


def solve_robust(cands: dict[str, list[Candidate]], demand: dict, c: float, units: int, closures, min_cents: int):
    """Return (status, chosen{zone: Candidate}, stages{level: optimum}).

    `cands` holds only eligible zones. `closures` must be non-empty (the caller reports "undefined" otherwise)."""
    closures = tuple(closures)
    if not closures:
        raise ValueError("solve_robust needs at least one closure; an empty optimized set is 'undefined', handled by the caller")
    zones = sorted(cands)
    need = {z: units_needed(demand[z], c) for z in zones}
    ranks = route_ranks(cands)
    base = max((len(cands[z]) for z in zones), default=0) + 1

    def build(fixed):
        m = cp_model.CpModel()
        x = {(z, i): m.NewBoolVar(f"x_{z}_{i}") for z in zones for i in range(len(cands[z]))}
        def S(f):
            return sum(f(z, i) * x[(z, i)] for z in zones for i in range(len(cands[z])))
        for z in zones:
            m.Add(sum(x[(z, i)] for i in range(len(cands[z]))) <= 1)
        m.Add(S(lambda z, i: need[z]) <= units)
        m.Add(S(lambda z, i: _cents(demand[z])) >= min_cents)
        cov = {lk: S(lambda z, i, lk=lk: 0 if lk in cands[z][i].links else _cents(demand[z])) for lk in closures}
        exprs = dict(
            sum_cov=sum(cov.values()),
            A=S(lambda z, i: _cents(demand[z])),
            T=S(lambda z, i: round(cands[z][i].minutes * 100)),
            U=S(lambda z, i: need[z]),
            R=sum(base ** (len(zones) - 1 - k) * (S_rank(z, ranks, cands, x, base)) for k, z in enumerate(zones)))
        for kind, key, val in fixed:
            if kind == "cov_ge":
                for lk in closures:
                    m.Add(cov[lk] >= val)
            else:
                m.Add(exprs[key] == val)
        return m, x, cov, exprs

    def run(m, objective, maximize):
        (m.Maximize if maximize else m.Minimize)(objective)
        s = cp_model.CpSolver()
        s.parameters.max_time_in_seconds = TIME_LIMIT_S
        s.parameters.num_workers = 1
        s.parameters.random_seed = 0
        return s, s.Solve(m)

    fixed, stages, proven = [], {}, True
    # stage 1: worst case (auxiliary variable w <= every closure's surviving coverage)
    m, x, cov, ex = build(fixed)
    total = sum(_cents(demand[z]) for z in zones)
    w = m.NewIntVar(0, max(total, 0), "w")
    for lk in closures:
        m.Add(w <= cov[lk])
    s, st = run(m, w, True)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return "solver_failure", {}, {}
    proven &= st == cp_model.OPTIMAL
    stages["worst_case_cents"] = int(round(s.ObjectiveValue()))
    fixed.append(("cov_ge", None, stages["worst_case_cents"]))
    plan = [("optimized_sum_cents", "sum_cov", True), ("baseline_cents", "A", True), ("minutes_x100", "T", False),
            ("units_used", "U", False), ("tie_rank", "R", False)]
    last = None
    for name, key, maximize in plan:
        m, x, cov, ex = build(fixed)
        s, st = run(m, ex[key], maximize)
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return "solver_failure", {}, {}
        proven &= st == cp_model.OPTIMAL
        stages[name] = int(round(s.ObjectiveValue()))
        fixed.append(("eq", key, stages[name]))
        last = (s, x)
    s, x = last
    chosen = {z: cands[z][i] for z in zones for i in range(len(cands[z])) if s.Value(x[(z, i)]) == 1}
    return ("solved_optimal" if proven else "solved_feasible"), chosen, stages


def S_rank(z, ranks, cands, x, base):
    """rank of zone z's choice: route rank when served, len(candidates) when unserved (sorts after any route)."""
    n = len(cands[z])
    return sum(ranks[z][i] * x[(z, i)] for i in range(n)) + n * (1 - sum(x[(z, i)] for i in range(n)))
