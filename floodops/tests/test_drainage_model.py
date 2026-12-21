"""Acceptance tests for the standalone synthetic drainage model (Stage 1)."""
import copy, json, pytest
from floodops.drainage import model as M

CFG = M.load_config()
REF_BASE = {"Z1": 3.10, "Z2": 3.42, "Z3": 3.36, "Z4": 3.18, "Z5": 3.07, "Z6": 3.21}
REF_S4 = {"Z1": 1.62, "Z2": 1.28, "Z3": 1.47, "Z4": 1.54, "Z5": 1.31, "Z6": 1.36}
REF_S4_ROAD = {"Z1": "partial", "Z2": "open", "Z3": "open", "Z4": "partial", "Z5": "open", "Z6": "open"}

def test_config_is_valid_and_labelled_synthetic():
    M.validate_config(CFG)
    assert CFG["meta"]["synthetic"] and CFG["meta"]["not_driven_by_simulator"]
    assert [s["name"] for s in CFG["scenarios"]] == ["Baseline (Current)", "Clear Drain A", "Clear Drain A + Add Drain B", "Relocate Drain A", "Relocate Drain A + Add Drain B"]

def test_baseline_state_and_assets():
    r = M.run_scenario(CFG, 0)
    assert {z["zone"]: z["baseline_m"] for z in r["zones"]} == REF_BASE
    assert r["assets"]["drain_a"]["blockage_pct"] == 40 and r["assets"]["drain_b"]["status"] == "proposed" and not r["assets"]["drain_b"]["installed"]
    assert r["rainfall_mm_hr"] == 45 and r["zones_improved"] == 0 and r["overall"]["reduction_pct"] == 0

@pytest.mark.parametrize("sid", range(5))
def test_overall_is_the_arithmetic_mean_of_the_zone_rows(sid):
    r = M.run_scenario(CFG, sid)
    assert r["overall"]["selected_m"] == pytest.approx(sum(z["selected_m"] for z in r["zones"]) / 6)
    assert r["overall"]["baseline_m"] == pytest.approx(sum(REF_BASE.values()) / 6)

def test_scenario4_reproduces_the_approved_zone_values_and_corrects_the_overall():
    r = M.run_scenario(CFG, 4)
    assert {z["zone"]: round(z["selected_m"], 2) for z in r["zones"]} == REF_S4
    assert r["overall"]["selected_m"] == pytest.approx(1.43, abs=1e-9)            # NOT the inconsistent 1.20
    assert min(z["selected_m"] for z in r["zones"]) < r["overall"]["selected_m"] < max(z["selected_m"] for z in r["zones"])

def test_reduction_is_the_water_level_formula_not_the_reference_labels():
    for sid in range(5):
        r = M.run_scenario(CFG, sid); o = r["overall"]
        assert o["reduction_pct"] == pytest.approx((o["baseline_m"] - o["selected_m"]) / o["baseline_m"] * 100)
        for z in r["zones"]: assert z["reduction_pct"] == pytest.approx((z["baseline_m"] - z["selected_m"]) / z["baseline_m"] * 100)
    assert round(M.run_scenario(CFG, 4)["zones"][0]["reduction_pct"], 1) == 47.7      # Z1, as in the reference table
    assert all(s["reference_label_pct"] in (0, 30, 35, 40, 45) for s in CFG["scenarios"])
    assert "reference_label" not in json.dumps(M.run_all(CFG))                        # the labels are never output as a metric

def test_outcomes_are_monotonic_across_scenarios():
    res = M.run_all(CFG)
    for a, b in zip(res, res[1:]): assert b["overall"]["selected_m"] < a["overall"]["selected_m"]
    for z in range(6):
        lv = [r["zones"][z]["selected_m"] for r in res]; assert lv == sorted(lv, reverse=True)

def test_no_stacking_between_runs_and_deterministic():
    first = M.run_scenario(CFG, 1)
    M.run_scenario(CFG, 4); M.run_scenario(CFG, 3)
    assert M.run_scenario(CFG, 1) == first
    assert json.dumps(M.run_all(CFG), sort_keys=True) == json.dumps(M.run_all(copy.deepcopy(CFG)), sort_keys=True)

def test_reset_is_exactly_the_baseline_run():
    M.run_scenario(CFG, 4); assert M.run_scenario(CFG, 0)["zones"] == M.run_all(CFG)[0]["zones"]

def test_road_accessibility_rule_matches_the_reference_table_and_one_definition_everywhere():
    r4 = M.run_scenario(CFG, 4)
    assert {z["zone"]: z["road"] for z in r4["zones"]} == REF_S4_ROAD
    assert r4["roads"]["open"] == 4 and r4["roads"]["partial"] == 2 and r4["roads"]["blocked"] == 0
    assert r4["roads"]["open"] == sum(z["road"] == "open" for z in r4["zones"])        # KPI == table, partial NOT counted as open
    assert r4["roads"]["open"] + r4["roads"]["partial"] + r4["roads"]["blocked"] == 6
    assert M.run_scenario(CFG, 0)["roads"]["baseline_open"] == 0                      # the reference's "1 / 6 at baseline" is not reproducible by a monotonic rule

def test_road_rule_follows_the_config_not_the_scenario_label():
    cfg = copy.deepcopy(CFG); cfg["road_rules"]["roads_open_counts_partial"] = True
    assert M.run_scenario(cfg, 4)["roads"]["open"] == 6
    cfg2 = copy.deepcopy(CFG); cfg2["road_rules"]["open_max_m"] = 1.40
    assert M.run_scenario(cfg2, 4)["roads"]["open"] == 3

def test_flood_depth_classes_follow_the_legend_breakpoints():
    assert [M.depth_class(v, CFG["flood_depth_classes_m"]) for v in (0.4, 0.5, 0.9, 1.5, 2.5, 3.01)] == [0, 0, 1, 2, 3, 4]
    assert all(z["baseline_depth_class"] == 4 for z in M.run_scenario(CFG, 0)["zones"])

def test_critical_locations_follow_the_configured_definition_and_levels():
    crit = M.critical_locations(CFG)
    assert len(crit) == 16 and {c["kind"] for c in crit} == {"hospital", "shelter"} and sum(c["kind"] == "shelter" for c in crit) == 2
    assert {c["zone"] for c in crit} <= set(M.ZONES)
    r0, r4 = M.run_scenario(CFG, 0), M.run_scenario(CFG, 4)
    assert r0["critical_locations"]["affected"] == 16 and r4["critical_locations"]["affected"] == 0 and r4["critical_locations"]["no_longer_affected"] == 16
    cfg = copy.deepcopy(CFG); cfg["critical_locations"]["affected_above_m"] = 1.0
    assert M.run_scenario(cfg, 4)["critical_locations"]["affected"] == 16                  # threshold is config-driven

def test_drain_assets_move_and_install_by_scenario():
    a0, a3, a4 = (M.run_scenario(CFG, i)["assets"] for i in (0, 3, 4))
    assert a0["drain_b"]["status"] == "proposed" and a4["drain_b"]["status"] == "installed"
    assert a0["drain_a"]["location"]["node"] == "andheri_subway" and a3["drain_a"]["location"]["node"] == "seepz"
    assert a0["drain_a"]["blockage_pct"] == 40 and M.run_scenario(CFG, 1)["assets"]["drain_a"]["blockage_pct"] == 0

def test_takeaways_are_derived_and_change_with_the_scenario():
    res = M.run_all(CFG); t = {i: M.takeaways(res, i) for i in range(5)}
    assert len({tuple(v) for v in t.values()}) == 5
    assert "1.43" in " ".join(t[4]) and "55.6%" in " ".join(t[4])

def test_provenance_and_versions():
    r = M.run_scenario(CFG, 2); p = r["provenance"]
    assert p["synthetic"] and not p["driven_by_simulator"] and p["flood_state_version"].endswith(M.config_hash(CFG)[:8])
    assert p["base_flood_state_version"] != p["flood_state_version"]
    assert "no water transfer or hydraulics" in p["assumptions"]

def test_the_existing_simulator_is_untouched():
    from floodops import simulator
    assert simulator.INTERVENTIONS == ["none", "clear", "add", "relocate", "combine"]


def test_configured_drain_nodes_follow_their_documented_rules():
    from floodops import geography as G
    assets = CFG["drain_assets"]
    top = max(G.DRAIN_SEGMENTS, key=lambda z: G.DRAIN_SEGMENTS[z]["capacity_l_s"])                  # highest-capacity drain segment -> relocation target
    assert G.CATCHMENTS[top]["center_node"] == assets["drain_a"]["relocated_node"] == "seepz"
    a = G.DRAIN_SEGMENTS["zone_subway"]                                                           # Drain A = the project's Andheri Subway drain record
    assert a["blockage"] == CFG["baseline"]["drain_a"]["blockage_pct"] / 100 and a["capacity_l_s"] == assets["drain_a"]["capacity_l_s"]
    zk = list(G.CATCHMENTS); lv = {z: CFG["baseline"]["zones"][f"Z{i + 1}"]["level_m"] for i, z in enumerate(zk)}
    hi = max((z for z in zk if z != "zone_subway"), key=lv.get)                                    # highest baseline level other than Drain A's zone -> Drain B
    assert G.CATCHMENTS[hi]["center_node"] == assets["drain_b"]["node"] == "chakala"

def test_display_rounding_is_half_up_like_the_reference_tables():
    assert M.round_half_up(56.25, 1) == 56.3 and M.round_half_up(1.005, 2) == 1.01
    assert round((3.36 - 1.47) / 3.36 * 100, 1) == 56.2                                            # why half-up is needed: Python alone gives 56.2
    assert M.round_half_up((3.36 - 1.47) / 3.36 * 100, 1) == 56.3                                  # the reference's Z3 figure

def test_unknown_scenario_is_rejected_and_best_is_by_the_model_objective():
    with pytest.raises(ValueError): M.run_scenario(CFG, 7)
    res = M.run_all(CFG); assert M.best_scenario_id(res) == 4
