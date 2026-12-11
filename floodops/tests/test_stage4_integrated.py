"""Stage 4, Family 3: tests for the integrated drainage-to-response scenario (integrated.py; SYNTHETIC).

No experimental outcome is asserted: the intervention results are checked against the existing engines called directly, never
against hand-picked expected outcomes."""
import ast
from pathlib import Path
import pytest
from floodops import simulator as sim
from floodops.world.residual import build_residual_state
from floodops.stage4 import closure as C, grid as G, integrated as I, planning as P, runner as RN
from floodops.stage4.sequence_checks import assignment_valid

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "floodops" / "stage4" / "integrated.py"
DEMO = dict(d_block_m=0.75, style="binary", units=10, service_time_min=20)


@pytest.fixture(scope="module")
def R():
    return RN.Runner()


def uniform(R, name, rain=60, **kw):
    return I.IntegratedScenario.uniform(name, R.world, rain, **{**DEMO, **kw})


def run(R, sc):
    return I.run_integrated(R.world, R.models, R.d_ref, sc)


# ------------------------------------------------------------------------------------------------- parity
def test_reference_demand_total_equals_the_runners_d_ref(R):
    assert I.reference_demand_total(R.world, R.models) == R.d_ref


def test_with_no_intervention_the_plan_equals_the_runners_part1_on_g1_rows(R):
    grid, picked = G.main_grid(), []
    for sc in grid:
        g = C.effective_graph(R.world, C.multipliers(R.world, R.state(sc.rainfall_mm_hr), sc))
        picked.append((sc, C.depot_has_access(R.world, g)))
    open_rows = [sc for sc, ok in picked if ok]
    closed_rows = [sc for sc, ok in picked if not ok][:6]
    assert open_rows and closed_rows
    for sc in open_rows + closed_rows:
        row = R.run(sc)
        res = run(R, I.IntegratedScenario(sc.rainfall_mm_hr, sc.d_block_m, sc.style, sc.units, sc.service_time_min,
                                          sc.capacity_divisor))
        p1 = row["part1"]
        assert res.plan.status == p1["status"], sc.key
        assert sorted(res.plan.chosen) == sorted(p1["served"] or []), sc.key
        assert res.demand_total == pytest.approx(row["total_demand"], abs=1e-6), sc.key
        if res.plan.status != "no_access":
            assert {z: list(c.route) for z, c in res.plan.chosen.items()} == p1["routes"], sc.key
            assert res.plan.units_used == p1["units_used"], sc.key
            assert res.plan.zone_states == p1["zone_states"], sc.key
        assert res.demand_avoided == 0.0                                  # "none" everywhere avoids nothing


# -------------------------------------------------------------------------------- flood state and closures
@pytest.mark.parametrize("name", sim.INTERVENTIONS)
def test_flood_state_and_closures_equal_the_engines_called_directly(R, name):
    sc = uniform(R, name, 45)
    res = run(R, sc)
    state = build_residual_state(R.world, 45, {z.zone_id: name for z in R.world.zones})
    mult = C.multipliers(R.world, state, sc.grid_scenario())
    assert {z.zone_id: z.water_level_m for z in res.zones} == {z.zone_id: z.water_level_m for z in state.zones}
    assert {z.zone_id: z.risk for z in res.zones} == {z.zone_id: z.risk for z in state.zones}
    assert res.closed_links == tuple(k for k, m in mult.items() if m == 0)
    assert res.slowed_links == tuple(k for k, m in mult.items() if 0 < m < 1)
    assert res.flood_blocked_links == tuple(state.blocked_link_ids)
    assert res.depot_access == C.depot_has_access(R.world, C.effective_graph(R.world, mult))
    assert all(z.intervention == name for z in res.zones)


def test_a_per_zone_mixture_is_applied_zone_by_zone_and_unnamed_zones_are_none(R):
    sc = I.IntegratedScenario(45, interventions=(("zone_subway", "combine"), ("zone_marol", "clear")), **DEMO)
    res = run(R, sc)
    got = {z.zone_id: z.intervention for z in res.zones}
    assert got["zone_subway"] == "combine" and got["zone_marol"] == "clear"
    assert {v for k, v in got.items() if k not in ("zone_subway", "zone_marol")} == {"none"}
    state = build_residual_state(R.world, 45, {"zone_subway": "combine", "zone_marol": "clear"})
    assert {z.zone_id: z.water_level_m for z in res.zones} == {z.zone_id: z.water_level_m for z in state.zones}


def test_no_intervention_has_the_highest_modelled_water_level_in_every_zone(R):
    base = {z.zone_id: z.water_level_m for z in run(R, uniform(R, "none", 60)).zones}
    for name in sim.INTERVENTIONS[1:]:
        for z in run(R, uniform(R, name, 60)).zones:
            assert z.water_level_m <= base[z.zone_id] + 1e-9, (name, z.zone_id)


# ------------------------------------------------------------------------------ demand and capacity
def test_demand_comes_from_the_interventions_own_flood_state_and_capacity_is_the_reference_capacity(R, monkeypatch):
    seen_states, seen_c = [], []
    real_pred, real_plan = I.predict_impact, I.P.plan_coverage_max
    monkeypatch.setattr(I, "predict_impact", lambda w, st, m: (seen_states.append(st), real_pred(w, st, m))[1])
    monkeypatch.setattr(I.P, "plan_coverage_max", lambda *a, **k: (seen_c.append(a[4]), real_plan(*a, **k))[1])
    for name in ("none", "combine"):
        run(R, uniform(R, name, 45))
    # per run: the intervention state and the no-intervention baseline state
    assert [{z.intervention for z in s.zones} for s in seen_states] == [{"none"}, {"none"}, {"combine"}, {"none"}]
    assert seen_c == [R.d_ref / G.CAPACITY_DIVISOR] * 2                      # same capacity for both interventions


def test_demand_matches_the_ml_engine_on_the_intervention_state(R):
    res = run(R, uniform(R, "relocate", 45))
    from floodops.impact_prediction import predict_impact
    state = build_residual_state(R.world, 45, {z.zone_id: "relocate" for z in R.world.zones})
    want = predict_impact(R.world, state, R.models).demand_by_zone()
    assert {z.zone_id: z.demand for z in res.zones} == want
    assert res.demand_total == pytest.approx(sum(want.values()))


# ------------------------------------------------------------------------------------------ validity
@pytest.mark.parametrize("name", sim.INTERVENTIONS)
def test_plan_is_valid_deterministic_and_within_units(R, name):
    sc = uniform(R, name, 45)
    a, b = run(R, sc), run(R, sc)
    assert a == b
    assert a.plan.units_used <= sc.units
    g = C.effective_graph(R.world, C.multipliers(R.world, build_residual_state(
        R.world, 45, {z.zone_id: name for z in R.world.zones}), sc.grid_scenario()))
    for z, cd in a.plan.chosen.items():
        assert assignment_valid(g, cd, sc.service_time_min)


# ----------------------------------------------------------------------------------------- reporting
@pytest.mark.parametrize("name", sim.INTERVENTIONS)
def test_headline_is_consistent_and_unserved_zones_are_reported_separately(R, name):
    res = run(R, uniform(R, name, 60))
    assert res.served_demand + res.unmet_demand == pytest.approx(res.demand_total)
    assert res.demand_avoided == pytest.approx(res.demand_total_no_intervention - res.demand_total)
    served = {z.zone_id for z in res.zones if z.zone_state == "served"}
    assert served == set(res.plan.chosen)
    assert res.unmet_demand == pytest.approx(sum(z.demand for z in res.zones if z.zone_id not in served))
    assert res.coverage == pytest.approx(res.served_demand / res.demand_total)
    row = res.summary_row()
    assert set(row["served_zones"]) | set(row["unserved_zones"]) == {z.zone_id for z in R.world.zones}
    assert not set(row["served_zones"]) & set(row["unserved_zones"])


def test_no_access_reports_nothing_served_and_status_beside_the_unmet_demand(R):
    res = run(R, uniform(R, "none", 60))
    assert res.plan.status == "no_access" and res.depot_access is False
    assert res.served_demand == 0.0 and res.coverage == 0.0 and res.unmet_demand == pytest.approx(res.demand_total)
    assert all(z.zone_state == "unreachable" for z in res.zones)
    d = res.as_dict()
    assert d["plan"]["status"] == "no_access" and d["depot_access"] is False


def test_unmet_demand_can_fall_while_a_run_is_still_no_access(R):
    """The reason the status must be shown beside the headline: less flooding means less modelled need even with no depot access."""
    none, relocate = run(R, uniform(R, "none", 60)), run(R, uniform(R, "relocate", 60))
    if relocate.plan.status == "no_access" and none.plan.status == "no_access":
        assert relocate.unmet_demand < none.unmet_demand and relocate.served_demand == none.served_demand == 0.0


def test_solver_failure_reports_no_coverage_not_zero(R, monkeypatch):
    monkeypatch.setattr(P, "solve", lambda *a, **k: ("solver_failure", {}))
    res = run(R, uniform(R, "combine", 45))
    assert res.plan.status == "solver_failure" and res.coverage is None
    assert all(z.zone_state == "not_run" for z in res.zones)


def test_labels_are_present_in_the_exported_dict(R):
    d = run(R, uniform(R, "combine", 45)).as_dict()
    assert d["family"] == "F3" and "SYNTHETIC" in d["label"]
    assert "not a hydraulic simulation" in d["note"] and "not people" in d["note"]
    assert set(d["headline"]) >= {"unmet_demand", "served_demand", "demand_avoided", "coverage"}
    assert len(d["zones"]) == len(R.world.zones)


def test_compare_interventions_gives_one_row_per_intervention_in_simulator_order(R):
    rows = I.compare_interventions(R.world, R.models, R.d_ref, I.IntegratedScenario(45, **DEMO))
    assert [n for n, _ in rows] == list(sim.INTERVENTIONS)
    again = run(R, uniform(R, "none", 45))
    assert rows[0][1] == again
    sub = I.compare_interventions(R.world, R.models, R.d_ref, I.IntegratedScenario(45, **DEMO), ["combine", "none"])
    assert [n for n, _ in sub] == ["combine", "none"]


def test_observation_the_intervention_reaches_the_roads(R):
    """A labelled observation, not an experimental claim: results are produced for every intervention at two rainfalls,
    with statuses from the agreed vocabulary. Nothing about WHICH intervention restores access is asserted."""
    for rain in (45, 60):
        for name, res in I.compare_interventions(R.world, R.models, R.d_ref, I.IntegratedScenario(rain, **DEMO)):
            assert res.plan.status in G.RUN_STATUSES and res.depot_access == (res.plan.status != "no_access")


# ---------------------------------------------------------------------------------------- validation
def test_unknown_intervention_zone_and_duplicates_are_refused(R):
    with pytest.raises(ValueError, match="unknown intervention"):
        run(R, I.IntegratedScenario(45, interventions=(("zone_subway", "dredge"),), **DEMO))
    with pytest.raises(ValueError, match="unknown zone"):
        run(R, I.IntegratedScenario(45, interventions=(("zone_atlantis", "clear"),), **DEMO))
    with pytest.raises(ValueError, match="twice"):
        run(R, I.IntegratedScenario(45, interventions=(("zone_subway", "clear"), ("zone_subway", "add")), **DEMO))
    with pytest.raises(ValueError, match="d_ref"):
        I.run_integrated(R.world, R.models, 0.0, uniform(R, "none", 45))


# -------------------------------------------------------------------------------------- boundaries
def test_source_has_no_link_ids_and_does_not_import_the_runner():
    tree = ast.parse(SRC.read_text())
    mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
           {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any("runner" in (m or "") for m in mods)
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module is None for a in n.names}
    assert "runner" not in imported
    from floodops.world import build_world
    ids = {l.link_id for l in build_world(42).links}
    consts = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not consts & ids


def test_family_2_and_the_runner_inputs_are_unchanged():
    assert G.INTERVENTION == "none" and len(G.main_grid()) == 540
