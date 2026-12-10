"""Stage 2 tests: ResidualFloodState, intervention scenarios, link
accessibility mapping, provenance, backward compatibility."""
import dataclasses, json, pathlib
import pytest

from floodops import geography as geo, simulator as sim, ml_prediction as mlp
from floodops.world import (build_world, build_residual_state, link_zone_map,
                            has_provenance, BANNER, PROVISIONAL_DEFAULTS)
from floodops.world.defaults import DEFAULT_BLOCKED_WATER_LEVEL_M

W = build_world()
GOLD = json.loads((pathlib.Path(__file__).parent / "golden_simulator.json").read_text())
ZONES = list(geo.CATCHMENTS)


# ---- backward compatibility ------------------------------------------------
def test_simulator_outputs_identical_to_pre_stage2_golden():
    for key, expected in GOLD.items():
        z, iv, r = key.split("|")
        assert dataclasses.asdict(sim.run_scenario(z, iv, float(r))) == expected, key

def test_scenarioresult_fields_unchanged():
    assert [f.name for f in dataclasses.fields(sim.ScenarioResult)] == [
        "zone", "intervention", "rainfall_mm_hr", "inflow_l_s",
        "effective_capacity_l_s", "discharge_l_s", "water_level_m",
        "flood_reduction_pct", "risk"]

def test_explicit_world_drains_equal_default_drains():
    drains = {d.zone_id: dict(capacity_l_s=d.capacity_l_s, blockage=d.blockage,
                              has_secondary=d.has_secondary) for d in W.drains}
    for z in ZONES:
        for iv in sim.INTERVENTIONS:
            assert sim.run_scenario(z, iv, 95.0, drains=drains) == sim.run_scenario(z, iv, 95.0)

def test_drains_argument_is_actually_used():
    worse = {z: dict(geo.DRAIN_SEGMENTS[z], blockage=0.8) for z in ZONES}
    assert sim.run_scenario("zone_subway", "none", 60.0, drains=worse).water_level_m > \
           sim.run_scenario("zone_subway", "none", 60.0).water_level_m

def test_geography_not_mutated_by_residual_build():
    before = json.dumps(geo.DRAIN_SEGMENTS, sort_keys=True)
    build_residual_state(W, 95.0, {z: "combine" for z in ZONES})
    assert json.dumps(geo.DRAIN_SEGMENTS, sort_keys=True) == before

def test_add_intervention_branches_are_identical_regression():
    # has_secondary currently has NO effect on `add` (both branches +150 L/s).
    # Locked until the intended model is confirmed; do not "fix" silently.
    assert sim._drain_after("zone_seepz", "add")[0] - geo.DRAIN_SEGMENTS["zone_seepz"]["capacity_l_s"] == 150
    assert sim._drain_after("zone_subway", "add")[0] - geo.DRAIN_SEGMENTS["zone_subway"]["capacity_l_s"] == 150
    flipped = {z: dict(geo.DRAIN_SEGMENTS[z], has_secondary=not geo.DRAIN_SEGMENTS[z]["has_secondary"]) for z in ZONES}
    for z in ZONES:
        assert sim._drain_after(z, "add", flipped) == sim._drain_after(z, "add")

def test_ml_training_data_still_generates_deterministically():
    a = mlp.generate_training_data(n_samples_per_zone=20)
    b = mlp.generate_training_data(n_samples_per_zone=20)
    assert a.equals(b)
    assert geo.DRAIN_SEGMENTS["zone_subway"]["blockage"] == 0.40  # restored after patching


# ---- residual state: fields and interventions ------------------------------
@pytest.mark.parametrize("iv", sim.INTERVENTIONS)
def test_every_intervention_matches_simulator_and_has_all_fields(iv):
    s = build_residual_state(W, 80.0, {z: iv for z in ZONES})
    assert [z.zone_id for z in s.zones] == ZONES
    for z in s.zones:
        r = sim.run_scenario(z.zone_id, iv, 80.0)
        assert z.intervention == iv and z.rainfall_mm_hr == 80.0
        assert z.water_level_m == r.water_level_m and z.risk == r.risk
        assert z.severity == pytest.approx(min(1.0, r.water_level_m / sim.MAX_WATER_LEVEL_M), abs=1e-4)
        assert 0.0 <= z.severity <= 1.0
        dr = z.drainage
        assert dr.effective_capacity_l_s == r.effective_capacity_l_s
        assert dr.inflow_l_s == r.inflow_l_s and dr.discharge_l_s == r.discharge_l_s
        assert dr.flood_reduction_pct == r.flood_reduction_pct
        assert dr.effective_capacity_l_s == pytest.approx(
            dr.nominal_capacity_l_s * (1 - dr.blockage), abs=0.2)
        assert dr.overflow_ratio >= 0

def test_intervention_semantics_on_drainage_state():
    st = lambda iv: build_residual_state(W, 80.0, {"zone_subway": iv}).zone("zone_subway").drainage
    base = st("none")
    assert base.blockage == geo.DRAIN_SEGMENTS["zone_subway"]["blockage"]
    assert st("clear").blockage == 0.0 and st("clear").nominal_capacity_l_s == base.nominal_capacity_l_s
    assert st("add").nominal_capacity_l_s == base.nominal_capacity_l_s + sim.ADD_SECONDARY_CAPACITY_L_S
    assert st("relocate").blockage == sim.RELOCATE_RESIDUAL_BLOCKAGE
    assert st("combine").nominal_capacity_l_s > st("relocate").nominal_capacity_l_s

def test_monotonic_residual_flooding_in_state():
    lv = lambda iv: build_residual_state(W, 80.0, {"zone_subway": iv}).zone("zone_subway").water_level_m
    assert lv("combine") <= lv("clear") <= lv("none")

def test_default_is_no_intervention_and_per_zone_mix():
    s = build_residual_state(W, 60.0, {"zone_marol": "clear"})
    assert s.zone("zone_marol").intervention == "clear"
    assert all(z.intervention == "none" for z in s.zones if z.zone_id != "zone_marol")
    assert [z.intervention for z in build_residual_state(W, 60.0).zones] == ["none"] * 6

def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        build_residual_state(W, 60.0, {"zone_nowhere": "clear"})
    with pytest.raises(ValueError):
        build_residual_state(W, 60.0, {"zone_subway": "dredge"})
    with pytest.raises(ValueError):
        build_residual_state(W, -1.0)

def test_deterministic():
    assert build_residual_state(W, 95.0) == build_residual_state(W, 95.0)


# ---- link accessibility ----------------------------------------------------
def test_link_zone_map_nearest_midpoint_and_no_facility_zones():
    m = link_zone_map(W)
    assert set(m) == {l.link_id for l in W.links} and set(m.values()) <= set(ZONES)
    from floodops.roadgraph import haversine_km
    for l in W.links:
        a, b = geo.NODES[l.a], geo.NODES[l.b]
        ml, mo = (a["lat"] + b["lat"]) / 2, (a["lon"] + b["lon"]) / 2
        dist = {z: haversine_km(ml, mo, geo.NODES[geo.CATCHMENTS[z]["center_node"]]["lat"],
                                geo.NODES[geo.CATCHMENTS[z]["center_node"]]["lon"]) for z in ZONES}
        assert dist[m[l.link_id]] == min(dist.values())
    assert m["bridge_1"] == "zone_subway" and m["bridge_2"] == "zone_marol"

def test_link_accessibility_follows_zone_level_and_threshold():
    s = build_residual_state(W, 95.0)
    for l in s.links:
        z = s.zone(l.zone_id)
        assert l.water_level_m == z.water_level_m
        assert l.accessible == (z.water_level_m < DEFAULT_BLOCKED_WATER_LEVEL_M)
    assert set(s.blocked_link_ids) == {l.link_id for l in s.links if not l.accessible}

def test_threshold_is_configurable_and_boundary_is_blocked():
    lv = build_residual_state(W, 60.0).zone("zone_seepz").water_level_m   # 0.4
    s_hi = build_residual_state(W, 60.0, blocked_threshold_m=lv + 0.01)
    s_eq = build_residual_state(W, 60.0, blocked_threshold_m=lv)
    link = next(l.link_id for l in W.links if link_zone_map(W)[l.link_id] == "zone_seepz")
    assert s_hi.link(link).accessible and not s_eq.link(link).accessible
    assert build_residual_state(W, 60.0, blocked_threshold_m=99.0).blocked_link_ids == ()
    assert all(l.blocked_threshold_m == lv for l in s_eq.links)

def test_interventions_reopen_links():
    none = set(build_residual_state(W, 95.0).blocked_link_ids)
    comb = set(build_residual_state(W, 95.0, {z: "combine" for z in ZONES}).blocked_link_ids)
    assert comb < none

def test_stage2_does_not_touch_stage1_world_or_failures():
    before = build_world()
    build_residual_state(W, 95.0)
    assert W == before
    assert "bridge_1" in link_zone_map(W)   # failure links keep ids; flood is reported separately


# ---- provenance ------------------------------------------------------------
def test_provenance_on_every_state_object_and_summary():
    s = build_residual_state(W, 95.0)
    for o in s.all_objects():
        assert has_provenance(o)
        assert o.provenance.tag == "SIMULATED" and o.provenance.seed == W.provenance.seed
        assert o.provenance.generator.startswith("floodops.world.residual")
    sm = s.summary()
    assert has_provenance(sm) and sm["banner"] == BANNER

def test_seed_propagates_from_world():
    s = build_residual_state(build_world(7), 95.0)
    assert all(o.provenance.seed == 7 for o in s.all_objects())

def test_new_provisional_defaults_registered():
    ids = {p.id for p in PROVISIONAL_DEFAULTS}
    assert {"P9", "P10", "P11", "P12", "P13"} <= ids
    assert DEFAULT_BLOCKED_WATER_LEVEL_M == 0.3
