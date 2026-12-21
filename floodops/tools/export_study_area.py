"""Export the study-area geometry for the standalone Drainage Simulation from the FloodOps repository (read-only).
Writes assets/study_area.json: road classes (OSM, ODbL), the six zone centres, smoothed zone cells (nearest-centre approximations),
the 14 hospitals and the junction nodes used for drain markers.  Nothing in the repository is modified.
Usage: PYTHONPATH=<repo>/src python3 tools/export_study_area.py --repo-scripts <repo>/scripts --zone-points ../population/inputs/zone_points.json"""
import argparse, json, math, os, sys
import numpy as np
import shapely
from shapely.geometry import Point, MultiPoint, box
ap = argparse.ArgumentParser(); ap.add_argument("--zone-points", required=True); ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "assets", "study_area.json"))
a = ap.parse_args()
from floodops.stage4 import story            # read-only use of the repo's own data builder
D = story.build_dashboard_data()
zp = json.load(open(a.zone_points)); kx, cb = zp["kx_cos_mean_lat"], zp["clip_box_lonlat"]
bx = box(cb["west"] * kx, cb["south"], cb["east"] * kx, cb["north"]); pts = [Point(z["lon"] * kx, z["lat"]) for z in zp["zones"]]
vor = shapely.voronoi_polygons(MultiPoint(pts), extend_to=bx)
def smooth(c):                                  # Chaikin corner cutting: rounded cells for display (still nearest-centre approximations)
    q = c
    for _ in range(3):
        r = []
        for i in range(len(q)):
            p, n = q[i], q[(i + 1) % len(q)]; r += [(p[0] * .75 + n[0] * .25, p[1] * .75 + n[1] * .25), (p[0] * .25 + n[0] * .75, p[1] * .25 + n[1] * .75)]
        q = r
    return q
zones = []
for i, z in enumerate(zp["zones"]):
    cell = [g for g in vor.geoms if g.contains(pts[i])][0].intersection(bx); ring = list(cell.exterior.coords)[:-1]
    ring = [(x / kx, y) for x, y in ring]; ring = smooth(ring)
    zones.append(dict(idx=f"Z{i+1}", zone_id=z["zone_id"], name=z["zone_name"], lat=z["lat"], lon=z["lon"], cell=[[round(y, 6), round(x, 6)] for x, y in ring]))
N = D["map"]["nodes"]
hosp = [dict(id=k, name=v["name"], lat=v["lat"], lon=v["lon"]) for k, v in N.items() if v["kind"] == "hospital"]
junc = {k: dict(name=v["name"], lat=v["lat"], lon=v["lon"]) for k, v in N.items() if v["kind"] in ("junction", "chokepoint", "hub", "node") or k in {z["zone_id"] and D["map"]["zones"][j]["node"] for j, z in enumerate(zones)}}
out = dict(attribution=D["basemap"]["attribution"], roads=D["basemap"]["roads"], zones=zones, hospitals=hosp, nodes={k: dict(name=v["name"], lat=v["lat"], lon=v["lon"], kind=v["kind"]) for k, v in N.items()},
           note="Zone cells are nearest-centre approximations, not surveyed boundaries. Roads: OpenStreetMap contributors, ODbL. Hospital and junction positions are approximate (see repository geography audit).")
json.dump(out, open(a.out, "w"), separators=(",", ":")); print("wrote", os.path.abspath(a.out), os.path.getsize(a.out) // 1024, "KB;", len(zones), "zones,", len(hosp), "hospitals")
