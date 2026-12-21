"""Stage 4: tests for the coordinator (cycle.py) and the scripted stories / dashboard data (story.py). SYNTHETIC.

The coordinator must make no decision; the stories must reproduce what the planners return when called directly; and every value in
the dashboard data must trace to an engine output. No experimental outcome is asserted beyond that agreement.
"""
import ast
import json
from pathlib import Path
import pytest
from floodops import simulator as sim
from floodops.stage4 import (closure as C, cycle as CY, family2 as F2, link_risk as LR, planning as P, repair as RP, response as RS,
                             runner as RN, story as ST, stress_eval as SE, whatif as WI)
from floodops.world.residual import build_residual_state

STAGE4 = Path(__file__).resolve().parents[1] / "src" / "floodops" / "stage4"
FIRST, SECOND = ST.FIRST_FAILURE, ST.SECOND_FAILURE


@pytest.fixture(scope="module")
def R():
    return RN.Runner()


@pytest.fixture(scope="module")
def LM():
    return LR.train_link_risk_models()


@pytest.fixture(scope="module")
def none_story(R, LM):
    return ST.run_story(R, LM, "none")


@pytest.fixture(scope="module")
def combine_story(R, LM):
    return ST.run_story(R, LM, "combine")


def resp(s):
    return s["optimizer"]["response"]


def routes(plan):
    return {z: a["route"] for z, a in plan["assignments"].items()}


# ------------------------------------------------------------------------------------------------ the story reproduces the planners
def test_the_story_has_the_five_steps_in_order_and_failed_links_follow_the_events(none_story):
    snaps = none_story["snapshots"]
    assert [s["key"] for s in snaps] == ["forecast", "first_failure", "ml_warning", "second_failure", "validate_approve"]
    assert [s["state"]["confirmed"]["failed_links"] for s in snaps] == [[], [FIRST], [FIRST], [FIRST, SECOND], [FIRST, SECOND]]
    assert [s["index"] for s in snaps] == [0, 1, 2, 3, 4] and all(s["label"] == "SYNTHETIC" for s in snaps)


def test_step_1_plan_a_equals_the_planner_called_directly(R, none_story):
    sc = F2.SyntheticBridgeScenario(60, 10, 20, False, (FIRST, SECOND))
    want = P.plan_a(R.world, sc, R.demand(60), R.d_ref / 10)
    got = resp(none_story["snapshots"][0])
    assert got["decision"] == "plan_a" and got["active"]["label"] == "Plan A"
    assert routes(got["active"]) == {z: list(c.route) for z, c in want.chosen.items()}


def test_step_2_adapted_plan_a_equals_rule_ra_called_directly(R, none_story):
    sc = F2.SyntheticBridgeScenario(60, 10, 20, False, (FIRST, SECOND))
    d, c = R.demand(60), R.d_ref / 10
    want = RP.repair_plan_a(R.world, sc, P.plan_a(R.world, sc, d, c).chosen, d, c)
    got = resp(none_story["snapshots"][1])
    assert got["decision"] == "adapted_plan_a" and routes(got["active"]) == {z: list(a.route) for z, a in want.assignments.items()}


def test_step_3_a_prediction_prepares_plans_and_changes_nothing_active(none_story):
    s1, s2 = (resp(s) for s in none_story["snapshots"][1:3])
    assert s2["decision"] == "kept_no_change" and s2["active"] == s1["active"]            # nothing executed
    risks = none_story["snapshots"][2]["state"]["predicted"]["link_failure_risk"]
    assert {f["link_id"] for f in s2["flagged_risks"]} == {l for l, r in risks.items() if r >= RS.RISK_THRESHOLD}
    assert s2["prepared"] and all("NOT ACTIVE" in p["status"] for p in s2["prepared"])
    assert none_story["snapshots"][2]["state"]["confirmed"]["failed_links"] == [FIRST]    # a prediction closed nothing


def test_step_4_activates_exactly_the_plan_prepared_for_this_failure_set(R, none_story):
    s2, s3 = none_story["snapshots"][2], none_story["snapshots"][3]
    prepared = next(p for p in resp(s2)["prepared"] if p["trigger_link"] == SECOND)
    assert resp(s3)["decision"] == "activated_prepared"
    assert resp(s3)["active"]["assignments"] == prepared["plan"]["assignments"]
    assert s3["optimizer"]["activated_from_prepared"]["trigger_link"] == SECOND
    # and it is the plan the agreed Part 1 / Part 2 rule picks when the planners are called directly
    sc = F2.SyntheticBridgeScenario(60, 10, 20, False, (FIRST, SECOND))
    d, c = R.demand(60), R.d_ref / 10
    sets = SE.closure_sets(R.world, P.network_after(R.world, sc, 2), sc.failed_link_ids)
    p1, p2 = P.plan_b_part1(R.world, sc, d, c), P.plan_b_part2(R.world, sc, d, c, sets.optimized).plan
    cmp_ = SE.compare_part2_to_part1(SE.evaluate_plan(p1.chosen, d, sets), SE.evaluate_plan(p2.chosen, d, sets))
    want = p2 if cmp_["selected"] == "part2" else p1
    assert routes(resp(s3)["active"]) == {z: list(cd.route) for z, cd in want.chosen.items()}


# ------------------------------------------------------------------------------------------------ drainage reaches ML and the optimizer
def test_the_combine_story_uses_the_same_capacity_and_lower_demand(none_story, combine_story):
    assert none_story["capacity_per_unit"] == combine_story["capacity_per_unit"]          # fixed from the no-intervention reference
    dn = sum(z["demand"] for z in none_story["snapshots"][0]["optimizer"]["zones"])
    dc = sum(z["demand"] for z in combine_story["snapshots"][0]["optimizer"]["zones"])
    assert dc < dn


def test_with_drainage_the_ml_flags_fewer_links_and_the_optimizer_prepares_accordingly(none_story, combine_story):
    n = len(resp(none_story["snapshots"][2])["flagged_risks"])
    c = len(resp(combine_story["snapshots"][2])["flagged_risks"])
    assert c < n and len(resp(combine_story["snapshots"][2])["prepared"]) <= len(resp(none_story["snapshots"][2])["prepared"])


def test_every_story_ends_with_a_plan_b_and_the_agreed_rule_is_recorded(none_story, combine_story):
    for st in (none_story, combine_story):
        last = resp(st["snapshots"][3])
        assert last["active"]["label"] in ("Plan B Part 1", "Plan B Part 2")
    direct = resp(combine_story["snapshots"][3])                   # no prepared plan exists here, so the comparison is in the record
    assert direct["comparison"] is not None and direct["comparison"]["selected"] in ("part1", "part2")
    assert len(direct["candidates"]) == 2 and all("risk_weighted_stress" in c for c in direct["candidates"])


# ------------------------------------------------------------------------------------------------ traceability and honesty
def test_every_route_in_a_snapshot_is_the_active_plans_route(none_story, combine_story):
    for st in (none_story, combine_story):
        for s in st["snapshots"]:
            act = resp(s)["active"]
            for z in s["optimizer"]["zones"]:
                if z["route"] is not None:
                    assert act is not None and z["route"] == act["assignments"][z["zone_id"]]["route"]
                else:
                    assert act is None or z["zone_id"] not in act["assignments"]


def test_the_pool_numbers_come_from_the_plan_and_the_state(none_story):
    for s in none_story["snapshots"]:
        pool, act = s["optimizer"]["pool"], resp(s)["active"]
        assert pool["units_available"] == 10 and pool["units_used"] == act["units_used"]
        assert pool["units_idle"] == 10 - act["units_used"] and "interchangeable" in pool["unit_type"]


def test_history_is_append_only_and_tiers_are_never_mixed(none_story):
    seen = 0
    for s in none_story["snapshots"]:
        assert s["history_total"] == seen + len(s["history_new"])
        seen = s["history_total"]
        for h in s["history_new"]:
            assert h["tier"] in ("confirmed", "predicted")
            if h["kind"] in ("LinkFailureRisk", "ZoneImpactPredicted", "RainfallForecast"):
                assert h["tier"] == "predicted"
            if h["kind"] in ("LinkFailed", "UnitsObserved", "RainfallObserved"):
                assert h["tier"] == "confirmed"


def test_the_adaptation_engine_notified_for_every_update_in_each_step(none_story):
    for s in none_story["snapshots"][:4]:
        assert len(s["notified"]) == len(s["history_new"]) > 0
    last = none_story["snapshots"][4]                       # step 5 receives no event, so nothing is recorded or notified
    assert last["notified"] == [] and last["history_new"] == [] and last["revision"] == none_story["snapshots"][3]["revision"]


def test_data_is_labelled_and_serialisable_without_special_encoders(R, LM):
    data = ST.build_dashboard_data(R)
    json.dumps(data)                                              # plain data only (no Fractions, no objects)
    assert data["label"] == "SYNTHETIC" and any("not people" in n for n in data["notes"]) and any("scripted" in n for n in data["notes"])
    assert data["gates_not_evaluated"] == ["G1", "G3", "G4", "G5"] and data["risk_threshold"] == 0.5
    for st in data["stories"].values():
        assert all(s["optimizer"]["demand_unit"].startswith("simulated demand index") for s in st["snapshots"])


def test_the_story_is_deterministic(R, LM, none_story):
    assert json.dumps(ST.run_story(R, LM, "none"), sort_keys=True) == json.dumps(none_story, sort_keys=True)


def test_an_unknown_drainage_setting_is_refused(R, LM):
    with pytest.raises(ValueError):
        ST.run_story(R, LM, "teleport")


# ------------------------------------------------------------------------------------------------ map, drainage grid, gallery
def test_map_links_have_nodes_and_the_scripted_failures_are_routing_links(R):
    m = ST.map_data(R.world)
    assert all(l["a"] in m["nodes"] and l["b"] in m["nodes"] for l in m["links"]) and m["depot"] in m["nodes"]
    routing = {l["id"] for l in m["links"] if l["routing"]}
    assert FIRST in routing and SECOND in routing


def test_the_drainage_grid_matches_direct_engine_calls(R):
    g = ST.drainage_grid(R.world)
    for key in ("60|all|none", "60|all|combine", "45|all|clear", "30|zone_subway|add"):
        r, scope, iv = key.split("|")
        ivmap = {z.zone_id: iv for z in R.world.zones} if scope == "all" else {scope: iv}
        st = build_residual_state(R.world, float(r), ivmap)
        for z in st.zones:
            assert g["data"][key]["zones"][z.zone_id]["level"] == z.water_level_m
    assert set(g["data"]) == {f"{r}|{s}|{i}" for r in g["rain"] for s, i in
                              [("all", i) for i in sim.INTERVENTIONS] + [(z.zone_id, i) for z in R.world.zones for i in sim.INTERVENTIONS[1:]]}


def test_gallery_results_are_the_what_if_engines_and_hypothetical():
    for item in ST.whatif_gallery():
        scn = WI.from_dict(item["scenario"])
        assert item["result"] == WI.solve_whatif(scn).as_dict() and item["result"]["label"].startswith("HYPOTHETICAL")
    g = ST.whatif_gallery()
    assert g[0]["change"] is None and g[0]["compared_with"] is None
    base = WI.solve_whatif(WI.from_dict(g[0]["scenario"]))
    for item in g[1:]:
        assert item["compared_with"] == g[0]["title"]
        assert item["change"] == WI.what_changed(base, WI.solve_whatif(WI.from_dict(item["scenario"])))


# ------------------------------------------------------------------------------------------------ the coordinator makes no decisions
def _names(tree):
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            out |= set((n.module or "").split(".")) | {a.name for a in n.names}
        elif isinstance(n, ast.Import):
            out |= {p for a in n.names for p in a.name.split(".")}
    return out


def test_the_coordinator_imports_no_planner_repair_validation_or_whatif_and_calls_none():
    text = (STAGE4 / "cycle.py").read_text(encoding="utf-8")
    tree = ast.parse(text)
    names = _names(tree)
    for banned in ("planning", "repair", "robust", "closure", "stress_eval", "sequence_checks", "whatif", "runner", "family2"):
        assert banned not in names, banned
    called = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "") for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert not called & {"plan_a", "plan_coverage_max", "repair_plan_a", "plan_b_part1", "plan_b_part2_on", "solve", "compare_part2_to_part1",
                         "assignment_valid", "evaluate_plan", "closure_sets"}
    allocation_imports = [a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and (n.module or "").endswith("allocation") for a in n.names]
    assert allocation_imports == ["units_needed"]                  # a unit-count helper only; never the solver


def test_the_cycle_never_opens_a_link_or_edits_the_state_outside_the_engine(R, LM):
    cy = CY.Cycle(R.world, RS.ResponseSettings(20, R.d_ref / 10), R.models, LM)
    ups, panel = cy.ml_link_risk(60)
    before = cy.engine.state
    snap = cy.step("t", "t", "t", ups, [panel])
    assert cy.engine.state.confirmed.failed_links == () and before.confirmed == cy.engine.state.confirmed
    assert before.history == () and len(cy.engine.state.history) == len(ups)


def test_the_story_script_names_links_only_as_labelled_scenario_inputs():
    text = (STAGE4 / "story.py").read_text(encoding="utf-8")
    assert "SCRIPTED INPUT" in text and "not ML predictions" in text and "SYNTHETIC" in text
