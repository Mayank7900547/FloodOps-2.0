"""Flood-closure model: simulator depths -> per-link speed multipliers -> routing graph.

Depth source is the rule-based simulator (via the Stage 2 residual state), NOT the ML layer.
Link depth = depth of the link's nearest zone (provisional P10); closures are not
geographically validated. Hospital and shelter spur links are leaves and are left out of
the routing graph (they cannot shorten any depot-to-zone route).
"""
from __future__ import annotations
import networkx as nx
from ..world.model import World
from ..world.residual import ResidualFloodState, link_zone_map
from .grid import Scenario, speed_multiplier

from .stress_library import SPUR_NODE_KINDS as SPUR_KINDS, is_spur   # single definition (stress_library.py)


def routing_links(world: World):
    return [l for l in world.links if not is_spur(l)]


def link_depths(world: World, state: ResidualFloodState) -> dict[str, float]:
    zmap = link_zone_map(world)
    depth = {z.zone_id: z.water_level_m for z in state.zones}
    return {l.link_id: depth[zmap[l.link_id]] for l in routing_links(world)}


def multipliers(world: World, state: ResidualFloodState, sc: Scenario,
                depot_access_exempt: bool = False) -> dict[str, float]:
    """link_id -> speed multiplier (0 = closed). depot_access_exempt is a DIAGNOSTIC variant
    (the depot's own access link is never closed); it is NOT part of the agreed contract."""
    d = link_depths(world, state)
    depot = world.resources.depot_node
    out = {}
    for l in routing_links(world):
        m = speed_multiplier(d[l.link_id], sc.d_block_m, sc.d_free_m)
        if depot_access_exempt and depot in (l.a, l.b):
            m = 1.0
        out[l.link_id] = m
    return out


def effective_graph(world: World, mult: dict[str, float]) -> nx.Graph:
    g = nx.Graph()
    for l in routing_links(world):
        g.add_node(l.a); g.add_node(l.b)
    for l in routing_links(world):
        m = mult[l.link_id]
        if m > 0:
            assert not g.has_edge(l.a, l.b), f"duplicate node pair {l.a}-{l.b}"
            g.add_edge(l.a, l.b, link_id=l.link_id, w=l.base_minutes / m)
    return g


def depot_has_access(world: World, g: nx.Graph) -> bool:
    """Mechanical pre-solver check: does the depot reach ANY zone centre?"""
    dep = world.resources.depot_node
    return any(c in g and dep in g and nx.has_path(g, dep, c) for c in (z.center_node for z in world.zones))
