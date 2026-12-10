"""Stage 4, Family 2: the V1-V6 sequence checks (SYNTHETIC DECK SCENARIO).

Question answered: did the deck's story actually happen in this scenario?
  Plan A -> first failure -> Adapted Plan A -> second failure -> Plan B.

Every verdict is RECOMPUTED from the scenario inputs (the world, the two named failures, T) and from the plans handed
in. Nothing is hardcoded: not the failed links, not the event order, not the outcomes. The order comes only from the
position of the ids in `scenario.failed_link_ids` (position 0 = first failure event, position 1 = second); the ids
themselves never define which event comes first.

  V1  Plan A is valid on the baseline network (serves at least one zone; every route valid).
  V2  After the first failure, Plan A is invalid for at least one zone AND valid for at least one (partial adaptation).
  V3  Adapted Plan A is valid after the first failure (serves at least one zone; every route valid).
  V4  After the second failure, Adapted Plan A is invalid for at least one previously served zone.
  V5  After both failures, at least one zone is reachable from the depot within T.
  V6  At least one Plan B candidate solved (status solved_optimal or solved_feasible).

A route is VALID on a network state iff every consecutive node pair is an open edge of that state's graph and its
travel time there is at most T. Network states are built with the production `family2.multipliers` and
`closure.effective_graph`, from scenarios with 0, 1 and 2 named failures.

SCOPE. This module only CHECKS plans it is given. It does not build Plan A, Adapted Plan A (the R-A repair rule is a
separate step) or Plan B, selects no bridge, runs no stress case, gate, metric, policy or sweep, and does not touch
the legacy hand-picked fixture. A check whose input plan was not supplied is `not_evaluated`: never pass, never fail.
V6 reads solve statuses supplied by the caller; the Plan B candidates are not generated or compared here.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
import networkx as nx
from . import closure as C
from . import family2 as F2
from . import grid as G
from .allocation import Candidate
from ..world.model import World

CHECKS = ("V1", "V2", "V3", "V4", "V5", "V6")
EVENT_NAMES = {"failure_1": "Bridge 1", "failure_2": "Bridge 2"}   # deck event names for the two POSITIONS, not link ids
SOLVED = ("solved_optimal", "solved_feasible")
PASS, FAIL, NOT_EVALUATED = "pass", "fail", "not_evaluated"
EPS = 1e-9

# Labels for a failed check (shown as "Sequence not realised — <label>").
LABELS = {
    "plan_a_empty": "Plan A serves no zone",
    "plan_a_invalid_on_baseline": "Plan A is not valid on the baseline network",
    "no_assignment_invalidated": "Bridge 1 does not invalidate any Plan A assignment",
    "no_assignment_preserved": "no assignments preserved",
    "adapted_plan_empty": "Adapted Plan A serves no zone",
    "adapted_plan_invalid_after_bridge_1": "Adapted Plan A is not valid after Bridge 1",
    "no_adapted_assignment_invalidated": "Bridge 2 does not invalidate any Adapted Plan A assignment",
    "no_zone_reachable_within_t": "no zone is reachable within T after both failures",
    "no_plan_b_candidate_solved": "no Plan B candidate solved",
}


def assignment_valid(graph: nx.Graph, cand: Candidate, limit_min: float) -> bool:
    """One assigned route on one network state: every hop is an open edge there, and the total time is within T."""
    route = cand.route
    if len(route) < 2:
        return False
    total = 0.0
    for u, v in zip(route, route[1:]):
        if not graph.has_edge(u, v):
            return False                       # closed (or absent) link
        total += graph[u][v]["w"]
    return total <= limit_min + EPS


def _invalid_and_valid(graph, plan, limit_min):
    bad = sorted(z for z, c in plan.items() if not assignment_valid(graph, c, limit_min))
    good = sorted(z for z, c in plan.items() if assignment_valid(graph, c, limit_min))
    return bad, good


@dataclass(frozen=True)
class CheckResult:
    check: str
    status: str                  # "pass" | "fail" | "not_evaluated"
    reason: str | None           # key into LABELS for a fail; a short note for not_evaluated; None for a pass
    detail: dict

    @property
    def label(self) -> str | None:
        return LABELS.get(self.reason) if self.status == FAIL else None

    def as_dict(self) -> dict:
        return dict(check=self.check, status=self.status, reason=self.reason, label=self.label, detail=self.detail)


@dataclass(frozen=True)
class SequenceReport:
    scenario_key: str
    events: dict                 # {"failure_1": link id, "failure_2": link id}, in event order
    checks: tuple

    @property
    def realised(self) -> bool | None:
        """True: all six pass. False: at least one fails. None: nothing failed but at least one was not evaluated."""
        if any(c.status == FAIL for c in self.checks):
            return False
        return True if all(c.status == PASS for c in self.checks) else None

    @property
    def first_failed(self) -> CheckResult | None:
        return next((c for c in self.checks if c.status == FAIL), None)

    @property
    def verdict(self) -> str:
        if self.realised is True:
            return "Sequence realised"
        f = self.first_failed
        if f is not None:
            return f"Sequence not realised — {f.label}"
        return "Sequence not fully evaluated (some inputs not supplied)"

    def as_dict(self) -> dict:
        return dict(family=F2.FAMILY_ID, label=F2.LABEL, scenario_key=self.scenario_key, events=dict(self.events),
                    realised=self.realised, verdict=self.verdict, checks=[c.as_dict() for c in self.checks])


def _routes_state(world: World, scenario: F2.SyntheticBridgeScenario, k: int) -> nx.Graph:
    """Network after the first k named failures (k = 0, 1, 2), built with the production Family 2 multipliers."""
    ids = scenario.failed_link_ids[:k]
    return C.effective_graph(world, F2.multipliers(world, replace(scenario, failed_link_ids=ids)))


def evaluate_sequence(world: World, scenario: F2.SyntheticBridgeScenario, plan_a=None, adapted_plan_a=None,
                      plan_b_statuses=None) -> SequenceReport:
    """Recompute V1-V6 for a Family 2 scenario with exactly two named failures.

    plan_a, adapted_plan_a: mapping zone_id -> allocation.Candidate (the shape `allocation.solve` returns), or None.
    plan_b_statuses: mapping candidate name -> run status (from grid.RUN_STATUSES), or None."""
    F2.require_family2([scenario])
    if len(scenario.failed_link_ids) != 2:
        raise ValueError("the sequence checks need exactly two named failures (first and second event); "
                         f"got {len(scenario.failed_link_ids)}")
    T = scenario.service_time_min
    g0, g1, g2 = (_routes_state(world, scenario, k) for k in (0, 1, 2))
    first, second = scenario.failed_link_ids
    out = []

    # V1 --------------------------------------------------------------------------------------------------------
    if plan_a is None:
        out.append(CheckResult("V1", NOT_EVALUATED, "plan_a not supplied", {}))
    else:
        bad, good = _invalid_and_valid(g0, plan_a, T)
        reason = "plan_a_empty" if not plan_a else ("plan_a_invalid_on_baseline" if bad else None)
        out.append(CheckResult("V1", FAIL if reason else PASS, reason, dict(valid_zones=good, invalid_zones=bad)))

    # V2 --------------------------------------------------------------------------------------------------------
    if plan_a is None:
        out.append(CheckResult("V2", NOT_EVALUATED, "plan_a not supplied", {}))
    else:
        bad, good = _invalid_and_valid(g1, plan_a, T)
        reason = ("plan_a_empty" if not plan_a else
                  "no_assignment_invalidated" if not bad else
                  "no_assignment_preserved" if not good else None)
        out.append(CheckResult("V2", FAIL if reason else PASS, reason,
                               dict(after_event="failure_1", invalidated_zones=bad, preserved_zones=good)))

    # V3 --------------------------------------------------------------------------------------------------------
    if adapted_plan_a is None:
        out.append(CheckResult("V3", NOT_EVALUATED, "adapted_plan_a not supplied", {}))
    else:
        bad, good = _invalid_and_valid(g1, adapted_plan_a, T)
        reason = "adapted_plan_empty" if not adapted_plan_a else ("adapted_plan_invalid_after_bridge_1" if bad else None)
        out.append(CheckResult("V3", FAIL if reason else PASS, reason,
                               dict(after_event="failure_1", valid_zones=good, invalid_zones=bad)))

    # V4 --------------------------------------------------------------------------------------------------------
    if adapted_plan_a is None:
        out.append(CheckResult("V4", NOT_EVALUATED, "adapted_plan_a not supplied", {}))
    else:
        bad, good = _invalid_and_valid(g2, adapted_plan_a, T)
        reason = "adapted_plan_empty" if not adapted_plan_a else ("no_adapted_assignment_invalidated" if not bad else None)
        out.append(CheckResult("V4", FAIL if reason else PASS, reason,
                               dict(after_event="failure_2", invalidated_zones=bad, still_valid_zones=good)))

    # V5 (needs no plan: pure network reachability within T after both failures) --------------------------------
    dep = world.resources.depot_node
    minutes = {}
    for z in world.zones:
        c = z.center_node
        minutes[z.zone_id] = (round(nx.shortest_path_length(g2, dep, c, weight="w"), 4)
                              if dep in g2 and c in g2 and nx.has_path(g2, dep, c) else None)
    within = sorted(z for z, m in minutes.items() if m is not None and m <= T + EPS)
    reachable = sorted(z for z, m in minutes.items() if m is not None)
    out.append(CheckResult("V5", PASS if within else FAIL, None if within else "no_zone_reachable_within_t",
                           dict(after_event="failure_2", service_time_min=T, minutes_by_zone=minutes,
                                reachable_zones=reachable, within_t_zones=within)))

    # V6 --------------------------------------------------------------------------------------------------------
    if plan_b_statuses is None:
        out.append(CheckResult("V6", NOT_EVALUATED, "plan_b_statuses not supplied", {}))
    else:
        unknown = sorted(str(s) for s in plan_b_statuses.values() if s not in G.RUN_STATUSES)
        if unknown:
            raise ValueError(f"unknown run status(es) {unknown}; allowed: {G.RUN_STATUSES}")
        solved = sorted(k for k, s in plan_b_statuses.items() if s in SOLVED)
        out.append(CheckResult("V6", PASS if solved else FAIL, None if solved else "no_plan_b_candidate_solved",
                               dict(statuses=dict(plan_b_statuses), solved_candidates=solved)))

    return SequenceReport(scenario.key, {"failure_1": first, "failure_2": second}, tuple(out))
