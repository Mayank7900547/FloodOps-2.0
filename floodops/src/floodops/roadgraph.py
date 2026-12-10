"""Road network graph built from geography.py, with chokepoint failure support."""

from __future__ import annotations
import math
import networkx as nx

from . import geography as geo


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def build_graph() -> nx.Graph:
    """Build the base road graph (no failures applied)."""
    g = nx.Graph()
    for node_id, attrs in geo.NODES.items():
        g.add_node(node_id, **attrs)
    for a, b, road, length_km, lanes, chokepoint in geo.EDGES:
        # free-flow travel time proxy in minutes: length / assumed speed,
        # degraded by fewer lanes
        speed_kmh = 18 + 6 * lanes
        base_minutes = (length_km / speed_kmh) * 60
        g.add_edge(
            a, b,
            road=road, length_km=length_km, lanes=lanes,
            chokepoint=chokepoint,  # None, "bridge_1", or "bridge_2"
            base_minutes=round(base_minutes, 2),
            available=True,
        )
    return g


def apply_failures(g: nx.Graph, failed_chokepoints: list[str]) -> nx.Graph:
    """Return a copy of g with edges matching any id in failed_chokepoints removed."""
    g2 = g.copy()
    to_remove = []
    for u, v, data in g2.edges(data=True):
        if data.get("chokepoint") in failed_chokepoints:
            to_remove.append((u, v))
    g2.remove_edges_from(to_remove)
    return g2


def shortest_path_minutes(g: nx.Graph, source: str, target: str):
    """Return (minutes, path) or (None, None) if unreachable."""
    try:
        path = nx.shortest_path(g, source, target, weight="base_minutes")
        minutes = nx.shortest_path_length(g, source, target, weight="base_minutes")
        return minutes, path
    except (nx.NetworkXNoPath, nx.NodeNotFound):
        return None, None


def node_coords(node_id):
    n = geo.NODES[node_id]
    return n["lat"], n["lon"]
