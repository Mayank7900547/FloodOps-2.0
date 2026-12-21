"""Builds the JSON the standalone drainage dashboard consumes: model results for the five scenarios plus map geometry.

All numbers come from model.run_scenario; geometry comes from the project's zone cells and OSM road extract.
Nothing about water levels, reductions, road classes or takeaways is computed in the browser.
"""
from __future__ import annotations
import json
from pathlib import Path
from . import model as M

ROOT = Path(__file__).resolve().parents[3]
ROADS = ROOT / "data" / "raw" / "osm_roads_andheri_east.json"
ZONES_GEOJSON = Path(__file__).with_name("data") / "zones.geojson"
PRIMARY = {"motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link"}
SECONDARY = {"secondary", "secondary_link", "tertiary", "tertiary_link"}
CONTEXT = {"residential", "living_street", "unclassified"}


def _inside(pt, ring):
    x, y = pt; ins = False
    for i in range(len(ring)):
        x1, y1 = ring[i]; x2, y2 = ring[(i + 1) % len(ring)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1: ins = not ins
    return ins


def zone_polygons() -> dict:
    g = json.loads(ZONES_GEOJSON.read_text(encoding="utf-8"))
    out = {}
    for f, z in zip(g["features"], M.ZONES):
        assert f["properties"]["zone_id"].startswith("zone_")
        out[z] = {"name": f["properties"]["zone_name"], "ring": f["geometry"]["coordinates"][0], "area_km2": f["properties"].get("area_km2")}
    return out


def road_segments(zones: dict) -> dict:
    """OSM ways split wherever they cross a zone boundary; each piece carries its zone and class (primary / secondary / context)."""
    raw = json.loads(ROADS.read_text(encoding="utf-8")); els = raw["elements"]
    nodes = {e["id"]: (e["lon"], e["lat"]) for e in els if e["type"] == "node"}
    rings = {z: d["ring"] for z, d in zones.items()}
    allx = [p[0] for r in rings.values() for p in r]; ally = [p[1] for r in rings.values() for p in r]
    bb = (min(allx), min(ally), max(allx), max(ally))
    cache = {}
    def zone_of(pt):                                                  # "-" = outside the six zones (shown only as faint geographic context)
        k = (round(pt[0], 5), round(pt[1], 5))
        if k not in cache:
            cache[k] = next((z for z, r in rings.items() if _inside(pt, r)), "-") if bb[0] <= pt[0] <= bb[2] and bb[1] <= pt[1] <= bb[3] else "-"
        return cache[k]
    out = {"primary": [], "secondary": [], "context": [], "outside": []}
    for e in els:
        if e["type"] != "way": continue
        hw = e.get("tags", {}).get("highway")
        cls = "primary" if hw in PRIMARY else "secondary" if hw in SECONDARY else "context" if hw in CONTEXT else None
        if not cls: continue
        pts = [nodes[n] for n in e["nodes"] if n in nodes]
        cur, curz = [], None
        def flush():
            if len(cur) > 1 and curz is not None:
                (out["outside"] if curz == "-" else out[cls]).append({"z": curz, "k": cls, "c": cur})
        for p in pts:
            z = zone_of(p)
            if curz is not None and z != curz:
                cur.append(p); flush(); cur = [p]
            else: cur.append(p)
            curz = z
        flush()
    r5 = lambda c: [[round(x, 5), round(y, 5)] for x, y in c]
    return {k: [{"z": s["z"], **({"k": s["k"]} if k == "outside" else {}), "c": r5(s["c"])} for s in v] for k, v in out.items()}


def build_payload(cfg: dict | None = None) -> dict:
    cfg = cfg or M.load_config(); results = M.run_all(cfg); zones = zone_polygons()
    return {
        "meta": {**cfg["meta"], "config_hash": M.config_hash(cfg)[:8], "study_area": cfg["baseline"]["study_area"],
                 "scenario_time": "Jan 27, 2025, 14:30", "limitations": cfg["meta"]["description"]},
        "legend": {"depth_breaks_m": cfg["flood_depth_classes_m"], "road_rules": cfg["road_rules"], "critical_rule": cfg["critical_locations"]["affected_definition"],
                   "assets_note": cfg["drain_assets"]["note"], "fractions_note": cfg["effect_fraction"]["method"], "reference_labels_note": cfg["reference_labels_provenance"]},
        "scenarios": [{"id": s["id"], "name": s["name"], "short": s["short"], "explanation": s["explanation"]} for s in cfg["scenarios"]],
        "results": results,
        "takeaways": [M.takeaways(results, i) for i in range(5)],
        "geometry": {"zones": zones, "roads": road_segments(zones), "critical": M.critical_locations(cfg)},
    }


def result_for(sid: int, cfg: dict | None = None) -> dict:
    """What the live server returns for one Run: the model output for that scenario, always computed from the baseline."""
    cfg = cfg or M.load_config(); results = M.run_all(cfg)
    return {"result": results[sid], "takeaways": M.takeaways(results, sid)}
