"""Stage 4 Family 2: fixed-plan closure evaluation and the Part 1 vs Part 2 comparison (VALIDATION / STRESS TESTING side).

SYNTHETIC DECK SCENARIO. Nothing here solves or optimizes: it takes a plan that already exists (zone -> object with
`.links`) and asks what survives one additional single-link closure at a time. No re-routing, no re-solving. This module
imports no optimizer (not `allocation`, `robust` or `planning`).

SETS (defined from the world, the named failures and graph reachability only; never from a plan, never by link name):
  candidates  every non-spur link of the world except the named failures (`stress_library`), in world.links order.
  isolating   candidates whose closure leaves the depot unable to reach ANY zone centre (found by reachability). Any plan
              has coverage 0 under them: CATASTROPHIC DEPOT-ISOLATION CASES. Reported; counted as zero in the all-candidate mean.
  optimized   candidates minus isolating. Only the worst-case objective of Part 2 uses this set.

QUANTITIES, all integer cents, D = cents of the summed demand of ALL zones (as the runner does):
  A        = served cents / D
  Cov(L)   = cents of served zones whose route avoids L / D
  worst    = min over the optimized set  (additional result; not a selection criterion)
  mean_opt = sum Cov over the optimized set / |optimized|   (labelled separately; the solver's second tie-break level)
  Metric B = mean_all = sum Cov over ALL candidates / |candidates|   (the agreed Metric B)
Isolating closures contribute 0, so mean_opt and mean_all rank plans identically, but
delta(B_all) = delta(mean_opt) * |optimized| / |candidates|, so the 0.5 pp threshold is applied to B_all ONLY.

COMPARISON INPUTS ARE VALIDATED. Two evaluations are comparable only if they used the same demand total (D), the same candidate
closure IDs and the same optimized closure IDs. Equal counts are not enough: the worst case and the optimized-set mean are taken
over the optimized set, and Metric B over the candidates, so two different sets of the same size would give a meaningless
difference. Each evaluation therefore RETAINS `candidate_ids` and `optimized_ids`, and `compare` refuses a mismatch (as sets;
order does not matter) with a ValueError that names the differing ids. An evaluation without these ids is refused.

COMPARISON (exact rational arithmetic, no float tolerance): Part 2 is eligible iff A1 - A2 <= 2 pp, so exactly 2.00 pp is
eligible; Part 2 is selected iff eligible and delta(B_all) > 0.5 pp STRICTLY (exactly 0.5 is not selected); else Part 1.
"""
from __future__ import annotations
from fractions import Fraction
import networkx as nx
from . import closure as C
from .stress_library import stress_library

TIE_BAND_PP = Fraction(1, 2)     # same values as grid.TIE_BAND_PP / grid.LOSS_LIMIT_PP (a test pins them equal)
LOSS_LIMIT_PP = Fraction(2)


def _cents(x: float) -> int:
    return int(round(x * 100))


def total_cents(demand: dict) -> int:
    return _cents(sum(demand.values()))


def closure_sets(world, graph: nx.Graph, failed_link_ids=()) -> dict:
    """candidates / isolating / optimized, as tuples of link ids in world.links order. `graph` is the network after the failures."""
    cands = tuple(s.link_id for s in stress_library(world, failed_link_ids))
    iso = []
    for lid in cands:
        g = graph.copy()
        g.remove_edges_from([(u, v) for u, v, d in graph.edges(data=True) if d["link_id"] == lid])
        if not C.depot_has_access(world, g):
            iso.append(lid)
    iso_set = set(iso)
    return dict(candidates=cands, isolating=tuple(iso), optimized=tuple(l for l in cands if l not in iso_set))


def surviving_cents(chosen: dict, demand: dict, link_id: str | None) -> int:
    """Cents of served demand whose route does not use `link_id` (None = no closure = baseline)."""
    return sum(_cents(demand[z]) for z, cd in chosen.items() if link_id is None or link_id not in cd.links)


def evaluate_fixed_plan(chosen: dict, demand: dict, sets: dict) -> dict:
    """Evaluate one FIXED plan under every candidate closure, one at a time."""
    D = total_cents(demand)
    cov = {lid: surviving_cents(chosen, demand, lid) for lid in sets["candidates"]}
    opt = [cov[l] for l in sets["optimized"]]
    worst = min(opt) if opt else None
    return dict(
        D_cents=D, baseline_cents=surviving_cents(chosen, demand, None), coverage_cents=cov,
        candidate_ids=tuple(sets["candidates"]), optimized_ids=tuple(sets["optimized"]),
        worst_cents=worst,                                           # None = undefined (empty optimized set), never 0
        worst_links=tuple(l for l in sets["optimized"] if cov[l] == worst) if opt else (),
        sum_all_cents=sum(cov.values()), n_all=len(sets["candidates"]),
        sum_opt_cents=sum(opt), n_opt=len(opt),
        catastrophic_links=tuple(sets["isolating"]),
        catastrophic_count=len(sets["isolating"]))


def fractions(ev: dict) -> dict:
    """Exact fractions of D (0..1) of an evaluation. Labels: baseline = A, mean_all = Metric B, mean_opt = optimized-set mean."""
    D = ev["D_cents"]
    return dict(
        baseline=Fraction(ev["baseline_cents"], D),
        worst=None if ev["worst_cents"] is None else Fraction(ev["worst_cents"], D),
        mean_all=None if not ev["n_all"] else Fraction(ev["sum_all_cents"], D * ev["n_all"]),
        mean_opt=None if not ev["n_opt"] else Fraction(ev["sum_opt_cents"], D * ev["n_opt"]))


def _ids(ev: dict, key: str) -> frozenset:
    if key not in ev:
        raise ValueError(f"evaluation has no {key}; produce it with evaluate_fixed_plan")
    return frozenset(ev[key])


def _diff(a: frozenset, b: frozenset) -> str:
    return f"only in Part 1: {sorted(a - b)}; only in Part 2: {sorted(b - a)}"


def _require_comparable(ev1: dict, ev2: dict) -> None:
    """Refuse to compare evaluations over different demand totals, candidate closures or optimized closures."""
    if ev1["D_cents"] != ev2["D_cents"]:
        raise ValueError("both plans must be evaluated on the same demand total")
    for ev in (ev1, ev2):                                              # each evaluation must be internally consistent
        cands, opt = _ids(ev, "candidate_ids"), _ids(ev, "optimized_ids")
        if not opt <= cands or set(ev["coverage_cents"]) != cands or ev["n_all"] != len(cands) or ev["n_opt"] != len(opt):
            raise ValueError("evaluation is internally inconsistent (ids, coverage keys and counts disagree)")
    c1, c2 = _ids(ev1, "candidate_ids"), _ids(ev2, "candidate_ids")
    if c1 != c2:
        raise ValueError("the evaluations use different candidate closure sets (" + _diff(c1, c2) + ")")
    o1, o2 = _ids(ev1, "optimized_ids"), _ids(ev2, "optimized_ids")
    if o1 != o2:
        raise ValueError("the evaluations use different optimized closure sets (" + _diff(o1, o2) + ")")


def compare(ev1: dict, ev2: dict) -> dict:
    """Part 1 vs Part 2 on exact rationals. See the module docstring for the rule; the 0.5 pp threshold uses the all-candidate mean."""
    _require_comparable(ev1, ev2)
    if ev1["n_all"] == 0:
        return dict(outcome="not_comparable", reason="no candidate closures; Metric B undefined")
    f1, f2 = fractions(ev1), fractions(ev2)
    dA = (f2["baseline"] - f1["baseline"]) * 100                       # pp
    dB_all = (f2["mean_all"] - f1["mean_all"]) * 100                   # pp, the agreed Metric B scale
    dB_opt = None if f1["mean_opt"] is None else (f2["mean_opt"] - f1["mean_opt"]) * 100   # pp, labelled optimized-set scale
    dW = None if f1["worst"] is None else (f2["worst"] - f1["worst"]) * 100
    eligible = dA >= -LOSS_LIMIT_PP
    selected = eligible and dB_all > TIE_BAND_PP
    return dict(outcome="part2_selected" if selected else "part1_selected", part2_eligible=eligible,
                A_diff_pp=dA, B_all_diff_pp=dB_all, B_opt_diff_pp=dB_opt, worst_diff_pp=dW,
                catastrophic_cases=dict(part1=ev1["catastrophic_count"], part2=ev2["catastrophic_count"]),
                threshold_scale="Metric B over ALL candidate closures (isolating closures count as 0)")
