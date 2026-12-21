"""Standalone, synthetic drainage-intervention model for FloodOps 2.0.

One source of truth: scenario_config.json.  Every output (KPIs, table, chart, map classes, takeaways)
is computed here from that config.  Pure functions: no shared state, so a run always starts from the
baseline (no stacking) and the same inputs always give the same result.

It does not use floodops.simulator, move water between zones, conserve volume or run hydraulics.
"""
from __future__ import annotations
import hashlib, json, math
from pathlib import Path

CONFIG_PATH = Path(__file__).with_name("scenario_config.json")
ZONES = ["Z1", "Z2", "Z3", "Z4", "Z5", "Z6"]


def load_config(path=None) -> dict:
    return json.loads(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))


def config_hash(cfg: dict) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def validate_config(cfg: dict) -> None:
    ids = [s["id"] for s in cfg["scenarios"]]
    if ids != [0, 1, 2, 3, 4]: raise ValueError("scenarios must be ids 0..4 in order")
    for z in ZONES:
        if z not in cfg["baseline"]["zones"] or z not in cfg["approved_combined_outputs_m"]: raise ValueError(f"zone {z} missing")
    r = cfg["road_rules"]
    if not r["open_max_m"] < r["partial_max_m"]: raise ValueError("road thresholds must be increasing")


def effect_fraction(cfg: dict, sid: int) -> float:
    """f_k = (R0 - Rk) / (R0 - R4); R values are the approved reference overall levels, used only to calibrate."""
    sc = cfg["scenarios"]
    r0 = sc[0]["reference_overall_level_m"]
    r4 = cfg["approved_combined_outputs_m"]
    ref4 = 1.20      # approved reference overall level of scenario 4 (calibration input only)
    if sid == 0: return 0.0
    if sid == 4: return 1.0
    return (r0 - sc[sid]["reference_overall_level_m"]) / (r0 - ref4)


def round_half_up(x: float, nd: int = 2) -> float:
    """Display rounding used by the approved reference tables (56.25 -> 56.3). Python's round() is half-to-even and would give 56.2."""
    from decimal import Decimal, ROUND_HALF_UP
    return float(Decimal(repr(round(x, 9))).quantize(Decimal(1).scaleb(-nd), rounding=ROUND_HALF_UP))


def best_scenario_id(results: list[dict]) -> int:
    """The model's objective: the lowest mean zone water level (not a claim that it is universally optimal)."""
    return min(results, key=lambda r: r["overall"]["selected_m"])["scenario"]["id"]


def mean(xs) -> float:
    xs = list(xs); return sum(xs) / len(xs)


def reduction_pct(baseline: float, selected: float) -> float:
    """(baseline - selected) / baseline * 100: the actual water-level reduction."""
    return (baseline - selected) / baseline * 100.0


def road_class(level: float, rules: dict) -> str:
    if level <= rules["open_max_m"]: return "open"
    if level <= rules["partial_max_m"]: return "partial"
    return "blocked"


def depth_class(level: float, classes) -> int:
    """index 0..4 for <0.5, 0.5-1.0, 1.0-2.0, 2.0-3.0, >3.0"""
    return sum(level > c for c in classes)


def risk_class(overall: float, bands: dict) -> str:
    return "Low" if overall < bands["low_below_m"] else "Medium" if overall < bands["medium_below_m"] else "High"


def zone_levels(cfg: dict, sid: int) -> dict:
    base = {z: cfg["baseline"]["zones"][z]["level_m"] for z in ZONES}
    sel4 = cfg["approved_combined_outputs_m"]
    ov = cfg["effect_fraction"].get("zone_fraction_override", {})
    out = {}
    for z in ZONES:
        f = ov.get(str(sid), {}).get(z, effect_fraction(cfg, sid))
        out[z] = round(base[z] - f * (base[z] - sel4[z]), 6)
    return out


def critical_locations(cfg: dict) -> list[dict]:
    """The configured critical facilities (hospitals + shelters), each assigned to the nearest of the six zone points (read-only use of floodops.geography)."""
    from floodops import geography as G
    zpts = {f"Z{i + 1}": G.NODES[c["center_node"]] for i, c in enumerate(G.CATCHMENTS.values())}      # the six zone centre junctions
    kinds = cfg["critical_locations"]["kinds"]
    def d2(a, b): return (a["lat"] - b["lat"]) ** 2 + ((a["lon"] - b["lon"]) * math.cos(math.radians(19.11))) ** 2
    out = []
    for n, node in G.NODES.items():
        if node["kind"] in kinds:
            out.append({"name": node["name"], "kind": node["kind"], "zone": min(zpts, key=lambda z: d2(node, zpts[z])), "lat": node["lat"], "lon": node["lon"]})
    return out


def asset_locations(cfg: dict, sc: dict) -> dict:
    """Where Drain A and Drain B sit in this scenario (synthetic placements anchored to real junction nodes)."""
    from floodops import geography as G
    a, b = cfg["drain_assets"]["drain_a"], cfg["drain_assets"]["drain_b"]
    an = a["relocated_node"] if sc["drain_a"]["relocated"] else a["node"]
    pt = lambda n: {"node": n, "lat": G.NODES[n]["lat"], "lon": G.NODES[n]["lon"]}
    return {"drain_a": pt(an), "drain_b": pt(b["node"])}


def run_scenario(cfg: dict, sid: int) -> dict:
    validate_config(cfg)
    if sid not in range(len(cfg["scenarios"])): raise ValueError(f"unknown scenario id {sid!r}")
    sc = cfg["scenarios"][sid]; base = {z: cfg["baseline"]["zones"][z]["level_m"] for z in ZONES}
    sel = zone_levels(cfg, sid); rules = cfg["road_rules"]; cl = cfg["flood_depth_classes_m"]
    rows = []
    for z in ZONES:
        rows.append({"zone": z, "name": cfg["baseline"]["zones"][z]["name"], "baseline_m": base[z], "selected_m": sel[z],
                     "change_m": round(base[z] - sel[z], 6), "reduction_pct": reduction_pct(base[z], sel[z]),
                     "road": road_class(sel[z], rules), "baseline_road": road_class(base[z], rules),
                     "depth_class": depth_class(sel[z], cl), "baseline_depth_class": depth_class(base[z], cl)})
    b_overall, s_overall = mean(base.values()), mean(sel.values())
    crit = critical_locations(cfg); thr = cfg["critical_locations"]["affected_above_m"]
    aff = lambda lv: sum(1 for c in crit if lv[c["zone"]] > thr)
    count = lambda key, k: sum(1 for r in rows if r[key] == k)
    open_def = (lambda key: count(key, "open") + (count(key, "partial") if rules["roads_open_counts_partial"] else 0))
    h = config_hash(cfg)[:8]
    return {
        "scenario": {"id": sid, "name": sc["name"], "short": sc["short"], "explanation": sc["explanation"]},
        "assets": {"drain_a": {"status": "existing", **sc["drain_a"], "location": asset_locations(cfg, sc)["drain_a"]},
                   "drain_b": {"status": "installed" if sc["drain_b"]["installed"] else "proposed", **sc["drain_b"], "location": asset_locations(cfg, sc)["drain_b"]}},
        "effect_fraction": effect_fraction(cfg, sid),
        "rainfall_mm_hr": cfg["baseline"]["rainfall_mm_hr"],
        "zones": rows,
        "overall": {"baseline_m": b_overall, "selected_m": s_overall, "change_m": b_overall - s_overall, "reduction_pct": reduction_pct(b_overall, s_overall), "aggregation": "arithmetic mean of six zones"},
        "roads": {"open": open_def("road"), "partial": count("road", "partial"), "blocked": count("road", "blocked"), "of": len(ZONES),
                  "baseline_open": open_def("baseline_road"), "definition": "open" if not rules["roads_open_counts_partial"] else "open + partially open"},
        "critical_locations": {"total": len(crit), "affected": aff(sel), "baseline_affected": aff(base), "no_longer_affected": aff(base) - aff(sel), "rule": cfg["critical_locations"]["affected_definition"],
                               "items": [{**c, "affected": sel[c["zone"]] > thr, "baseline_affected": base[c["zone"]] > thr} for c in crit]},
        "zones_improved": sum(1 for r in rows if r["change_m"] > 1e-9), "zones_total": len(ZONES),
        "flood_risk": {"baseline": risk_class(b_overall, cfg["flood_risk_bands"]), "selected": risk_class(s_overall, cfg["flood_risk_bands"])},
        "provenance": {"synthetic": True, "config_version": cfg["meta"]["config_version"], "config_hash": h,
                       "base_flood_state_version": f"drainage-flood-state:baseline:{h}", "flood_state_version": f"drainage-flood-state:s{sid}:{h}",
                       "driven_by_simulator": False, "assumptions": ["equal zone weights for the overall level", "same effect fraction in every zone", "synthetic road thresholds", "no water transfer or hydraulics"]},
    }


def run_all(cfg: dict | None = None) -> list[dict]:
    cfg = cfg or load_config()
    return [run_scenario(cfg, i) for i in range(5)]


def takeaways(results: list[dict], sid: int) -> list[str]:
    """Data-derived statements for the selected scenario; nothing here is static text about a particular scenario."""
    r = results[sid]; best = results[best_scenario_id(results)]
    z = r["zones"]; ch = [x["change_m"] for x in z]; ov = r["overall"]; f2 = lambda v: f"{round_half_up(v, 2):.2f}"; f1 = lambda v: f"{round_half_up(v, 1):.1f}"
    if sid == 0: return ["Baseline: no intervention is applied.", f"Mean zone water level is {f2(ov['selected_m'])} m (unweighted mean of six zones).",
                         f"Roads open: {r['roads']['open']} / {r['roads']['of']}; flood risk is {r['flood_risk']['selected']} (synthetic bands)."]
    return [f"Best overall outcome in this model: {best['scenario']['name']} (lowest mean level, {f2(best['overall']['selected_m'])} m).",
            f"Selected {r['scenario']['name']}: mean level {f2(ov['baseline_m'])} \u2192 {f2(ov['selected_m'])} m ({f1(ov['reduction_pct'])}% water-level reduction); {r['zones_improved']} of {r['zones_total']} zones lower ({f2(min(ch))} \u2013 {f2(max(ch))} m).",
            f"Roads open {r['roads']['baseline_open']} / {r['roads']['of']} \u2192 {r['roads']['open']} / {r['roads']['of']} ({r['roads']['partial']} partially open); flood risk {r['flood_risk']['baseline']} \u2192 {r['flood_risk']['selected']} (synthetic bands)."]
