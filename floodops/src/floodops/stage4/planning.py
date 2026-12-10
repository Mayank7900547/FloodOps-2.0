"""Stage 4: solver-produced plans from a network and a demand vector (Plan A, Plan B Part 1, Plan B Part 2).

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

PLAN B PART 2 (family 2): `plan_b_part2` chooses a max-min robust plan on the TWO-FAILURE network (staged CP-SAT in `robust.py`).
Worst-case coverage over a CALLER-SUPPLIED closure set is maximized first, subject to baseline coverage at least Plan B Part 1's
minus 2 pp (exact integers). This module defines no stress set, re-routes nothing and re-solves nothing under a closure. Fixed-plan
closure evaluation and the Part 1 vs Part 2 comparison live in `stress_eval.py` (validation / stress testing; it imports no
optimizer). The runner's own, older Part 2 is unchanged and is NOT claimed equivalent to this one.

SCOPE. No adaptation, no stress library, no gate, metric or policy, no sweep. The runner is not modified and not
imported. The caller supplies the demand vector and the capacity per unit (`c = D_ref / divisor`). This module is part of the
OPTIMIZATION engine (it decides units and routes). The adaptation engine, when built, updates the operational state and
triggers re-planning by calling the optimizer (this module, and `repair.repair_plan_a` as optimizer-side repair logic); it
assigns nothing itself. Adaptation triggers are limited to link failures; rainfall and forecast changes are an open
requirement.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
import networkx as nx
from . import closure as C
from . import family2 as F2
from .allocation import Candidate, solve, units_needed, _cents
from . import robust as RB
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
class Part2Result:
    plan: PlanResult                 # label "Plan B Part 2"; status may also be "not_run" or "undefined" (see below)
    part1: PlanResult                # the Plan B Part 1 baseline this plan is constrained against
    min_cents: int | None            # baseline floor: Part 1 baseline cents minus 2 pp of total demand, rounded up (exact integers)
    optimized_links: tuple           # the closure set the worst-case objective used (an input, not defined here)
    objective: RB.RobustObjective | None


def plan_b_part2(world: World, scenario: F2.SyntheticBridgeScenario, demand: dict, capacity_per_unit: float,
                 closures) -> Part2Result:
    """Plan B Part 2: max-min robust plan on the two-failure network. `closures` = the link ids of the OPTIMIZED closure set
    (supplied by the caller; this function does not define the stress set). Candidates are up to K_ROUTES routes per zone
    within T on the two-failure network (K_ROUTES is not tuned, so a longer but more robust route beyond the K shortest cannot be
    chosen: a stated limitation). Fixed-plan scoring only; nothing is re-routed or re-solved under a closure.
    status: not_run if Part 1 is not solved (no_access / solver_failure); undefined if `closures` is empty (never reported as 0)."""
    p1 = plan_b_part1(world, scenario, demand, capacity_per_unit)
    opt = tuple(closures)
    units = scenario.units

    def result(status, chosen=None, mc=None, obj=None, states=None):
        chosen = chosen or {}
        used = sum(units_needed(demand[z], capacity_per_unit) for z in chosen)
        plan = PlanResult("Plan B Part 2", status, chosen, states or {}, units, used, units - used,
                          round(sum(demand[z] for z in chosen), 4))
        return Part2Result(plan, p1, mc, opt, obj)

    if not p1.solved:
        return result("not_run")
    graph = network_after(world, scenario, 2)
    cands = candidate_routes(world, graph, world.resources.depot_node, scenario.service_time_min)
    elig = {z: v for z, v in cands.items() if isinstance(v, list)}
    zstate = {z: ("eligible" if isinstance(v, list) else v) for z, v in cands.items()}
    D = _cents(sum(demand.values()))
    a1 = sum(_cents(demand[z]) for z in p1.chosen)
    mc = max(-(-(a1 * 100 - 2 * D) // 100), 0)           # ceil((A1 - 2pp) * D) in exact integers
    status, chosen, obj = RB.solve_robust(elig, demand, capacity_per_unit, units, opt, mc)
    if status in ("solver_failure", "undefined"):
        return result(status, mc=mc)
    states = {z: ("served" if z in chosen else ("unserved_capacity" if zstate[z] == "eligible" else zstate[z])) for z in zstate}
    return result(status, chosen, mc, obj, states)
