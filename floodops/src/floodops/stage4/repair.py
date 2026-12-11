"""Stage 4, Family 2: the R-A repair rule that produces Adapted Plan A (SYNTHETIC DECK SCENARIO).

R-A is a PARTIAL repair of Plan A after the FIRST failure event (the deck's "Bridge 1"). It is deliberately not another
optimization step; re-optimizing everything is Plan B's job. The rule, as agreed:

  1. PRESERVE every Plan A assignment whose route does not use the first failed link, with its original route and its
     original units, unchanged (even if a different route is now shorter).
  2. REPAIR only the zones whose Plan A route used the first failed link. Each keeps ITS OWN units (a zone's unit need,
     ceil(demand / c), does not depend on the route) and takes its SHORTEST open route within T on the network after the
     first failure. Ties between equal-length routes (within 1e-9 minutes) go to the lexicographically smallest node
     sequence, so the choice is deterministic.
  3. A zone with no open route within T stays UNSERVED (state `unreachable` or `over_time_limit`). Its units are not
     moved; they stay idle.
  4. Idle units (freed by unrepaired zones, or never allocated by Plan A) are NOT reallocated, not even to zones that
     Plan A never served. That would be re-optimization.
  5. The result reports idle units and the demand that is reachable-but-unserved.

Only the first failure is used. A second named failure in the scenario is ignored here (it belongs to the V4 check and to
Plan B). Zone states use the existing vocabulary (`grid.ZONE_STATES`); `unserved_capacity` here means: a route within T
exists but the zone is not served (it was not served by Plan A, and R-A does not add zones).

SCOPE. No solver is called, and nothing here builds Plan A or Plan B, selects a bridge, scores coverage, applies a gate or
policy, or runs a sweep. The caller supplies Plan A (zone -> allocation.Candidate), the demand vector and the capacity per
unit. The legacy hand-picked fixture is not used.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
import networkx as nx
from . import closure as C
from . import family2 as F2
from .allocation import Candidate, units_needed
from .sequence_checks import assignment_valid
from ..world.model import World

EPS = 1e-9
ORIGIN_PRESERVED, ORIGIN_REPAIRED = "preserved", "repaired"


def shortest_route(graph: nx.Graph, depot, target, limit_min: float):
    """Shortest open route depot -> target within `limit_min` minutes, as (route nodes, minutes) or (None, reason).

    Among routes whose time is within 1e-9 of the minimum, the lexicographically smallest node sequence wins."""
    if depot not in graph or target not in graph or not nx.has_path(graph, depot, target):
        return None, "unreachable"
    best = None
    tied = []
    for path in nx.shortest_simple_paths(graph, depot, target, weight="w"):      # non-decreasing total weight
        minutes = sum(graph[u][v]["w"] for u, v in zip(path, path[1:]))
        if best is None:
            best = minutes
        if minutes > best + EPS:
            break
        tied.append((tuple(path), minutes))
    route, minutes = min(tied, key=lambda t: t[0])
    if minutes > limit_min + EPS:
        return None, "over_time_limit"
    return route, minutes


@dataclass(frozen=True)
class AdaptedPlanA:
    failure_link: str                    # the first failure event's link id (role failure_1)
    assignments: dict                    # zone -> Candidate, for every served zone (preserved or repaired)
    origin: dict                         # served zone -> "preserved" | "repaired"
    zone_states: dict                    # every zone -> grid.ZONE_STATES value
    unrepaired: dict                     # affected zone -> "unreachable" | "over_time_limit" (stays unserved)
    units_available: int
    units_held: int                      # units tied to served zones after repair
    idle_units: int                      # units_available - units_held; never reallocated
    reachable_unserved_zones: tuple      # zones with a route within T that are not served (state unserved_capacity)
    reachable_unserved_demand: float
    unrepaired_demand: float             # demand of affected zones that could not be repaired

    def as_dict(self) -> dict:
        return dict(family=F2.FAMILY_ID, label=F2.LABEL, rule="R-A", failure_event="failure_1",
                    failure_link=self.failure_link,
                    assignments={z: dict(route=list(c.route), links=sorted(c.links), minutes=round(c.minutes, 4),
                                         origin=self.origin[z]) for z, c in sorted(self.assignments.items())},
                    zone_states=dict(sorted(self.zone_states.items())), unrepaired=dict(sorted(self.unrepaired.items())),
                    units_available=self.units_available, units_held=self.units_held, idle_units=self.idle_units,
                    reachable_unserved_zones=list(self.reachable_unserved_zones),
                    reachable_unserved_demand=self.reachable_unserved_demand, unrepaired_demand=self.unrepaired_demand)


def repair_plan_a(world: World, scenario: F2.SyntheticBridgeScenario, plan_a: dict, demand: dict,
                  capacity_per_unit: float) -> AdaptedPlanA:
    """Apply R-A to `plan_a` after the scenario's first named failure. `plan_a` is not modified."""
    F2.require_family2([scenario])
    if not scenario.failed_link_ids:
        raise ValueError("R-A needs the first failure event: the scenario names no failed link")
    if not capacity_per_unit > 0:
        raise ValueError("capacity_per_unit must be positive")
    zone_ids = [z.zone_id for z in world.zones]
    missing = [z for z in zone_ids if z not in demand]
    if missing:
        raise ValueError(f"demand is missing zones: {missing}")
    unknown = sorted(set(plan_a) - set(zone_ids))
    if unknown:
        raise ValueError(f"Plan A names unknown zones: {unknown}")
    T, units = scenario.service_time_min, scenario.units
    held_before = sum(units_needed(demand[z], capacity_per_unit) for z in plan_a)
    if held_before > units:
        raise ValueError(f"Plan A holds {held_before} units but only {units} are available")

    failed = scenario.failed_link_ids[0]
    after = replace(scenario, failed_link_ids=(failed,))
    g1 = C.effective_graph(world, F2.multipliers(world, after))
    dep = world.resources.depot_node
    centre = {z.zone_id: z.center_node for z in world.zones}

    assignments, origin, unrepaired = {}, {}, {}
    for z in sorted(plan_a):                                   # zones are independent; sorted only for a stable report
        cand = plan_a[z]
        if failed not in cand.links:                           # 1. PRESERVE: same object, same route, same units
            if not assignment_valid(g1, cand, T):
                raise ValueError(f"preserved assignment for {z} is not valid after the failure; is Plan A valid on the baseline?")
            assignments[z], origin[z] = cand, ORIGIN_PRESERVED
            continue
        route, info = shortest_route(g1, dep, centre[z], T)    # 2. REPAIR with the zone's own units
        if route is None:
            unrepaired[z] = info                               # 3. stays unserved; its units stay idle
            continue
        links = frozenset(g1[u][v]["link_id"] for u, v in zip(route, route[1:]))
        assignments[z], origin[z] = Candidate(z, route, links, info), ORIGIN_REPAIRED

    states, reach_unserved = {}, []
    for z in zone_ids:
        if z in assignments:
            states[z] = "served"
        elif z in unrepaired:
            states[z] = unrepaired[z]
        else:                                                  # not repaired and not in Plan A: R-A adds no zones
            route, info = shortest_route(g1, dep, centre[z], T)
            states[z] = "unserved_capacity" if route is not None else info
            if route is not None:
                reach_unserved.append(z)
    held = sum(units_needed(demand[z], capacity_per_unit) for z in assignments)
    return AdaptedPlanA(
        failure_link=failed, assignments=assignments, origin=origin, zone_states=states, unrepaired=unrepaired,
        units_available=units, units_held=held, idle_units=units - held,
        reachable_unserved_zones=tuple(sorted(reach_unserved)),
        reachable_unserved_demand=round(sum(demand[z] for z in reach_unserved), 4),
        unrepaired_demand=round(sum(demand[z] for z in unrepaired), 4))
