"""Read-only: for every skeleton edge, route between the two node positions on the
checked OSM roads extract (straight segment lengths, undirected, drivable classes,
service roads excluded) and compare with the hand-typed length. Prints a table."""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import networkx as nx
from derive_depot_edge import build, snap
from floodops import geography as geo

def route(g, nodes, a, b):
    na, da = snap(g, nodes, a["lat"], a["lon"]); nb, db = snap(g, nodes, b["lat"], b["lon"])
    if not nx.has_path(g, na, nb):
        return None, da, db, []
    path = nx.shortest_path(g, na, nb, weight="w")
    km = nx.shortest_path_length(g, na, nb, weight="w") / 1000
    return km, da, db, [g[u][v]["name"] for u, v in zip(path, path[1:])]

if __name__ == "__main__":
    from collections import Counter
    g, nodes = build()
    print(f"{'edge':44} {'typed':>6} {'osm':>6} {'ratio':>6} {'snapA':>6} {'snapB':>6}  top road names")
    for a, b, road, km, lanes, fid in geo.EDGES:
        r, da, db, names = route(g, nodes, geo.NODES[a], geo.NODES[b])
        top = ", ".join(n for n, _ in Counter(names).most_common(2))
        print(f"{a+'-'+b:44} {km:6.2f} {('%.2f'%r) if r else 'NONE':>6} {(r/km if r else float('nan')):6.2f} {da:6.0f} {db:6.0f}  {top}")
