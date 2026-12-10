"""Build the Stage 1 world. Inherited values are READ from geography.py;
only the provisional detours (defaults.py) are added. Deterministic; the
seed is recorded in provenance (no RNG is drawn in Stage 1)."""

from __future__ import annotations
from .. import geography as geo
from ..roadgraph import haversine_km
from . import defaults as d
from .model import (Zone, Facility, ResourcePool, RoadLink, DrainSegment,
                    FailureLink, World)
from .provenance import Provenance

GEN = "floodops.world.builder.build_world"


def _minutes(length_km: float, lanes: int) -> float:
    # same formula as roadgraph.build_graph
    return round(length_km / (18 + 6 * lanes) * 60, 2)


def build_world(seed: int = d.DEFAULT_SEED) -> World:
    def prov(basis):
        return Provenance(seed=seed, generator=GEN, basis=basis)

    inherited = ("place names/coordinates real; network, capacities and "
                 "failures modeled (from floodops.geography)")
    provisional = "provisional default (see world.defaults.PROVISIONAL_DEFAULTS)"

    zones = tuple(
        Zone(zid, z["name"], z["center_node"], z["population_density"],
             z["elevation_m"], prov(inherited))
        for zid, z in geo.CATCHMENTS.items())

    facilities = tuple(
        Facility(nid, n["name"], n["kind"],
                 n.get("capacity", n.get("resources")), prov(inherited))
        for nid, n in geo.NODES.items()
        if n["kind"] in ("hospital", "shelter", "depot"))

    dep = geo.NODES[geo.DEPOT]
    resources = ResourcePool(geo.DEPOT, d.RESOURCE_UNIT_TYPE, dep["resources"],
                             prov("unit count from geography depot; type provisional (P5)"))

    links = []
    for a, b, road, km, lanes, fid in geo.EDGES:
        lid = fid or f"{a}__{b}"
        links.append(RoadLink(lid, a, b, road, km, lanes, fid, "existing",
                              _minutes(km, lanes), prov(inherited)))
    detour_ids = {}
    for lid, a, b, bypassed in d.DETOUR_LINKS:
        na, nb = geo.NODES[a], geo.NODES[b]
        km = round(haversine_km(na["lat"], na["lon"], nb["lat"], nb["lon"])
                   * d.DETOUR_CIRCUITY, 1)
        name = f"provisional detour: {na['name']} - {nb['name']}"
        links.append(RoadLink(lid, a, b, name, km, d.DETOUR_LANES, None,
                              "detour", _minutes(km, d.DETOUR_LANES), prov(provisional)))
        detour_ids.setdefault(bypassed, []).append(lid)

    drains = tuple(
        DrainSegment(z, s["capacity_l_s"], s["blockage"], s["has_secondary"],
                     prov("synthetic drainage (from floodops.geography)"))
        for z, s in geo.DRAIN_SEGMENTS.items())

    failures = tuple(
        FailureLink(fid, e[0], e[1], d.FAILURE_ROLES[fid],
                    tuple(detour_ids.get(fid, ())), prov(inherited + "; role provisional (P4)"))
        for e in geo.EDGES if (fid := e[5]))

    return World(zones, facilities, resources, tuple(links), drains, failures,
                 prov("Stage 1 simulated world: real places, modeled network"))
