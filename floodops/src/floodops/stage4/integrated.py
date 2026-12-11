"""Stage 4, Family 3: the integrated drainage-to-response scenario (SYNTHETIC; orchestration only, no new engine).

WHAT THIS IS. One pass through the agreed flow, so that a preventive drainage intervention actually reaches the road network and
the response plan:

  drainage simulation (`world.residual.build_residual_state`, per-zone intervention)
    -> ML impact estimate (`impact_prediction.predict_impact`, on THAT intervention's flood state)
    -> flood closures (`closure.multipliers` / `effective_graph`) and the depot-access check
    -> optimization (`planning.plan_coverage_max`, the Plan A generator of record).

Family 2 (the bridge-failure sequence) is NOT changed: it keeps flood closures off and the intervention at "none". Family 3 is
a separate scenario family so that the drainage-to-road link is exercised without disturbing it. The runner, `grid`,
`closure`, `planning` and `allocation` are not modified and the runner is not imported.

COMPONENT RESPONSIBILITIES (unchanged). This module is glue: the drainage simulation decides flood state, the ML engine estimates
demand, the optimization engine decides units and routes (`planning`), and nothing here adapts, validates or stress-tests. The
adaptation engine only updates the operational state and TRIGGERS the optimization engine by notification, which decides about
re-planning; it assigns nothing itself.

HONESTY LABELS. Water levels are a rule-based simulator's MODELLED change, not a hydraulic simulation of water movement. Link
depth is the depth of the link's nearest zone (provisional P10), so which links close is not geographically validated; in
particular the depot's own access link takes its depth from its nearest zone. Demand is a simulated index, not people, and
"coverage" is the share of reachable simulated demand that the plan serves.

CAPACITY. Capacity per unit is `d_ref / divisor`, computed ONCE from the no-intervention reference state (`reference_demand_total`),
never from the intervention's own demand, so interventions are compared at the same capacity.

REPORTING. The headline is ABSOLUTE unmet simulated demand (a percentage against each intervention's own, shrinking demand can look
better just because demand fell). Coverage, demand avoided versus "none", and the served and unserved zones are reported
beside it. A run with no depot access is `no_access`: nothing is served, coverage is 0.0 and unmet = that state's total demand, as in
the runner. CAUTION: unmet demand can fall under an intervention even when the run is `no_access`, because less flooding means less
modelled need and not because anyone was reached; the status and `depot_access` must always be shown beside it. A solver failure
reports coverage None (never 0).
"""
from __future__ import annotations
from dataclasses import dataclass
from .. import simulator as sim
from ..impact_prediction import predict_impact
from ..world.model import World
from ..world.residual import build_residual_state
from . import closure as C
from . import grid as G
from . import planning as P

FAMILY_ID = "F3"
LABEL = "SYNTHETIC INTEGRATED DRAINAGE-TO-RESPONSE SCENARIO"
NOTE = ("Modelled water-level change from a rule-based drainage simulator, not a hydraulic simulation of water movement. "
        "Link depth is the nearest zone's depth (provisional). Demand is a simulated index, not people.")


@dataclass(frozen=True)
class IntegratedScenario:
    rainfall_mm_hr: int
    d_block_m: float
    style: str
    units: int
    service_time_min: int
    capacity_divisor: int = G.CAPACITY_DIVISOR
    interventions: tuple = ()               # ((zone_id, intervention), ...); zones not named get "none"

    @staticmethod
    def uniform(intervention: str, world: World, rainfall_mm_hr: int, d_block_m: float, style: str, units: int,
                service_time_min: int, capacity_divisor: int = G.CAPACITY_DIVISOR) -> "IntegratedScenario":
        """The same intervention in every zone."""
        return IntegratedScenario(rainfall_mm_hr, d_block_m, style, units, service_time_min, capacity_divisor,
                                  tuple(sorted((z.zone_id, intervention) for z in world.zones)))

    def intervention_map(self, world: World) -> dict:
        """zone_id -> intervention for EVERY zone (unnamed zones are "none"). Raises ValueError on an unknown zone or intervention."""
        zone_ids = [z.zone_id for z in world.zones]
        given = dict(self.interventions)
        if len(given) != len(self.interventions):
            raise ValueError("a zone is named twice in the interventions")
        unknown_z = sorted(set(given) - set(zone_ids))
        if unknown_z:
            raise ValueError(f"unknown zone id(s): {unknown_z}")
        unknown_i = sorted({v for v in given.values() if v not in sim.INTERVENTIONS})
        if unknown_i:
            raise ValueError(f"unknown intervention(s) {unknown_i}; expected one of {sim.INTERVENTIONS}")
        return {z: given.get(z, "none") for z in zone_ids}

    def grid_scenario(self) -> G.Scenario:
        return G.Scenario(self.rainfall_mm_hr, self.d_block_m, self.style, self.units, self.service_time_min,
                          self.capacity_divisor)


@dataclass(frozen=True)
class ZoneRow:
    zone_id: str
    intervention: str
    water_level_m: float          # modelled residual water level
    severity: float
    risk: str
    demand: float                 # simulated demand index for this intervention's flood state
    zone_state: str               # grid.ZONE_STATES value, or "not_run" if the solver failed


@dataclass(frozen=True)
class IntegratedResult:
    scenario: IntegratedScenario
    zones: tuple
    flood_blocked_links: tuple    # links the residual state marks inaccessible (reported by the simulator)
    closed_links: tuple           # links with speed multiplier 0 in the routing graph
    slowed_links: tuple           # links with 0 < multiplier < 1
    depot_access: bool
    plan: P.PlanResult            # label "Plan A (integrated)"
    demand_total: float
    demand_total_no_intervention: float
    demand_avoided: float         # no-intervention demand minus this demand (>= 0 expected)
    served_demand: float
    unmet_demand: float           # the headline: absolute simulated demand not served
    coverage: object              # served / demand_total, or None on solver_failure (never 0 for a failure)
    capacity_per_unit: float

    def summary_row(self) -> dict:
        """One flat row per run, for tables and the dashboard."""
        return dict(
            rainfall_mm_hr=self.scenario.rainfall_mm_hr, status=self.plan.status, depot_access=self.depot_access,
            interventions={z.zone_id: z.intervention for z in self.zones},
            max_water_level_m=round(max(z.water_level_m for z in self.zones), 4), closed_links=len(self.closed_links),
            served_zones=sorted(z.zone_id for z in self.zones if z.zone_state == "served"),
            unserved_zones=sorted(z.zone_id for z in self.zones if z.zone_state != "served"),
            unmet_demand=round(self.unmet_demand, 4), served_demand=round(self.served_demand, 4),
            demand_total=round(self.demand_total, 4), demand_avoided=round(self.demand_avoided, 4),
            coverage=None if self.coverage is None else round(self.coverage, 4))

    def as_dict(self) -> dict:
        return dict(
            family=FAMILY_ID, label=LABEL, note=NOTE, scenario=dict(
                rainfall_mm_hr=self.scenario.rainfall_mm_hr, d_block_m=self.scenario.d_block_m, style=self.scenario.style,
                units=self.scenario.units, service_time_min=self.scenario.service_time_min,
                capacity_divisor=self.scenario.capacity_divisor),
            capacity_per_unit=round(self.capacity_per_unit, 6), depot_access=self.depot_access,
            flood_blocked_links=list(self.flood_blocked_links), closed_links=list(self.closed_links),
            slowed_links=list(self.slowed_links),
            zones=[dict(zone_id=z.zone_id, intervention=z.intervention, water_level_m=round(z.water_level_m, 4),
                        severity=round(z.severity, 4), risk=z.risk, demand=round(z.demand, 4), zone_state=z.zone_state)
                   for z in self.zones],
            headline=dict(unmet_demand=round(self.unmet_demand, 4), served_demand=round(self.served_demand, 4),
                          demand_total=round(self.demand_total, 4),
                          demand_total_no_intervention=round(self.demand_total_no_intervention, 4),
                          demand_avoided=round(self.demand_avoided, 4),
                          coverage=None if self.coverage is None else round(self.coverage, 4)),
            plan=self.plan.as_dict())


def reference_demand_total(world: World, models) -> float:
    """D_ref: total demand of all zones at the reference rainfall with no intervention (equals `Runner.d_ref`)."""
    state = build_residual_state(world, G.REFERENCE_RAINFALL_MM_HR)
    return sum(predict_impact(world, state, models).demand_by_zone().values())


def run_integrated(world: World, models, d_ref: float, scenario: IntegratedScenario) -> IntegratedResult:
    """Run the integrated flow for one scenario (see the module docstring). Pure orchestration over the existing engines."""
    if not d_ref > 0:
        raise ValueError("d_ref must be positive")
    imap = scenario.intervention_map(world)
    gsc = scenario.grid_scenario()
    state = build_residual_state(world, scenario.rainfall_mm_hr, imap)
    demand = predict_impact(world, state, models).demand_by_zone()
    baseline = predict_impact(world, build_residual_state(world, scenario.rainfall_mm_hr), models).demand_by_zone()
    mult = C.multipliers(world, state, gsc)
    graph = C.effective_graph(world, mult)
    c = d_ref / scenario.capacity_divisor
    plan = P.plan_coverage_max(world, graph, scenario.service_time_min, demand, c, scenario.units,
                               label="Plan A (integrated)")
    total, base_total = sum(demand.values()), sum(baseline.values())
    served = plan.served_demand
    zones = tuple(ZoneRow(z.zone_id, imap[z.zone_id], z.water_level_m, z.severity, z.risk, demand[z.zone_id],
                          plan.zone_states.get(z.zone_id, "not_run")) for z in state.zones)
    coverage = None if plan.status == "solver_failure" else (served / total if total > 0 else 0.0)
    return IntegratedResult(
        scenario=scenario, zones=zones, flood_blocked_links=tuple(state.blocked_link_ids),
        closed_links=tuple(k for k, m in mult.items() if m == 0), slowed_links=tuple(k for k, m in mult.items() if 0 < m < 1),
        depot_access=C.depot_has_access(world, graph), plan=plan, demand_total=total, demand_total_no_intervention=base_total,
        demand_avoided=base_total - total, served_demand=served, unmet_demand=total - served, coverage=coverage,
        capacity_per_unit=c)


def compare_interventions(world: World, models, d_ref: float, scenario: IntegratedScenario,
                          interventions=None) -> list:
    """The same scenario under the SAME intervention in every zone, for each name (default: all of `simulator.INTERVENTIONS`),
    in that order. Interventions are predefined scenarios here; nothing in this function chooses a drainage layout."""
    names = tuple(interventions) if interventions is not None else tuple(sim.INTERVENTIONS)
    return [(name, run_integrated(world, models, d_ref, IntegratedScenario(
        scenario.rainfall_mm_hr, scenario.d_block_m, scenario.style, scenario.units, scenario.service_time_min,
        scenario.capacity_divisor, tuple(sorted((z.zone_id, name) for z in world.zones))))) for name in names]
