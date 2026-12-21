"""Bridge read-outs (validation checks and 'why' facts). SYNTHETIC. The checks are independent re-checks of what the optimizer chose;
each test also breaks the input and confirms the check notices."""
import copy

import pytest

from floodops.stage4 import bridge as BR
from floodops.stage4 import link_risk as LR
from floodops.stage4 import story as ST
from floodops.stage4.runner import Runner


@pytest.fixture(scope="module")
def R():
    return Runner()


@pytest.fixture(scope="module")
def stories(R):
    lm = LR.train_link_risk_models()
    return {k: ST.run_story(R, lm, *cfg) for k, cfg in ST.STORY_CONFIGS.items()}


def final(st):
    return st["snapshots"][4]


def depot(R):
    return R.world.resources.depot_node


def test_three_scenarios_and_their_decisions(stories):
    d = {k: final(v)["optimizer"]["response"]["decision"] for k, v in stories.items()}
    assert d == {"none": "activated_prepared", "combine": "plan_b_part1", "part2": "plan_b_part2", "prepared": "activated_prepared"}


def test_every_check_passes_on_the_real_runs_and_there_are_no_invented_thresholds(R, stories):
    for k, st in stories.items():
        checks = final(st)["bridge"]["validation"]
        assert checks and all(c["passed"] for c in checks), (k, [c for c in checks if not c["passed"]])
        assert all(set(c) == {"id", "text", "passed", "detail"} for c in checks)
    ids = {c["id"] for c in final(stories["part2"])["bridge"]["validation"]}
    assert "rule_reproduced" in ids and "rule_reproduced" not in {c["id"] for c in final(stories["none"])["bridge"]["validation"]}


def mutate(snap, fn):
    s = copy.deepcopy(snap)
    fn(s)
    return {c["id"]: c["passed"] for c in BR.validate_active(s, "depot_marol_fire_brigade", 25)}


def test_each_check_fails_when_its_input_is_broken(R, stories):
    snap = stories["part2"]["snapshots"][3]
    dp = depot(R)
    assert BR.validate_active(snap, dp, 25.0) and all(c["passed"] for c in BR.validate_active(snap, dp, 25.0))
    act = lambda s: s["optimizer"]["response"]["active"]
    first = lambda s: next(iter(act(s)["assignments"].values()))
    assert not BR.validate_active(snap, dp, 15.0)[4]["passed"]                                            # service time too short
    assert not mutate(snap, lambda s: act(s).update(units_used=99))["units"]
    assert not mutate(snap, lambda s: s["state"]["confirmed"].update(units_available=1))["units"]
    assert not mutate(snap, lambda s: first(s)["links"].append("bridge_1"))["no_failed_link"]
    assert not mutate(snap, lambda s: first(s)["route"].__setitem__(0, "elsewhere"))["from_depot"]
    assert not mutate(snap, lambda s: first(s).update(route=[]))["from_depot"]
    assert not mutate(snap, lambda s: s["optimizer"]["zones"][0].update(state="unserved_capacity" if s["optimizer"]["zones"][0]["state"] == "served" else "served"))["state_matches"]
    assert not mutate(snap, lambda s: s["optimizer"]["response"]["comparison"].update(delta_B_all_pp=-1.0))["rule_reproduced"]
    assert not mutate(snap, lambda s: s["optimizer"]["response"]["comparison"].update(delta_A_pp=-5.0))["rule_reproduced"]


def test_no_plan_is_one_failed_check_not_a_crash(R, stories):
    snap = copy.deepcopy(stories["part2"]["snapshots"][3])
    snap["optimizer"]["response"]["active"] = None
    out = BR.validate_active(snap, depot(R), 25)
    assert len(out) == 1 and out[0]["passed"] is False


def test_plan_cards_are_the_candidates_and_exactly_one_is_in_force(stories):
    for k in ("combine", "part2", "none", "prepared"):
        cards = final(stories[k])["bridge"]["plans"]
        assert [c["label"] for c in cards] == ["Plan B Part 1", "Plan B Part 2"]
        assert sum(c["chosen"] for c in cards) == 1
    # the prepared-then-activated stories carry the same two candidates, stress-tested before the failure, with real per-closure evidence
    for k in ("none", "prepared"):
        for c in final(stories[k])["bridge"]["plans"]:
            assert c["by_closure"] and len(c["validation"]) == 6 and c["risk_weighted"] is not None
    a, b = final(stories["prepared"])["bridge"]["plans"]
    assert b["chosen"] and b["metric_a"] < a["metric_a"] and b["metric_b"] > a["metric_b"]
    assert all(all(x["passed"] for x in c["validation"]) for c in (a, b))


def test_part2_case_has_a_real_trade_off_and_the_reference_case_does_not(stories):
    c1, c2 = final(stories["combine"])["bridge"]["plans"]
    assert (c1["metric_a"], c1["metric_b"]) == (c2["metric_a"], c2["metric_b"])
    p1, p2 = final(stories["part2"])["bridge"]["plans"]
    assert p2["chosen"] and p2["metric_a"] < p1["metric_a"] and p2["metric_b"] > p1["metric_b"]
    assert p1["worst_case"] == p2["worst_case"]


def test_why_numbers_match_the_comparison(stories):
    st = final(stories["part2"])
    cmp = st["optimizer"]["response"]["comparison"]
    f = {x["topic"]: x for x in st["bridge"]["why"]}
    assert f["metric_a"]["data"] == dict(A1=cmp["A1"], A2=cmp["A2"], delta_pp=cmp["delta_A_pp"])
    assert f["metric_b"]["data"]["delta_pp"] == cmp["delta_B_all_pp"]
    assert f"{cmp['A1']*100:.2f}%" in f["metric_a"]["text"] and f"{cmp['delta_B_all_pp']:+.2f}" in f["metric_b"]["text"]
    assert "qualified" in f["rule"]["text"] and "tradeoff" in f and "same" not in f


def test_reference_case_says_there_is_nothing_to_trade_off_and_never_crowns_a_part(stories):
    st = final(stories["combine"])
    f = {x["topic"]: x for x in st["bridge"]["why"]}
    assert "same" in f and "tradeoff" not in f and "Part 1 stays" in f["rule"]["text"]


def test_prepared_plan_case_explains_without_a_comparison(stories):
    f = final(stories["none"])["bridge"]["why"]
    d = next(x for x in f if x["topic"] == "decision")
    assert "prepared in advance" in d["text"]


def test_step_5_is_a_copy_of_step_4_decision_and_the_bridge_block_is_only_on_step_5(stories):
    for st in stories.values():
        s4, s5 = st["snapshots"][3], st["snapshots"][4]
        assert s4["optimizer"]["response"] == s5["optimizer"]["response"] and "bridge" not in s4 and "bridge" in s5


def test_ml_risk_of_the_failed_links_is_shown_as_computed_and_the_failure_is_scripted(stories):
    b = final(stories["combine"])["bridge"]
    assert 0 <= b["second_failure_risk"] <= 1 and 0 <= b["first_failure_risk"] <= 1
    assert final(stories["combine"])["state"]["confirmed"]["failed_links"] == [ST.FIRST_FAILURE, ST.SECOND_FAILURE]


def test_bridge_module_does_not_import_planners_or_state():
    import ast, pathlib
    src = (pathlib.Path(BR.__file__)).read_text()
    names = {a.module or "" for a in ast.walk(ast.parse(src)) if isinstance(a, ast.ImportFrom)}
    assert not any(k in n for n in names for k in ("planning", "response", "closure", "operational_state", "cycle"))


def test_rule_check_respects_the_tie_band_and_the_loss_limit(stories):
    snap = copy.deepcopy(stories["part2"]["snapshots"][3])
    cmp = snap["optimizer"]["response"]["comparison"]
    cmp.update(delta_B_all_pp=0.2)                                   # inside the tie band: Part 1 must be the choice
    got = lambda s: next(c for c in BR.validate_active(s, "depot_marol_fire_brigade", 25) if c["id"] == "rule_reproduced")["passed"]
    assert not got(snap)                                              # the record says Part 2, the numbers say Part 1
    snap["optimizer"]["response"]["decision"] = "plan_b_part1"
    assert got(snap)
    cmp.update(delta_B_all_pp=0.9, delta_A_pp=-2.5)                   # Part 2 gains but loses more than the limit: ineligible
    assert got(snap)
    cmp.update(delta_A_pp=-2.0)                                       # exactly at the limit is still eligible, so Part 2 is expected
    assert not got(snap)


# ------------------------------------------------------------------------------------------------ approximate people layer
def test_zone_population_adds_up_to_the_ward_figure_and_follows_density(R):
    from floodops.stage4 import people as PE
    pop = PE.zone_population(R.world)
    assert sum(pop.values()) == PE.WARD_POPULATION == 861762
    dens = {z.zone_id: z.population_density for z in R.world.zones}
    for a in pop:
        for b in pop:
            if dens[a] > dens[b]:
                assert pop[a] > pop[b]
    assert abs(pop["zone_subway"] / pop["zone_seepz"] - dens["zone_subway"] / dens["zone_seepz"]) < 1e-3


def test_people_at_risk_is_population_times_severity_and_clipped():
    from floodops.stage4 import people as PE
    assert PE.people_at_risk(1000, 0.25) == 250 and PE.people_at_risk(1000, 1.7) == 1000 and PE.people_at_risk(1000, -1) == 0
    assert PE.people_at_risk(1000, None) is None


def test_every_snapshot_zone_carries_population_and_people_at_risk(stories):
    for st in stories.values():
        for s in st["snapshots"]:
            for z in s["optimizer"]["zones"]:
                assert z["population"] > 0 and z["people_at_risk"] == round(z["population"] * z["severity"])


def test_plan_card_people_are_the_served_zones_people_and_add_up(stories):
    st = final(stories["part2"])
    zs = {z["zone_id"]: z for z in st["optimizer"]["zones"]}
    total = sum(z["people_at_risk"] for z in zs.values())
    for c in st["bridge"]["plans"]:
        assert c["people_reached"] == sum(zs[z]["people_at_risk"] for z in c["served_zones"])
        assert c["people_reached"] + c["people_unreached"] == total
        assert c["max_minutes"] == max(c["minutes"].values()) and c["units_ok"] and c["avoids_failed"]


def test_timeline_is_ordered_uses_recorded_numbers_and_is_labelled_simulated(stories):
    b = final(stories["part2"])["bridge"]
    tl = b["timeline"]
    assert [e["time"] for e in tl] == sorted(e["time"] for e in tl) and [e["step"] for e in tl] == sorted(e["step"] for e in tl)
    assert "Simulated clock" in b["clock_note"] and tl[-1]["engine"] == "Implementation" and "7 of 7" in tl[-2]["text"]
    assert f"{final(stories['part2'])['bridge']['second_failure_risk'] * 100:.1f}%" in tl[4]["text"]
    assert "Part 2" in tl[7]["text"] and "Part 1" in next(e for e in final(stories["combine"])["bridge"]["timeline"] if e["step"] == 3 and e["engine"] == "Optimization")["text"]
