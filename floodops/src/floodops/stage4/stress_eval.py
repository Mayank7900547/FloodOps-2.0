"""Stage 4, Family 2: fixed-plan closure evaluation and the Part 2 vs Part 1 arithmetic (VALIDATION / STRESS-TESTING side).

SYNTHETIC DECK SCENARIO tooling. This module evaluates plans that are HELD FIXED: nothing is re-routed, re-solved or
optimized. It imports no optimizer (no allocation, robust, planning, runner or ortools); a test enforces that. It does not
select a plan at runtime and is not a policy hook: `compare_part2_to_part1` is the agreed provisional rule written as
exact arithmetic, nothing more.

SETS (after the two named failures; flood closures are off in Family 2):
  candidates  every non-spur link except the named failures, in world.links order (`stress_library`): 14 on this world, 12
              existing links plus 2 synthetic detours. The all-candidate mean (Metric B) is over all of them.
  isolating   candidates whose removal leaves the depot unable to reach ANY zone centre, found by graph reachability
              (`closure.depot_has_access`), never by link name. Reported as CATASTROPHIC DEPOT-ISOLATION cases: no plan can
              mitigate them, any plan has coverage 0 under them, and they still count as zero in the all-candidate mean.
  optimized   candidates minus isolating (13 on this world). Only the worst-case objective uses it; the optimized-set mean is a
              separately labelled quantity, never the 0.5 pp selection scale.

QUANTITIES, all in integer cents with D = cents of the summed demand of all six zones, as the runner does:
  A = served cents / D.   Cov(L) = cents of served zones whose route avoids L / D.
  worst case = min over the optimized set (an additional result, not a selection criterion).
  optimized-set mean = sum over optimized Cov / (M*D).   Metric B (all-candidate mean) = sum over candidates Cov / (N*D).
Because isolating closures contribute 0 to every plan, the two means rank plans identically but
delta(B_all) = delta(optimized mean) * M / N.

COMPARABILITY (decision 2026-12-09; behaviour unchanged, now explicit and tested). `compare_part2_to_part1` refuses two
evaluations unless they have the same total demand cents, the same candidate closure ids and the same optimized closure ids.
Equal counts are not enough. The ids are compared as ORDERED tuples, in `world.links` order: `closure_sets` always returns that
order, so a pair built the normal way always matches, and the SAME ids in a DIFFERENT order are refused, with a message that
says so. Order-insensitive comparison was considered and not adopted for now. The refusal names the ids that differ.

COMPARISON (exact rational arithmetic, no float tolerance): Part 2 is eligible iff A2 - A1 >= -2 pp (exactly 2.00 is still
eligible); Part 2 is selected iff eligible AND delta(B_all) > 0.5 pp (strictly: exactly 0.5 is not selected); otherwise
Part 1. The 2 pp and 0.5 pp values are provisional (`grid.LOSS_LIMIT_PP`, `grid.TIE_BAND_PP`).
"""
from __future__ import annotations
from dataclasses import dataclass
from fractions import Fraction
import networkx as nx
from . import closure as C
from . import grid as G
from .stress_library import StressLink, stress_library
from ..world.model import World

CATASTROPHIC = "catastrophic_depot_isolation"


def cents(x: float) -> int:
    """Same rule as `allocation._cents` (a test pins parity); duplicated so this module imports no optimizer."""
    return int(round(x * 100))


@dataclass(frozen=True)
class ClosureSets:
    candidates: tuple          # tuple[StressLink] in world.links order
    isolating: tuple           # link ids (catastrophic depot-isolation cases)
    optimized: tuple           # link ids: candidates minus isolating

    def __post_init__(self):
        ids = [s.link_id for s in self.candidates]
        iso, opt = set(self.isolating), set(self.optimized)
        if len(set(ids)) != len(ids) or len(iso) != len(self.isolating) or len(opt) != len(self.optimized):
            raise ValueError("closure sets must not contain duplicates")
        if not iso <= set(ids) or not opt <= set(ids):
            raise ValueError("isolating and optimized closures must be candidates")
        if iso & opt or iso | opt != set(ids):
            raise ValueError("optimized must be exactly the candidates minus the isolating closures")

    @property
    def candidate_ids(self) -> tuple:
        return tuple(s.link_id for s in self.candidates)

    @property
    def existing_candidate_ids(self) -> tuple:
        return tuple(s.link_id for s in self.candidates if s.kind == "existing")

    @property
    def optimized_existing_ids(self) -> tuple:
        ex = set(self.existing_candidate_ids)
        return tuple(l for l in self.optimized if l in ex)


def closure_sets(world: World, graph: nx.Graph, failed_link_ids) -> ClosureSets:
    """Candidate, isolating and optimized closure sets for the network `graph` (the post-failure road network)."""
    candidates = stress_library(world, failed_link_ids)
    edge_of = {d["link_id"]: (u, v) for u, v, d in graph.edges(data=True)}
    isolating = []
    for s in candidates:
        if s.link_id not in edge_of:
            raise ValueError(f"candidate link {s.link_id!r} is not an open edge of the given network")
        g = graph.copy()
        g.remove_edge(*edge_of[s.link_id])
        if not C.depot_has_access(world, g):
            isolating.append(s.link_id)
    iso = set(isolating)
    return ClosureSets(candidates, tuple(isolating), tuple(s.link_id for s in candidates if s.link_id not in iso))


def fixed_plan_coverage_cents(chosen: dict, demand: dict, closed_link: str) -> int:
    """Surviving demand cents of a FIXED plan when one more link closes: a served zone survives iff its route avoids the link.
    Nothing is re-routed. A closure only removes links, so surviving routes keep their travel times."""
    return sum(cents(demand[z]) for z, cand in chosen.items() if closed_link not in cand.links)


def _mean(total_cents: int, n: int, D: int):
    return Fraction(total_cents, n * D) if n else None


@dataclass(frozen=True)
class PlanEvaluation:
    baseline_cents: int
    total_demand_cents: int
    coverage_cents: dict                 # candidate link id -> surviving cents (fixed plan)
    sets: ClosureSets
    worst_case_cents: object             # int, or None when the optimized set is empty
    worst_case_links: tuple              # every optimized link attaining the worst case
    optimized_sum_cents: int
    optimized_mean: object               # Fraction | None  (labelled: optimized-set mean, NOT the selection scale)
    metric_b_all: object                 # Fraction | None  (agreed Metric B: all-candidate mean; the selection scale)
    metric_b_existing: object            # Fraction | None  (sensitivity: existing candidates only)
    worst_case_existing_cents: object
    optimized_mean_existing: object

    @property
    def A(self) -> Fraction:
        return Fraction(self.baseline_cents, self.total_demand_cents)

    @property
    def catastrophic_cases(self) -> dict:
        return {l: self.coverage_cents[l] for l in self.sets.isolating}

    def as_dict(self) -> dict:
        f = lambda q: None if q is None else round(float(q), 6)
        D = self.total_demand_cents
        return dict(
            family="F2", label="SYNTHETIC DECK SCENARIO",
            baseline_cents=self.baseline_cents, total_demand_cents=D, A=f(self.A),
            candidates=len(self.sets.candidates), optimized_set=len(self.sets.optimized),
            worst_case_coverage=None if self.worst_case_cents is None else round(self.worst_case_cents / D, 6),
            worst_case_cents=self.worst_case_cents, worst_case_links=list(self.worst_case_links),
            optimized_set_mean=f(self.optimized_mean), metric_b_all_candidates=f(self.metric_b_all),
            metric_b_existing_candidates=f(self.metric_b_existing),
            worst_case_existing_coverage=None if self.worst_case_existing_cents is None else round(self.worst_case_existing_cents / D, 6),
            optimized_set_mean_existing=f(self.optimized_mean_existing),
            catastrophic_depot_isolation_cases={l: dict(kind=CATASTROPHIC, coverage_cents=c) for l, c in self.catastrophic_cases.items()},
            coverage_cents_by_closure=dict(self.coverage_cents))


def evaluate_plan(chosen: dict, demand: dict, sets: ClosureSets) -> PlanEvaluation:
    """Evaluate one FIXED plan (zone -> Candidate with `.links`) over the closure sets."""
    D = cents(sum(demand.values()))
    if D <= 0:
        raise ValueError("total demand must be positive")
    base = sum(cents(demand[z]) for z in chosen)
    cov = {l: fixed_plan_coverage_cents(chosen, demand, l) for l in sets.candidate_ids}
    opt = sets.optimized
    worst = min((cov[l] for l in opt), default=None)
    worst_links = tuple(l for l in opt if cov[l] == worst) if opt else ()
    opt_ex = sets.optimized_existing_ids
    return PlanEvaluation(
        baseline_cents=base, total_demand_cents=D, coverage_cents=cov, sets=sets,
        worst_case_cents=worst, worst_case_links=worst_links,
        optimized_sum_cents=sum(cov[l] for l in opt),
        optimized_mean=_mean(sum(cov[l] for l in opt), len(opt), D),
        metric_b_all=_mean(sum(cov.values()), len(cov), D),
        metric_b_existing=_mean(sum(cov[l] for l in sets.existing_candidate_ids), len(sets.existing_candidate_ids), D),
        worst_case_existing_cents=min((cov[l] for l in opt_ex), default=None),
        optimized_mean_existing=_mean(sum(cov[l] for l in opt_ex), len(opt_ex), D))


def risk_weighted_coverage(ev: PlanEvaluation, risk_by_link: dict) -> dict:
    """RISK-WEIGHTED stress coverage of one evaluated fixed plan (REPORTED BESIDE Metric B; never a selection criterion).

    Metric B averages Cov(L) over the candidate closures with EQUAL weights. This weights each candidate closure L by the ML engine's
    estimated probability that L is flood-blocked (a SIMULATOR-BASED estimate, `link_risk.py`):
        value = ( sum_L risk(L) * Cov(L) ) / ( D * sum_L risk(L) )      over ALL candidate closures (isolating ones count as 0)
    Exact rational arithmetic (the risks are taken as exact decimals). With equal risks it equals Metric B. `risk_by_link` must hold a
    risk in [0, 1] for EVERY candidate closure (ids that are not candidates are ignored); a missing risk is refused, never defaulted.
    value is None (undefined, never 0) when the risks sum to 0. The agreed Part 1 vs Part 2 rule (`compare_part2_to_part1`) does
    not use this figure."""
    cands = tuple(ev.sets.candidate_ids)
    missing = sorted(set(cands) - set(risk_by_link))
    if missing:
        raise ValueError(f"no risk given for candidate closure(s): {missing}")
    w = {}
    for lid in cands:
        r = risk_by_link[lid]
        if isinstance(r, bool) or not isinstance(r, (int, float)) or r != r or not 0 <= r <= 1:
            raise ValueError(f"risk for {lid!r} must be a number in [0, 1]; got {r!r}")
        w[lid] = Fraction(str(r))
    total = sum(w.values())
    value = None if total == 0 else sum(w[l] * ev.coverage_cents[l] for l in cands) / (ev.total_demand_cents * total)
    return dict(value=value, weight_total=total, closures=len(cands),
                label="risk-weighted stress coverage (SIMULATOR-BASED ML risks; reported beside Metric B; not a selection criterion)")


def require_same_situation(p1: PlanEvaluation, p2: PlanEvaluation) -> None:
    """Refuse to compare evaluations over a different demand total, candidate closure ids or optimized closure ids.

    Ids are compared as ordered tuples (see COMPARABILITY in the module docstring)."""
    if p1.total_demand_cents != p2.total_demand_cents:
        raise ValueError("both plans must be evaluated over the same demand (total demand cents differ)")
    for what, a, b in (("candidate closure ids", tuple(p1.sets.candidate_ids), tuple(p2.sets.candidate_ids)),
                       ("optimized closure ids", tuple(p1.sets.optimized), tuple(p2.sets.optimized))):
        if a == b:
            continue
        if sorted(a) == sorted(b):
            raise ValueError(f"both plans must use the same {what} in the same order (same ids, different order)")
        raise ValueError(f"both plans must be evaluated over the same {what} "
                         f"(only in Part 1: {sorted(set(a) - set(b))}; only in Part 2: {sorted(set(b) - set(a))})")


def compare_part2_to_part1(p1: PlanEvaluation, p2: PlanEvaluation) -> dict:
    """The agreed provisional Part 2 vs Part 1 rule as exact arithmetic (not a runtime policy hook)."""
    require_same_situation(p1, p2)
    loss_pp, tie_pp = Fraction(str(G.LOSS_LIMIT_PP)), Fraction(str(G.TIE_BAND_PP))
    out = dict(family="F2", label="SYNTHETIC DECK SCENARIO", provisional_values_pp=dict(loss_limit=float(loss_pp), tie_band=float(tie_pp)),
               candidates=len(p1.sets.candidates), optimized_set=len(p1.sets.optimized),
               catastrophic_depot_isolation_links=list(p1.sets.isolating))
    if p1.metric_b_all is None:
        return dict(out, selected=None, reason="undefined: no stress candidates, Metric B cannot be computed")
    dA = (p2.A - p1.A) * 100
    dB_all = (p2.metric_b_all - p1.metric_b_all) * 100
    eligible = dA >= -loss_pp
    selected = "part2" if (eligible and dB_all > tie_pp) else "part1"
    why = ("Part 2 selected: eligible (delta A >= -loss limit) and delta B (all-candidate mean) strictly above the tie band"
           if selected == "part2" else
           "Part 1 selected: Part 2 is not eligible (baseline coverage more than the loss limit below Part 1)" if not eligible else
           "Part 1 selected: delta B (all-candidate mean) is not strictly above the tie band")
    dB_opt = None if p1.optimized_mean is None else (p2.optimized_mean - p1.optimized_mean) * 100
    dWorst = None if p1.worst_case_cents is None else Fraction(p2.worst_case_cents - p1.worst_case_cents, p1.total_demand_cents) * 100
    f = lambda q: None if q is None else float(q)
    return dict(out, selected=selected, part2_eligible=eligible, reason=why,
                A1=f(p1.A), A2=f(p2.A), delta_A_pp=f(dA),
                B_all_1=f(p1.metric_b_all), B_all_2=f(p2.metric_b_all), delta_B_all_pp=f(dB_all),
                selection_scale="delta_B_all_pp (all-candidate mean); delta_B_optimized_set_pp is a separate label",
                delta_B_optimized_set_pp=f(dB_opt), delta_worst_case_pp=f(dWorst),
                worst_case_1=None if p1.worst_case_cents is None else p1.worst_case_cents / p1.total_demand_cents,
                worst_case_2=None if p2.worst_case_cents is None else p2.worst_case_cents / p2.total_demand_cents,
                catastrophic_cases_1=len(p1.sets.isolating), catastrophic_cases_2=len(p2.sets.isolating),
                exact=dict(delta_A_pp=str(dA), delta_B_all_pp=str(dB_all), delta_B_optimized_set_pp=None if dB_opt is None else str(dB_opt)))
