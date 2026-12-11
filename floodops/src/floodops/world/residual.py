"""Stage 2: ResidualFloodState -- the flooding that REMAINS in each zone after
the chosen (preventive) drainage intervention, plus which road links are
flood-blocked as a result.

This wraps the existing drainage intervention simulator; it does not change
ScenarioResult or simulator behaviour. It reports link accessibility ONLY: it
never edits the road graph, routing, optimization or allocation. Preventive
drainage interventions (this module) stay distinct from adaptive emergency
response (later stages).
"""

from __future__ import annotations
from dataclasses import dataclass

from .. import geography as geo
from .. import simulator as sim
from ..roadgraph import haversine_km
from . import defaults as d
from .model import World
from .provenance import Provenance, BANNER

GEN = "floodops.world.residual.build_residual_state"


@dataclass(frozen=True)
class DrainageState:
    nominal_capacity_l_s: float      # capacity after intervention, before blockage
    blockage: float                  # blockage fraction after intervention
    effective_capacity_l_s: float
    inflow_l_s: float
    discharge_l_s: float
    overflow_ratio: float            # max(0, inflow/effective - 1)
    flood_reduction_pct: float       # vs. no intervention


@dataclass(frozen=True)
class ZoneFloodState:
    zone_id: str
    rainfall_mm_hr: float
    intervention: str                # the applied preventive intervention
    severity: float                  # water_level / MAX_WATER_LEVEL_M, in [0, 1]
    risk: str                        # SAFE / LOW / MODERATE / HIGH / CRITICAL
    water_level_m: float
    drainage: DrainageState
    provenance: Provenance


@dataclass(frozen=True)
class LinkAccessibility:
    link_id: str
    a: str
    b: str
    zone_id: str                     # nearest zone centre to link midpoint
    water_level_m: float             # residual water level of that zone
    blocked_threshold_m: float
    accessible: bool                 # False iff water_level_m >= threshold
    provenance: Provenance


@dataclass(frozen=True)
class ResidualFloodState:
    rainfall_mm_hr: float
    blocked_threshold_m: float
    zones: tuple[ZoneFloodState, ...]
    links: tuple[LinkAccessibility, ...]
    provenance: Provenance

    def zone(self, zone_id: str) -> ZoneFloodState:
        return next(z for z in self.zones if z.zone_id == zone_id)

    def link(self, link_id: str) -> LinkAccessibility:
        return next(l for l in self.links if l.link_id == link_id)

    @property
    def blocked_link_ids(self) -> tuple[str, ...]:
        return tuple(l.link_id for l in self.links if not l.accessible)

    def all_objects(self):
        yield from self.zones
        yield from self.links
        yield self

    def summary(self) -> dict:
        return dict(
            banner=BANNER, provenance=self.provenance.as_dict(),
            rainfall_mm_hr=self.rainfall_mm_hr,
            blocked_threshold_m=self.blocked_threshold_m,
            interventions={z.zone_id: z.intervention for z in self.zones},
            risk={z.zone_id: z.risk for z in self.zones},
            blocked_links=list(self.blocked_link_ids))


def link_zone_map(world: World) -> dict[str, str]:
    """link_id -> nearest zone id, by link midpoint to zone centre node."""
    centres = [(z.zone_id, geo.NODES[z.center_node]) for z in world.zones]
    out = {}
    for l in world.links:
        na, nb = geo.NODES[l.a], geo.NODES[l.b]
        mlat, mlon = (na["lat"] + nb["lat"]) / 2, (na["lon"] + nb["lon"]) / 2
        out[l.link_id] = min(
            centres, key=lambda c: haversine_km(mlat, mlon, c[1]["lat"], c[1]["lon"]))[0]
    return out


def build_residual_state(world: World, rainfall_mm_hr: float,
                         intervention_by_zone: dict[str, str] | None = None,
                         blocked_threshold_m: float = d.DEFAULT_BLOCKED_WATER_LEVEL_M
                         ) -> ResidualFloodState:
    intervention_by_zone = dict(intervention_by_zone or {})
    zone_ids = [z.zone_id for z in world.zones]
    unknown = set(intervention_by_zone) - set(zone_ids)
    if unknown:
        raise ValueError(f"unknown zone(s) in intervention_by_zone: {sorted(unknown)}")
    if rainfall_mm_hr < 0 or blocked_threshold_m < 0:
        raise ValueError("rainfall and threshold must be non-negative")

    seed = world.provenance.seed
    def prov(basis):
        return Provenance(seed=seed, generator=GEN, basis=basis)

    drains = {x.zone_id: dict(capacity_l_s=x.capacity_l_s, blockage=x.blockage,
                              has_secondary=x.has_secondary) for x in world.drains}

    zstates = []
    for zid in zone_ids:
        iv = intervention_by_zone.get(zid, "none")
        r = sim.run_scenario(zid, iv, rainfall_mm_hr, drains=drains)
        cap, blk = sim._drain_after(zid, iv, drains)
        eff = cap * (1 - blk)
        inflow = sim.REFERENCE_INFLOW_L_S[zid] * rainfall_mm_hr / sim.REFERENCE_RAINFALL_MM_HR
        overflow = max(0.0, inflow / eff - 1.0) if eff > 0 else 10.0
        zstates.append(ZoneFloodState(
            zone_id=zid, rainfall_mm_hr=rainfall_mm_hr, intervention=iv,
            severity=round(min(1.0, max(0.0, r.water_level_m / sim.MAX_WATER_LEVEL_M)), 4),
            risk=r.risk, water_level_m=r.water_level_m,
            drainage=DrainageState(
                nominal_capacity_l_s=round(cap, 1), blockage=round(blk, 4),
                effective_capacity_l_s=r.effective_capacity_l_s,
                inflow_l_s=r.inflow_l_s, discharge_l_s=r.discharge_l_s,
                overflow_ratio=round(overflow, 4),
                flood_reduction_pct=r.flood_reduction_pct),
            provenance=prov("hydraulic-proxy simulator output (floodops.simulator); "
                            "not a calibrated hydrology model")))

    level = {z.zone_id: z.water_level_m for z in zstates}
    zmap = link_zone_map(world)
    lstates = tuple(
        LinkAccessibility(
            link_id=l.link_id, a=l.a, b=l.b, zone_id=zmap[l.link_id],
            water_level_m=level[zmap[l.link_id]],
            blocked_threshold_m=blocked_threshold_m,
            accessible=level[zmap[l.link_id]] < blocked_threshold_m,
            provenance=prov("provisional flood-blocking rule P9/P10 "
                            "(world.defaults.PROVISIONAL_DEFAULTS)"))
        for l in world.links)

    return ResidualFloodState(rainfall_mm_hr, blocked_threshold_m, tuple(zstates),
                              lstates, prov("Stage 2 residual flood state over the Stage 1 world"))
