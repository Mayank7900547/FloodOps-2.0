"""Stage 3 tests: ML impact prediction on the residual flood state."""
import dataclasses, hashlib, pathlib
import numpy as np
import pytest

from floodops import geography as geo, simulator as sim, ml_prediction as mlp
from floodops import impact_prediction as ip
from floodops.world import (build_world, build_residual_state, has_provenance, BANNER,
                            PROVISIONAL_DEFAULTS)
from floodops.world.defaults import HIGH_IMPACT_SEVERITY, DEMAND_SCORE_MAX

W = build_world()
ZONES = list(geo.CATCHMENTS)
ALL = lambda iv: {z: iv for z in ZONES}


@pytest.fixture(scope="module")
def models():
    return ip.train_impact_models()

def pred(models, rain, iv="none", **kw):
    st = build_residual_state(W, rain, ALL(iv) if isinstance(iv, str) else iv)
    return st, ip.predict_impact(W, st, models, **kw)


# ---- fields / mapping -------------------------------------------------------
def test_outputs_have_all_fields_and_ranges(models):
    st, p = pred(models, 95.0)
    assert [z.zone_id for z in p.zones] == ZONES
    for z in p.zones:
        assert 0 <= z.predicted_severity <= 1 and z.predicted_demand >= 0
        assert 0 <= z.demand_score <= 1
        assert z.predicted_risk in {"SAFE", "LOW", "MODERATE", "HIGH", "CRITICAL"}
        assert z.intervention == "none"
        assert z.residual_severity == st.zone(z.zone_id).severity
    assert sorted(z.impact_rank for z in p.zones) == list(range(1, 7))

def test_rank_follows_predicted_demand(models):
    _, p = pred(models, 95.0)
    d = [z.predicted_demand for z in p.ranked()]
    assert d == sorted(d, reverse=True)

def test_demand_score_is_provisional_normalisation(models):
    _, p = pred(models, 95.0)
    for z in p.zones:
        assert z.demand_score == pytest.approx(min(1.0, z.predicted_demand / DEMAND_SCORE_MAX), abs=1e-3)

def test_demand_by_zone_matches_optimizer_input_shape(models):
    _, p = pred(models, 80.0)
    dz = p.demand_by_zone()
    assert set(dz) == set(ZONES) and all(isinstance(v, float) for v in dz.values())


# ---- connection to the residual state --------------------------------------
def test_prediction_tracks_residual_severity_across_scenarios(models):
    errs = []
    for rain in (30.0, 55.0, 72.5, 95.0, 120.0):
        for iv in ("none", "clear", "add", "relocate", "combine"):
            st, p = pred(models, rain, iv)
            errs += [abs(z.predicted_severity - z.residual_severity) for z in p.zones]
    assert np.mean(errs) < 0.03 and max(errs) < 0.15

def test_interventions_reduce_predicted_demand(models):
    tot = lambda iv: sum(pred(models, 95.0, iv)[1].demand_by_zone().values())
    assert tot("combine") < tot("clear") < tot("none")

def test_prediction_responds_to_residual_state_not_a_label(models):
    # same rainfall/zone attributes, different post-intervention drainage -> different prediction
    a = pred(models, 80.0, {"zone_subway": "none"})[1].zone("zone_subway")
    b = pred(models, 80.0, {"zone_subway": "combine"})[1].zone("zone_subway")
    assert b.predicted_severity < a.predicted_severity and b.predicted_demand < a.predicted_demand

def test_higher_rainfall_never_lowers_total_predicted_demand(models):
    tots = [sum(pred(models, r)[1].demand_by_zone().values()) for r in (20, 40, 60, 80, 100)]
    assert tots == sorted(tots)

def test_model_quality_metrics_recorded(models):
    m = models.metrics
    assert m["severity_r2"] > 0.95 and m["demand_r2"] > 0.9
    assert "simulator-generated" in m["trained_on"]


# ---- high-impact rule -------------------------------------------------------
def test_high_impact_flag_matches_rule_and_is_configurable(models):
    _, p = pred(models, 95.0)
    assert all(z.high_impact == (z.predicted_severity >= HIGH_IMPACT_SEVERITY) for z in p.zones)
    assert HIGH_IMPACT_SEVERITY == pytest.approx(2.0 / 3.6)
    assert p.high_impact_zones and p.high_impact_zones[0] in ZONES
    _, none = pred(models, 95.0, high_impact_severity=1.01)
    assert none.high_impact_zones == ()
    _, allz = pred(models, 95.0, high_impact_severity=0.0)
    assert len(allz.high_impact_zones) == 6

def test_combine_clears_high_impact_zones_at_95mm(models):
    assert pred(models, 95.0, "none")[1].high_impact_zones
    assert pred(models, 95.0, "combine")[1].high_impact_zones == ()


# ---- Stage 2 unresolved items are not consumed ------------------------------
def test_accessibility_threshold_does_not_affect_prediction(models):
    st1 = build_residual_state(W, 95.0, blocked_threshold_m=0.3)
    st2 = build_residual_state(W, 95.0, blocked_threshold_m=5.0)
    assert st1.blocked_link_ids != st2.blocked_link_ids
    assert ip.predict_impact(W, st1, models).zones == ip.predict_impact(W, st2, models).zones

def test_has_secondary_is_not_a_feature_and_add_is_unchanged():
    assert "has_secondary" not in ip.FEATURES
    assert not any("accessib" in f or "blocked" in f for f in ip.FEATURES)
    assert sim._drain_after("zone_seepz", "add")[0] - geo.DRAIN_SEGMENTS["zone_seepz"]["capacity_l_s"] == 150

def test_no_graph_or_world_mutation(models):
    before = build_world()
    pred(models, 95.0)
    assert W == before


# ---- provenance -------------------------------------------------------------
def test_provenance_everywhere(models):
    _, p = pred(models, 95.0)
    for o in p.all_objects():
        assert has_provenance(o) and o.provenance.tag == "SIMULATED"
        assert o.provenance.seed == W.provenance.seed
        assert "simulator-generated" in o.provenance.basis
        assert o.provenance.generator == ip.GEN
    s = p.summary()
    assert has_provenance(s) and s["banner"] == BANNER

def test_seed_propagates_from_world(models):
    w7 = build_world(7)
    p = ip.predict_impact(w7, build_residual_state(w7, 95.0), models)
    assert all(o.provenance.seed == 7 for o in p.all_objects())

def test_stage3_provisionals_registered():
    assert {"P14", "P15", "P16"} <= {x.id for x in PROVISIONAL_DEFAULTS}


# ---- persistence + determinism ---------------------------------------------
def test_save_load_roundtrip_and_get_trains_when_absent(models, tmp_path):
    path = ip.save_impact_models(models, tmp_path / "m.joblib")
    st = build_residual_state(W, 95.0)
    assert ip.predict_impact(W, st, ip.load_impact_models(path)).zones == ip.predict_impact(W, st, models).zones

def test_training_deterministic():
    a, b = ip.train_impact_models(), ip.train_impact_models()
    st = build_residual_state(W, 90.0)
    assert ip.predict_impact(W, st, a).zones == ip.predict_impact(W, st, b).zones


# ---- backward compatibility -------------------------------------------------
def test_existing_ml_module_and_cached_model_untouched():
    root = pathlib.Path(mlp.__file__).resolve().parents[2]
    assert hashlib.md5(pathlib.Path(mlp.__file__).read_bytes()).hexdigest() == "77cf37a86a6ed03d7e78a28f81fa0573"
    assert hashlib.md5((root / "models" / "floodops_models.joblib").read_bytes()).hexdigest() == "1e84e17acfd2944a2f8130ecb3a29f87"

def test_existing_predict_all_zones_still_works():
    df = mlp.predict_all_zones(95.0, {z: "none" for z in ZONES})
    assert len(df) == 6 and {"predicted_flood_severity", "predicted_emergency_demand"} <= set(df.columns)
