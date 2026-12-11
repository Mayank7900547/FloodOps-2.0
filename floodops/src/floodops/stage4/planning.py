"""Stage 4: solver-produced plans from a network and a demand vector (Plan A, Plan B Part 1 and Plan B Part 2).

WHAT THIS IS. The optimizer-side plan generator for the Family 2 sequence (SYNTHETIC DECK SCENARIO). It reuses
`allocation.solve` (the solver of record) and reproduces the current Stage 4 runner's candidate selection exactly:

  * candidate routes: up to K_ROUTES simple routes per zone, in the order `nx.shortest_simple_paths(graph, depot, centre,
    weight="w")` yields them, cut at the first route over T (+1e-9). This is `Runner._candidates`, copied, NOT the
    lexicographic tie-break used by the R-A repair rule. Equal-length routes are therefore ordered by networkx, as in the
    runner. Whether Family 2 should change that is an open question, to be decided with the difference shown first.
  * coverage-maximizing plan ("Part 1" form): the single first (shortest) candidate of each eligible zone goes to
    `allocation.solve` with no exposure term and no minimum-coverage constraint, as `Runner.run` does for Part 1.

PLAN A (family 2): built on the NO-FAILURE network, with flood closures off, preventive intervention "none" (parity with the
runner, which fixes `grid.INTERVENTION = "none"`). Any failed links named in the scenario are ignored here: Plan A is the plan
before any failure event. No flood-driven closure is applied.

PLAN B PART 1 (family 2): the same coverage-maximizing generator on the TWO-FAILURE network. It is a FRESH SOLVE with ALL
available units. It does not take Adapted Plan A as an input and carries no assignment forward from it. CONTINUITY AND
REASSIGNMENT COSTS ARE NOT MODELED in this step: moving a unit to a different zone or route between Adapted Plan A and Plan B
costs nothing here. `plan_a` and `plan_b_part1` are thin wrappers that differ only in the network state they build with
`network_after`; neither is the entry point for the other. The generator itself (`plan_coverage_max`) takes any graph.

PLAN B PART 2 (family 2): the robustness-aware candidate. Starting from the network after the two named failures, choose a plan
whose baseline coverage is at most 2 pp below Plan B Part 1's and that is most robust to ONE ADDITIONAL link closure, evaluated on
the plan held fixed (no re-routing or re-solving). `closures` is an INPUT (the optimized closure set, which `stress_eval.closure_sets`
builds on the validation/stress side: depot-isolating closures are excluded by graph reachability); the optimizer does not define the
stress set. The solver is `robust.solve_robust` (lexicographic: worst case, optimized-set sum, baseline A, minutes, units, route
tie-break). Same fresh-solve and no-continuity statements as Part 1.

SCOPE. No adaptation, no gate, no policy, no sweep. Fixed-plan evaluation and the Part 1 vs Part 2 comparison live in
`stress_eval.py`. The runner is not modified and not imported; its own, older Part 2 is unchanged and is NOT claimed equivalent
to `plan_b_part2`. The caller supplies the demand vector and the capacity per unit (`c = D_ref / divisor`). This module is part of the
OPTIMIZATION engine (it decides units and routes). The adaptation engine only updates the operational state and TRIGGERS
the optimization engine (`response.py`) by notification, which decides about re-planning and calls this module and `repair.repair_plan_a`
(optimizer-side repair logic); adaptation assigns nothing itself. Rainfall and forecast changes are recorded in the state but do not
yet change demand or closures.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
from fractions import Fraction
import math
import networkx as nx
from . import closure as C
from . import family2 as F2
from . import grid as G
from . import robust as RB
from .allocation import Candidate, solve, units_needed, _cents
from ..world.model import World

K_ROUTES = 5                 # same value as runner.K_ROUTES (a test pins them equal)


def candidate_routes(world: World, graph: nx.Graph, depot, limit_min: float, k: int = K_ROUTES) -> dict:
    """zone_id -> list[Candidate] (up to k routes within T, in networkx order) or a reason string.

    Same logic and ordering as `Runner._candidates`. Reasons: "unreachable", "over_time_limit"."""
    out = {}
    for z in world.zones:
        c = z.center_node
        out[z.zone_id] = None
        if c not in graph or depot not in graph or not nx.has_path(graph, depot, c):
            out[z.zone_id] = "unreachable"
            continue
        paths = []
        for p in nx.shortest_simple_paths(graph, depot, c, weight="w"):
            mins = sum(graph[u][v]["w"] for u, v in zip(p, p[1:]))
            if mins > limit_min + 1e-9:
                break                                  # simple paths come in non-decreasing length
            paths.append(Candidate(z.zone_id, tuple(p),
                                   frozenset(graph[u][v]["link_id"] for u, v in zip(p, p[1:])), mins))
            if len(paths) == k:
                break
        out[z.zone_id] = paths if paths else "over_time_limit"
    return out


@dataclass(frozen=True)
class PlanResult:
    label: str
    status: str                  # grid.RUN_STATUSES: no_access | solved_optimal | solved_feasible | solver_failure
    chosen: dict                 # zone -> Candidate (the shape allocation.solve returns); {} unless solved
    zone_states: dict            # every zone -> grid.ZONE_STATES value; empty on solver_failure
    units_available: int
    units_used: int
    idle_units: int
    served_demand: float

    @property
    def solved(self) -> bool:
        return self.status in ("solved_optimal", "solved_feasible")

    def as_dict(self) -> dict:
        return dict(family=F2.FAMILY_ID, label=F2.LABEL, plan=self.label, status=self.status,
                    assignments={z: dict(route=list(c.route), links=sorted(c.links), minutes=round(c.minutes, 4))
                                 for z, c in sorted(self.chosen.items())},
                    zone_states=dict(sorted(self.zone_states.items())), units_available=self.units_available,
                    units_used=self.units_used, idle_units=self.idle_units, served_demand=self.served_demand)


def plan_coverage_max(world: World, graph: nx.Graph, limit_min: float, demand: dict, capacity_per_unit: float,
                      units: int, label: str = "coverage-maximizing") -> PlanResult:
    """Coverage-maximizing plan on `graph`: one shortest candidate route per eligible zone, solved by `allocation.solve`."""
    if not capacity_per_unit > 0:
        raise ValueError("capacity_per_unit must be positive")
    zone_ids = [z.zone_id for z in world.zones]
    missing = [z for z in zone_ids if z not in demand]
    if missing:
        raise ValueError(f"demand is missing zones: {missing}")
    dep = world.resources.depot_node
    if not C.depot_has_access(world, graph):
        # run-level no_access, decided by reachability before the solver (same rule as the runner)
        return PlanResult(label, "no_access", {}, {z: "unreachable" for z in zone_ids}, units, 0, units, 0.0)
    cands = candidate_routes(world, graph, dep, limit_min)
    zstate = {z: ("eligible" if isinstance(v, list) else v) for z, v in cands.items()}
    first = {z: [v[0]] for z, v in cands.items() if isinstance(v, list)}
    status, chosen = solve(first, demand, capacity_per_unit, units)
    if status == "solver_failure":
        return PlanResult(label, status, {}, {}, units, 0, units, 0.0)
    states = {z: ("served" if z in chosen else ("unserved_capacity" if zstate[z] == "eligible" else zstate[z]))
              for z in zstate}
    used = sum(units_needed(demand[z], capacity_per_unit) for z in chosen)
    return PlanResult(label, status, chosen, states, units, used, units - used,
                      round(sum(demand[z] for z in chosen), 4))


def network_after(world: World, scenario: F2.SyntheticBridgeScenario, k: int) -> nx.Graph:
    """Road network after the first k named failures of a Family 2 scenario (k = 0, 1, 2), flood closures off.

    The order comes only from the position of the ids in `failed_link_ids`. Built with the production Family 2
    multipliers and `closure.effective_graph`."""
    F2.require_family2([scenario])
    if k not in (0, 1, 2) or k > len(scenario.failed_link_ids):
        raise ValueError(f"k must be 0, 1 or 2 and at most the {len(scenario.failed_link_ids)} named failure(s); got {k}")
    state = replace(scenario, failed_link_ids=scenario.failed_link_ids[:k])
    return C.effective_graph(world, F2.multipliers(world, state))


def plan_a(world: World, scenario: F2.SyntheticBridgeScenario, demand: dict, capacity_per_unit: float) -> PlanResult:
    """Plan A for a Family 2 scenario: coverage-maximizing on the no-failure network (named failures are ignored)."""
    graph = network_after(world, scenario, 0)
    return plan_coverage_max(world, graph, scenario.service_time_min, demand, capacity_per_unit, scenario.units,
                             label="Plan A")


def plan_b_part1(world: World, scenario: F2.SyntheticBridgeScenario, demand: dict, capacity_per_unit: float) -> PlanResult:
    """Plan B Part 1 for a Family 2 scenario with exactly two named failures: a fresh coverage-maximizing solve on the
    two-failure network with all available units. Adapted Plan A is neither an input nor a constraint."""
    F2.require_family2([scenario])
    if len(scenario.failed_link_ids) != 2:
        raise ValueError(f"Plan B needs exactly two named failures (first and second event); got {len(scenario.failed_link_ids)}")
    graph = network_after(world, scenario, 2)
    return plan_coverage_max(world, graph, scenario.service_time_min, demand, capacity_per_unit, scenario.units,
                             label="Plan B Part 1")


@dataclass(frozen=True)
class Part2Outcome:
    """Result of `plan_b_part2`. `plan` is a PlanResult only when a plan was produced (solved_*)."""
    status: str                  # solved_optimal | solved_feasible | solver_failure | not_run | undefined
    reason: str | None
    plan: PlanResult | None
    part1: PlanResult | None
    min_cents: int | None        # baseline floor derived from Part 1 and the 2 pp loss cap (exact)
    objective: dict | None       # per-level optimum reported by the solver (robust.TIE_BREAK_LEVELS)
    closures: tuple

    @property
    def solved(self) -> bool:
        return self.status in ("solved_optimal", "solved_feasible")

    def as_dict(self) -> dict:
        return dict(family=F2.FAMILY_ID, label=F2.LABEL, plan="Plan B Part 2", status=self.status, reason=self.reason,
                    baseline_floor_cents=self.min_cents, objective=self.objective, closures=list(self.closures),
                    result=None if self.plan is None else self.plan.as_dict())


def _plan_result(label, zstate, chosen, demand, c, units) -> PlanResult:
    states = {z: ("served" if z in chosen else ("unserved_capacity" if zstate[z] == "eligible" else zstate[z]))
              for z in zstate}
    used = sum(units_needed(demand[z], c) for z in chosen)
    return PlanResult(label, "solved_optimal", chosen, states, units, used, units - used,
                      round(sum(demand[z] for z in chosen), 4))


def _check_closures(world: World, closures: tuple, failed_link_ids) -> None:
    if len(set(closures)) != len(closures):
        raise ValueError("closures must be distinct")
    routing = {l.link_id for l in C.routing_links(world)}
    bad = [l for l in closures if l not in routing or l in tuple(failed_link_ids)]
    if bad:
        raise ValueError(f"closures must be routing links other than the named failures; got {bad}")


def plan_b_part2_on(world: World, graph: nx.Graph, failed_link_ids, service_time_min: float, units: int, demand: dict,
                    capacity_per_unit: float, closures, part1: PlanResult) -> Part2Outcome:
    """Plan B Part 2 on ANY road network (any number of confirmed failures). `plan_b_part2` is the Family 2 two-failure caller.

    `graph` is the network after the failures, `failed_link_ids` names them, `part1` is Plan B Part 1 solved on the SAME graph
    (the 2 pp floor is taken from it) and `closures` is the optimized closure set, an INPUT (see the module docstring). Same
    feasibility, objective and statuses as `plan_b_part2`; outcomes that are not a plan are `not_run` or `undefined`, never 0."""
    closures = tuple(closures)
    _check_closures(world, closures, failed_link_ids)
    if not part1.solved:
        return Part2Outcome("not_run", f"Plan B Part 1 status is {part1.status}: no baseline to compare against", None, part1, None, None, closures)
    if not closures:
        return Part2Outcome("undefined", "the optimized closure set is empty: worst-case coverage is undefined (not 0)", None, part1, None, None, closures)
    dep = world.resources.depot_node
    cands = candidate_routes(world, graph, dep, service_time_min)
    zstate = {z: ("eligible" if isinstance(v, list) else v) for z, v in cands.items()}
    elig = {z: v for z, v in cands.items() if isinstance(v, list)}
    D = _cents(sum(demand.values()))
    a1 = sum(_cents(demand[z]) for z in part1.chosen)
    floor = max(0, math.ceil(Fraction(a1) - Fraction(str(G.LOSS_LIMIT_PP)) * D / 100))     # exact: baseline >= A1 - 2 pp
    if not elig:                                       # nothing is eligible: the empty plan is the whole feasible set
        res = _plan_result("Plan B Part 2", zstate, {}, demand, capacity_per_unit, units)
        obj = dict(worst_case_cents=0, optimized_sum_cents=0, baseline_cents=0, minutes_x100=0, units_used=0, tie_rank=0)
        return Part2Outcome("solved_optimal", None, res, part1, floor, obj, closures)
    status, chosen, stages = RB.solve_robust(elig, demand, capacity_per_unit, units, closures, floor)
    if status == "solver_failure":
        return Part2Outcome("solver_failure", "robust solver returned no usable solution", None, part1, floor, None, closures)
    res = _plan_result("Plan B Part 2", zstate, chosen, demand, capacity_per_unit, units)
    res = replace(res, status=status)
    return Part2Outcome(status, None, res, part1, floor, stages, closures)


def plan_b_part2(world: World, scenario: F2.SyntheticBridgeScenario, demand: dict, capacity_per_unit: float,
                 closures) -> Part2Outcome:
    """Plan B Part 2 for a Family 2 scenario with exactly two named failures (a thin caller of `plan_b_part2_on`).

    `closures` = the optimized closure set (non-depot-isolating candidate links), supplied by the caller. Each must be a routing link
    that is not one of the named failures. Part 1 is solved first (the same function as `plan_b_part1`) to fix the 2 pp floor."""
    F2.require_family2([scenario])
    closures = tuple(closures)
    _check_closures(world, closures, scenario.failed_link_ids)
    p1 = plan_b_part1(world, scenario, demand, capacity_per_unit)             # also validates the scenario and demand
    return plan_b_part2_on(world, network_after(world, scenario, 2), scenario.failed_link_ids, scenario.service_time_min,
                           scenario.units, demand, capacity_per_unit, closures, p1)
