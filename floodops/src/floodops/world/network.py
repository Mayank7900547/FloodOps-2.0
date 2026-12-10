"""Road graph and detour report for the Stage 1 world.

The graph is compatible with floodops.roadgraph.apply_failures /
shortest_path_minutes: the edge attribute `chokepoint` holds the failure id.
"""

from __future__ import annotations
import networkx as nx
from .. import geography as geo
from ..roadgraph import apply_failures, shortest_path_minutes
from .model import World
from .provenance import BANNER

GEN = "floodops.world.network"


def build_road_graph(world: World) -> nx.Graph:
    g = nx.Graph()
    g.graph["provenance"] = world.provenance.as_dict()
    g.graph["banner"] = BANNER
    p = world.provenance.as_dict()
    for nid, attrs in geo.NODES.items():
        g.add_node(nid, provenance=p, **attrs)
    for l in world.links:
        g.add_edge(l.a, l.b, road=l.road, length_km=l.length_km, lanes=l.lanes,
                   chokepoint=l.failure_id, base_minutes=l.base_minutes,
                   available=True, kind=l.kind, link_id=l.link_id,
                   provenance=l.provenance.as_dict())
    return g


def detour_report(world: World, failed: list[str]) -> dict:
    """Per-zone travel minutes depot -> zone centre, baseline vs failed."""
    g = build_road_graph(world)
    gf = apply_failures(g, failed)
    rows = {}
    for z in world.zones:
        base, _ = shortest_path_minutes(g, world.resources.depot_node, z.center_node)
        now, path = shortest_path_minutes(gf, world.resources.depot_node, z.center_node)
        rows[z.zone_id] = dict(
            baseline_min=round(base, 2),
            failed_min=None if now is None else round(now, 2),
            reachable=now is not None,
            increase_pct=None if now is None else round((now - base) / base * 100, 1),
            path=path)
    return dict(failed=list(failed), zones=rows, banner=BANNER,
                provenance=dict(world.provenance.as_dict(), generator=GEN))
