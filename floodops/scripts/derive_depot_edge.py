"""Derive the real road length between the Marol Fire Brigade (depot location,
OSM relation 21105810) and the Marol Naka skeleton node, from the checked OSM
roads extract. Straight segment length, undirected, drivable classes only
(service roads excluded) -- same convention as the earlier hybrid-edge analysis.
Read-only: prints numbers, changes nothing."""
import json, math, pathlib, sys
import networkx as nx

RAW = pathlib.Path(__file__).resolve().parents[1] / "data" / "raw" / "osm_roads_andheri_east.json"
DRIVABLE = {"motorway","trunk","primary","secondary","tertiary","unclassified","residential",
            "living_street","motorway_link","trunk_link","primary_link","secondary_link","tertiary_link"}

def hav(a, b, c, d):
    p = math.pi / 180
    x = math.sin((c-a)*p/2)**2 + math.cos(a*p)*math.cos(c*p)*math.sin((d-b)*p/2)**2
    return 2*6371000*math.asin(math.sqrt(x))

def build():
    els = json.loads(RAW.read_text())["elements"]
    nodes = {e["id"]: (e["lat"], e["lon"]) for e in els if e["type"] == "node"}
    g = nx.Graph(); names = {}
    for e in els:
        if e["type"] != "way" or e.get("tags", {}).get("highway") not in DRIVABLE: continue
        ns = e["nodes"]
        for u, v in zip(ns, ns[1:]):
            if u in nodes and v in nodes:
                L = hav(*nodes[u], *nodes[v])
                if not g.has_edge(u, v) or g[u][v]["w"] > L:
                    g.add_edge(u, v, w=L, name=e["tags"].get("name") or e["tags"].get("ref") or e["tags"]["highway"],
                               hw=e["tags"]["highway"])
    return g, nodes

def snap(g, nodes, lat, lon):
    n = min(g.nodes, key=lambda k: hav(lat, lon, *nodes[k]))
    return n, hav(lat, lon, *nodes[n])

def route_km(a, b):
    g, nodes = build()
    na, da = snap(g, nodes, *a); nb, db = snap(g, nodes, *b)
    path = nx.shortest_path(g, na, nb, weight="w")
    km = nx.shortest_path_length(g, na, nb, weight="w") / 1000
    names = [g[u][v]["name"] for u, v in zip(path, path[1:])]
    hws = [g[u][v]["hw"] for u, v in zip(path, path[1:])]
    return km, da, db, names, hws

if __name__ == "__main__":
    DEPOT = (19.1095612, 72.877878)       # OSM relation 21105810 centre
    MAROL_NAKA = (19.1091, 72.8778)       # skeleton node
    CHAKALA = (19.1115, 72.8609); COOPER = (19.1108, 72.8615)
    for label, a, b in [("depot -> marol_naka", DEPOT, MAROL_NAKA),
                        ("chakala -> cooper_annex (info)", CHAKALA, COOPER)]:
        km, da, db, names, hws = route_km(a, b)
        from collections import Counter
        print(f"{label}: {km:.3f} km  snap {da:.0f} m / {db:.0f} m  roads={Counter(names).most_common(3)} classes={Counter(hws).most_common(2)}")
