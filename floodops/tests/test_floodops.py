"""
Sanity tests for the FloodOps engines. Not exhaustive -- these check the
contracts the demo narrative depends on: that failures actually remove
reachability, that the optimizer never claims to serve a zone it can't
reach, and that validation never silently repairs a plan itself.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from floodops import geography as geo
from floodops import roadgraph as rg
from floodops import simulator as sim
from floodops import optimization as opt
from floodops import validation as val


# ---------------------------------------------------------------------- #
# geography / roadgraph
# ---------------------------------------------------------------------- #

def test_graph_builds_and_is_connected_with_no_failures():
    g = rg.build_graph()
    assert g.number_of_nodes() == len(geo.NODES)
    minutes, path = rg.shortest_path_minutes(g, geo.DEPOT, "andheri_subway")
    assert minutes is not None
    assert path[0] == geo.DEPOT and path[-1] == "andheri_subway"


def test_bridge_1_failure_cuts_off_andheri_subway():
    g = rg.build_graph()
    g_failed = rg.apply_failures(g, ["bridge_1"])
    minutes, path = rg.shortest_path_minutes(g_failed, geo.DEPOT, "andheri_subway")
    # andheri_subway's only edge is via bridge_1 to gundavali in one
    # direction, and a short local edge to andheri_station_e in the other
    # -- but andheri_station_e itself only connects back through subway,
    # so with bridge_1 down the whole {andheri_subway, andheri_station_e}
    # pair is cut off from the depot side of the graph.
    assert minutes is None


# Depot moved (Stage 1c) from the unsourced Chakala point to the Marol fire brigade, which
# sits inside the Marol cluster. The cut-edge therefore flips: bridge_2 (kondivita<->marol_naka)
# now separates the DEPOT'S cluster from the west zones, instead of separating Saki Naka from
# the depot. This is a property of the sparse hand-built skeleton, not of the real road network
# (the OSM criticality run found no single bridge strands anything); the hybrid rebuild will
# revisit it. These tests record the current behaviour and do not endorse it.
WEST_ZONE_CENTRES = ["andheri_subway", "chakala", "seepz", "jb_nagar"]


def test_bridge_2_failure_cuts_west_zones_off_from_marol_depot():
    g = rg.build_graph()
    g_failed = rg.apply_failures(g, ["bridge_2"])
    for node in WEST_ZONE_CENTRES:
        minutes, _ = rg.shortest_path_minutes(g_failed, geo.DEPOT, node)
        assert minutes is None, node          # only reachable via bridge_2 from the depot
    for node in ("marol_naka", "saki_naka"):  # the depot's own cluster is unaffected
        minutes, _ = rg.shortest_path_minutes(g_failed, geo.DEPOT, node)
        assert minutes is not None, node


def test_bridge_3_failure_cuts_off_saki_naka_from_marol_depot():
    g_failed = rg.apply_failures(rg.build_graph(), ["bridge_3"])
    minutes, _ = rg.shortest_path_minutes(g_failed, geo.DEPOT, "saki_naka")
    assert minutes is None                    # only reachable via marol_naka<->saki_naka


# ---------------------------------------------------------------------- #
# simulator
# ---------------------------------------------------------------------- #

@pytest.mark.parametrize("intervention", sim.INTERVENTIONS)
def test_simulator_runs_for_every_intervention(intervention):
    result = sim.run_scenario("zone_subway", intervention, rainfall_mm_hr=60.0)
    assert result.water_level_m >= 0
    assert 0 <= result.flood_reduction_pct <= 100


def test_simulator_monotonic_more_effective_intervention_floods_less():
    none_r = sim.run_scenario("zone_subway", "none", rainfall_mm_hr=80.0)
    clear_r = sim.run_scenario("zone_subway", "clear", rainfall_mm_hr=80.0)
    combine_r = sim.run_scenario("zone_subway", "combine", rainfall_mm_hr=80.0)
    # combine (relocate + add) should never flood worse than a plain clear,
    # which should never flood worse than doing nothing
    assert combine_r.water_level_m <= clear_r.water_level_m <= none_r.water_level_m


# ---------------------------------------------------------------------- #
# optimization + validation (the part the demo narrative relies on)
# ---------------------------------------------------------------------- #

@pytest.fixture
def flat_demand():
    # equal demand everywhere, so test assertions aren't sensitive to the
    # ML model's exact numbers
    return {z: 50.0 for z in geo.CATCHMENTS}


def test_plan_a_never_claims_an_unreachable_zone(flat_demand):
    plan = opt.generate_plan(flat_demand, failed_chokepoints=["bridge_1"], label="Plan A")
    served_zones = {a.zone for a in plan.assignments if a.served}
    assert "zone_subway" not in served_zones  # cut off by bridge_1
    assert plan.unserved_zones == ["zone_subway"]


def test_validation_detects_new_failure_and_signals_reoptimization(flat_demand):
    plan_a = opt.generate_plan(flat_demand, failed_chokepoints=["bridge_1"], label="Plan A")
    result = val.stress_test(plan_a, additional_failed_chokepoints=["bridge_2"])
    assert result.passed is False
    assert result.reoptimization_signal is True
    # Plan A already lost zone_subway (bridge_1). With the depot at Marol, bridge_2 now drops the
    # three remaining west zones; Marol and Saki Naka stay served (they share the depot's cluster).
    assert set(result.zones_now_failed) == {"zone_chakala", "zone_seepz", "zone_jb_nagar"}
    assert "zone_marol" not in result.zones_now_failed
    assert "zone_saki_naka" not in result.zones_now_failed


def test_validation_never_produces_a_plan():
    # the ValidationResult type has no plan-shaped fields at all -- the
    # separation of concerns (validation diagnoses, optimization
    # prescribes) is structural, not just a docstring promise.
    fields = set(val.ValidationResult.__dataclass_fields__.keys())
    assert "assignments" not in fields
    assert "route" not in fields


def test_plan_b_is_feasible_for_the_constraints_it_was_built_for(flat_demand):
    plan_a = opt.generate_plan(flat_demand, failed_chokepoints=["bridge_1"], label="Plan A")
    v = val.stress_test(plan_a, additional_failed_chokepoints=["bridge_2"])
    plan_b = opt.generate_plan(flat_demand, failed_chokepoints=v.scenario_chokepoints, label="Plan B")
    recheck = val.stress_test(plan_b, additional_failed_chokepoints=[])
    assert recheck.passed is True


def test_plan_b_future_scenario_coverage_runs(flat_demand):
    plan_a = opt.generate_plan(flat_demand, failed_chokepoints=["bridge_1"], label="Plan A")
    v = val.stress_test(plan_a, additional_failed_chokepoints=["bridge_2"])
    plan_b = opt.generate_plan(flat_demand, failed_chokepoints=v.scenario_chokepoints, label="Plan B")
    report = val.future_scenario_coverage(plan_b, {
        "current_conditions": [],
        "after_another_bridge_breaks": ["bridge_3"],
    })
    assert set(report.keys()) == {"current_conditions", "after_another_bridge_breaks"}
    for res in report.values():
        assert 0 <= res.coverage_after_pct <= 100
