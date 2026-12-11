"""
Response Optimization Engine ("Optimization decides WHAT TO DO.").

Given:
  - predicted emergency demand per zone (from ml_prediction.py),
  - the current road network with any failed chokepoints removed
    (roadgraph.py),
  - depot / hospital / shelter resource constraints (geography.py),

this engine assigns a feasible checkpoint (or hospital/shelter) to serve
each zone's demand, routes resources from the depot via the shortest
AVAILABLE path, and reports which zones cannot be feasibly served at all
given the current failures.

This is the module the architecture diagram calls the "Response
Optimization Engine (Python / OR-Tools / Pyomo)". It uses OR-Tools'
CP-SAT solver to do the assignment step (a small generalized-assignment /
transportation problem: which zone is served by which checkpoint, subject
to per-checkpoint resource capacity), and the road graph's shortest-path
layer for route feasibility and travel time. Route selection itself is
shortest-path (already a well-posed optimal-substructure problem); CP-SAT
is where there is a genuine combinatorial choice (capacitated assignment)
worth a solver rather than a hand-rolled greedy heuristic.
"""

from __future__ import annotations
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from . import geography as geo
from . import roadgraph as rg


@dataclass
class ZoneAssignment:
    zone: str
    zone_name: str
    demand_score: float
    served: bool
    checkpoint: str | None
    checkpoint_name: str | None
    route: list[str] | None
    route_minutes: float | None
    reason: str  # why served / why not


@dataclass
class ResponsePlan:
    label: str                      # "Plan A", "Adapted Plan A", "Plan B", ...
    failed_chokepoints: list[str]
    assignments: list[ZoneAssignment]
    unserved_zones: list[str]
    objective_value: float          # total weighted demand served

    @property
    def fully_feasible(self) -> bool:
        return len(self.unserved_zones) == 0

    @property
    def partially_feasible(self) -> bool:
        return 0 < len(self.unserved_zones) < len(self.assignments)

    @property
    def completely_infeasible(self) -> bool:
        return len(self.unserved_zones) == len(self.assignments) and len(self.assignments) > 0


# Checkpoints resources can be routed to: every junction, hospital and
# shelter node doubles as a possible "reachable checkpoint" in the sense
# the deck's worked example uses the term.
def _checkpoint_candidates() -> list[str]:
    return [n for n, d in geo.NODES.items() if d["kind"] in ("junction", "hospital", "shelter", "chokepoint")]


def _checkpoint_capacity(node_id: str) -> int:
    d = geo.NODES[node_id]
    if d["kind"] == "hospital":
        return d.get("capacity", 20)
    if d["kind"] == "shelter":
        return d.get("capacity", 50)
    return 30  # generic junction checkpoint: nominal staging capacity


def _chokepoint_reliance(base_graph, route: list[str]) -> int:
    """How many edges along `route` are tagged as a chokepoint (bridge_1,
    bridge_2, ...) -- i.e. how many single points of failure this route
    currently depends on. Used only for the robustness-aware objective;
    a route through zero chokepoints is maximally robust to a future
    failure, a route through one is one failure away from breaking again."""
    count = 0
    for a, b in zip(route, route[1:]):
        if base_graph.has_edge(a, b) and base_graph[a][b].get("chokepoint"):
            count += 1
    return count


def generate_plan(
    demand_by_zone: dict[str, float],
    failed_chokepoints: list[str] | None = None,
    label: str = "Plan A",
    robustness_weight: float = 0.0,
) -> ResponsePlan:
    """Generate a response plan from scratch: assign each zone's demand to
    the best reachable checkpoint and route resources there from the
    depot, honoring which chokepoints ('bridge_1', 'bridge_2', ...) are
    currently failed.

    `robustness_weight` (0 = pure max-coverage, the default) penalizes
    routes that still rely on a currently-standing chokepoint edge, so a
    positive weight trades a little route efficiency for resilience to a
    *future* failure the plan hasn't seen yet. This is what distinguishes
    the deck's 'Plan B — Part 1' (coverage-maximizing) from 'Plan B — Part
    2' (robustness-aware) candidates.
    """
    failed_chokepoints = failed_chokepoints or []
    base_graph = rg.build_graph()
    graph = rg.apply_failures(base_graph, failed_chokepoints)

    zones = list(demand_by_zone.keys())
    checkpoints = _checkpoint_candidates()

    # Precompute, for each (zone, checkpoint), whether the checkpoint is
    # reachable from the depot AND from the zone's center node, and the
    # total route cost (depot -> checkpoint -> zone), under current
    # failures. Infeasible pairs get cost = None.
    pair_minutes: dict[tuple[str, str], float | None] = {}
    pair_route: dict[tuple[str, str], list[str] | None] = {}
    pair_reliance: dict[tuple[str, str], int] = {}
    for zone in zones:
        zone_node = geo.CATCHMENTS[zone]["center_node"]
        for cp in checkpoints:
            depot_to_cp, path1 = rg.shortest_path_minutes(graph, geo.DEPOT, cp)
            cp_to_zone, path2 = rg.shortest_path_minutes(graph, cp, zone_node)
            if depot_to_cp is None or cp_to_zone is None:
                pair_minutes[(zone, cp)] = None
                pair_route[(zone, cp)] = None
            else:
                pair_minutes[(zone, cp)] = depot_to_cp + cp_to_zone
                route = path1 + path2[1:]
                pair_route[(zone, cp)] = route
                pair_reliance[(zone, cp)] = _chokepoint_reliance(base_graph, route)

    # CP-SAT model: x[zone, cp] = 1 if zone is served via checkpoint cp.
    # Each zone served by at most one checkpoint; each checkpoint's total
    # assigned demand <= its capacity. Objective: maximize demand served,
    # tie-broken toward lower travel time (encoded as a small penalty).
    model = cp_model.CpModel()
    x = {}
    for zone in zones:
        for cp in checkpoints:
            if pair_minutes[(zone, cp)] is not None:
                x[(zone, cp)] = model.NewBoolVar(f"x_{zone}_{cp}")

    for zone in zones:
        feasible_vars = [x[(zone, cp)] for cp in checkpoints if (zone, cp) in x]
        if feasible_vars:
            model.Add(sum(feasible_vars) <= 1)

    for cp in checkpoints:
        cap = _checkpoint_capacity(cp)
        terms = []
        for zone in zones:
            if (zone, cp) in x:
                # each served zone consumes capacity proportional to its
                # demand score, scaled down to the checkpoint's nominal
                # capacity units (demand scores run roughly 0-100)
                weight = max(1, round(demand_by_zone[zone] / 5))
                terms.append(weight * x[(zone, cp)])
        if terms:
            model.Add(sum(terms) <= cap)

    # objective: maximize (demand served * 1000) - (travel minutes) -
    # (robustness_weight * chokepoints relied on), so the solver always
    # prefers serving more demand first, among equally-good coverage
    # prefers the faster route, and (only when robustness_weight > 0)
    # additionally prefers routes that don't ride on a single bridge
    objective_terms = []
    for zone in zones:
        for cp in checkpoints:
            if (zone, cp) in x:
                demand_component = int(demand_by_zone[zone] * 1000)
                time_penalty = int(pair_minutes[(zone, cp)])
                reliance_penalty = int(round(robustness_weight * pair_reliance[(zone, cp)]))
                objective_terms.append(
                    (demand_component - time_penalty - reliance_penalty) * x[(zone, cp)]
                )
    model.Maximize(sum(objective_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 5.0
    status = solver.Solve(model)

    assignments: list[ZoneAssignment] = []
    unserved: list[str] = []
    total_weighted_served = 0.0

    for zone in zones:
        zname = geo.CATCHMENTS[zone]["name"]
        chosen_cp = None
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            for cp in checkpoints:
                if (zone, cp) in x and solver.Value(x[(zone, cp)]) == 1:
                    chosen_cp = cp
                    break

        if chosen_cp is not None:
            route = pair_route[(zone, chosen_cp)]
            minutes = pair_minutes[(zone, chosen_cp)]
            assignments.append(ZoneAssignment(
                zone=zone, zone_name=zname,
                demand_score=demand_by_zone[zone],
                served=True,
                checkpoint=chosen_cp,
                checkpoint_name=geo.NODES[chosen_cp]["name"],
                route=route, route_minutes=round(minutes, 1),
                reason=f"routed via {geo.NODES[chosen_cp]['name']} "
                       f"({minutes:.1f} min from depot)",
            ))
            total_weighted_served += demand_by_zone[zone]
        else:
            # distinguish "no feasible route at all" from "capacity full"
            any_route_exists = any(pair_minutes[(zone, cp)] is not None for cp in checkpoints)
            reason = ("no reachable checkpoint under current network failures"
                      if not any_route_exists else
                      "reachable but no checkpoint capacity available")
            assignments.append(ZoneAssignment(
                zone=zone, zone_name=zname,
                demand_score=demand_by_zone[zone],
                served=False,
                checkpoint=None, checkpoint_name=None,
                route=None, route_minutes=None,
                reason=reason,
            ))
            unserved.append(zone)

    return ResponsePlan(
        label=label,
        failed_chokepoints=list(failed_chokepoints),
        assignments=assignments,
        unserved_zones=unserved,
        objective_value=round(total_weighted_served, 1),
    )


def _route_still_valid(graph, route: list[str] | None) -> bool:
    if not route:
        return False
    return all(graph.has_edge(a, b) for a, b in zip(route, route[1:]))


def adapt_plan(
    plan: ResponsePlan,
    new_failed_chokepoints: list[str],
    label: str = "Adapted Plan A",
) -> ResponsePlan:
    """PARTIALLY adapt an existing plan to a newly-failed chokepoint, as
    distinct from re-optimizing from scratch (see `reoptimize_plan`,
    used to generate Plan B).

    Zone assignments whose route is unaffected by the new failure(s) are
    PRESERVED exactly as they were -- not re-solved. Only the zones whose
    specific route actually breaks are individually rerouted to the
    nearest still-reachable checkpoint with spare capacity (spare capacity
    computed after accounting for every preserved assignment). Zones that
    were already unserved in the input plan are left unserved.

    This intentionally does not re-run the capacitated assignment solve:
    a full re-solve could reshuffle zones that were never affected by the
    new failure, which is exactly the "adapt, don't rebuild" distinction
    the architecture draws between the optimizer's adapt step (this
    function) and a full re-optimization (`reoptimize_plan`).
    """
    cumulative_failures = sorted(set(plan.failed_chokepoints) | set(new_failed_chokepoints))
    base_graph = rg.build_graph()
    graph = rg.apply_failures(base_graph, cumulative_failures)

    checkpoints = _checkpoint_candidates()
    remaining_capacity = {cp: _checkpoint_capacity(cp) for cp in checkpoints}

    preserved: list[ZoneAssignment] = []
    broke: list[ZoneAssignment] = []
    already_unserved: list[ZoneAssignment] = []

    for a in plan.assignments:
        if a.served and _route_still_valid(graph, a.route):
            weight = max(1, round(a.demand_score / 5))
            remaining_capacity[a.checkpoint] -= weight
            preserved.append(a)
        elif a.served:
            broke.append(a)
        else:
            already_unserved.append(a)

    rerouted: list[ZoneAssignment] = []
    for a in broke:
        zone_node = geo.CATCHMENTS[a.zone]["center_node"]
        weight = max(1, round(a.demand_score / 5))
        best_cp, best_minutes, best_route = None, None, None
        for cp in checkpoints:
            if remaining_capacity[cp] < weight:
                continue
            depot_to_cp, path1 = rg.shortest_path_minutes(graph, geo.DEPOT, cp)
            cp_to_zone, path2 = rg.shortest_path_minutes(graph, cp, zone_node)
            if depot_to_cp is None or cp_to_zone is None:
                continue
            total = depot_to_cp + cp_to_zone
            if best_minutes is None or total < best_minutes:
                best_cp, best_minutes, best_route = cp, total, path1 + path2[1:]

        if best_cp is not None:
            remaining_capacity[best_cp] -= weight
            rerouted.append(ZoneAssignment(
                zone=a.zone, zone_name=a.zone_name, demand_score=a.demand_score,
                served=True, checkpoint=best_cp, checkpoint_name=geo.NODES[best_cp]["name"],
                route=best_route, route_minutes=round(best_minutes, 1),
                reason=f"route broken by {new_failed_chokepoints} -- adapted: "
                       f"rerouted via {geo.NODES[best_cp]['name']} ({best_minutes:.1f} min)",
            ))
        else:
            rerouted.append(ZoneAssignment(
                zone=a.zone, zone_name=a.zone_name, demand_score=a.demand_score,
                served=False, checkpoint=None, checkpoint_name=None, route=None, route_minutes=None,
                reason=f"route broken by {new_failed_chokepoints}; no reachable "
                       f"checkpoint with spare capacity -- adaptation could not preserve this zone",
            ))

    all_assignments = preserved + rerouted + already_unserved
    order = {a.zone: i for i, a in enumerate(plan.assignments)}
    all_assignments.sort(key=lambda a: order[a.zone])

    unserved = [a.zone for a in all_assignments if not a.served]
    total_weighted_served = round(sum(a.demand_score for a in all_assignments if a.served), 1)

    return ResponsePlan(
        label=label,
        failed_chokepoints=cumulative_failures,
        assignments=all_assignments,
        unserved_zones=unserved,
        objective_value=total_weighted_served,
    )


def reoptimize_plan(
    demand_by_zone: dict[str, float],
    failed_chokepoints: list[str],
    label: str = "Plan B",
    robustness_weight: float = 0.0,
) -> ResponsePlan:
    """Full re-optimization from scratch under updated network constraints
    -- the 'generate Plan B' step, as distinct from `adapt_plan`'s partial
    adaptation. Every zone is reassigned by solving the capacitated
    assignment problem again, so (unlike `adapt_plan`) a zone that was
    never affected by the new failure can still be reassigned if that
    produces a better overall plan.

    Pass a positive `robustness_weight` to get the robustness-aware
    variant (penalizes routes that still ride on a standing chokepoint),
    used to generate the deck's 'Plan B -- Part 2' comparison candidate
    against the default pure-coverage 'Part 1' (robustness_weight=0).
    """
    return generate_plan(
        demand_by_zone,
        failed_chokepoints=failed_chokepoints,
        label=label,
        robustness_weight=robustness_weight,
    )
