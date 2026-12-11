"""Frozen, provenance-carrying model objects for the Stage 1 simulated world.

`provenance` is a REQUIRED field (no default) on every class, so no world
object can be constructed without it.
"""

from __future__ import annotations
from dataclasses import dataclass
from .provenance import Provenance, BANNER


@dataclass(frozen=True)
class Zone:
    zone_id: str
    name: str
    center_node: str
    population_density: float
    elevation_m: float
    provenance: Provenance


@dataclass(frozen=True)
class Facility:
    node_id: str
    name: str
    kind: str  # "hospital" | "shelter" | "depot"
    capacity: int | None
    provenance: Provenance


@dataclass(frozen=True)
class ResourcePool:
    depot_node: str
    unit_type: str
    units: int
    provenance: Provenance


@dataclass(frozen=True)
class RoadLink:
    link_id: str
    a: str
    b: str
    road: str
    length_km: float
    lanes: int
    failure_id: str | None   # failure link this road IS (e.g. "bridge_1")
    kind: str                # "existing" | "detour"
    base_minutes: float
    provenance: Provenance


@dataclass(frozen=True)
class DrainSegment:
    zone_id: str
    capacity_l_s: float
    blockage: float
    has_secondary: bool
    provenance: Provenance


@dataclass(frozen=True)
class FailureLink:
    failure_id: str
    a: str
    b: str
    role: str                # first_disruption | second_disruption | future_scenario
    bypassed_by: tuple[str, ...]  # detour link ids that give an alternative
    provenance: Provenance


@dataclass(frozen=True)
class World:
    zones: tuple[Zone, ...]
    facilities: tuple[Facility, ...]
    resources: ResourcePool
    links: tuple[RoadLink, ...]
    drains: tuple[DrainSegment, ...]
    failures: tuple[FailureLink, ...]
    provenance: Provenance

    def all_objects(self):
        yield from self.zones
        yield from self.facilities
        yield self.resources
        yield from self.links
        yield from self.drains
        yield from self.failures
        yield self

    def summary(self) -> dict:
        return dict(
            banner=BANNER,
            provenance=self.provenance.as_dict(),
            zones=len(self.zones),
            facilities=len(self.facilities),
            resource_units=self.resources.units,
            links=len(self.links),
            detours=sum(l.kind == "detour" for l in self.links),
            drain_segments=len(self.drains),
            failure_links=[f.failure_id for f in self.failures],
        )
