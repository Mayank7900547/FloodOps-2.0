"""Stage 4: tests for the ML link flood-block risk predictor (link_risk.py; SYNTHETIC; simulator-trained).

These check the predictor's contract: what it is trained on (no leakage), what it reports (one labelled probability per routing link,
following the closure rule and the link-to-zone map), what it must not do (close a link, plan, import an optimizer), and how its
output reaches the optimizer (through the operational state's predicted tier only). No real-world accuracy is asserted; the few
behaviour checks are sanity checks of direction against the simulator, not experimental outcomes.
"""
import ast
from pathlib import Path
import pytest
from floodops import simulator as sim
from floodops.stage4 import (closure as C, link_risk as LR, operational_state as OS, response as RS, runner as RN)
from floodops.world import build_world, defaults as D
from floodops.world.residual import build_residual_state, link_zone_map

SRC = Path(__file__).resolve().parents[1] / "src" / "floodops" / "stage4" / "link_risk.py"
FIRST, SECOND = "bridge_2", "bridge_1"                          # test input only


@pytest.fixture(scope="module")
def world():
    return build_world()


@pytest.fixture(scope="module")
def models():
    return LR.train_link_risk_models()


def forecast(world, rain, iv="none"):
    return build_residual_state(world, rain, {z.zone_id: iv for z in world.zones})


def by_zone(pred):
    return {l.zone_id: l.risk for l in pred.links}


# ------------------------------------------------------------------------------------------------ training: labels and leakage
def test_labels_are_the_simulators_own_blocking_rule():
    import numpy as np
    from floodops import ml_prediction as mlp
    df = mlp.generate_training_data()
    X, y = LR.training_set(df)
    assert (y == (df["water_level_m"].to_numpy() >= D.DEFAULT_BLOCKED_WATER_LEVEL_M)).all()
    assert len(X) == len(y) == len(df) and set(np.unique(y)) == {0, 1}


def test_default_blocking_level_is_the_existing_p9_value(models):
    assert models.threshold_m == D.DEFAULT_BLOCKED_WATER_LEVEL_M == 0.3


def test_features_exclude_the_realised_blockage_and_the_water_level():
    banned = {"blockage", "water_level_m", "flood_severity", "emergency_demand"}
    assert not banned & set(LR.FEATURES)                       # a forecast cannot know them: leakage would fake certainty
    assert "base_blockage" in LR.FEATURES and "rainfall_mm_hr" in LR.FEATURES


def test_training_features_use_the_configured_drain_not_the_jittered_one():
    from floodops import geography as geo
    from floodops import ml_prediction as mlp
    df = mlp.generate_training_data(n_samples_per_zone=20)
    X, _ = LR.training_set(df)
    for (_, r), (_, x) in zip(df.iterrows(), X.iterrows()):
        assert x["base_blockage"] == geo.DRAIN_SEGMENTS[r["zone"]]["blockage"]


def test_metrics_are_reported_and_labelled_simulator_based(models):
    m = models.metrics
    assert "simulator" in m["trained_on"] and "not real" in m["trained_on"]
    for k in ("accuracy", "roc_auc", "brier"):
        assert 0.0 <= m[k] <= 1.0
    assert m["roc_auc"] >= 0.5                                  # better than chance on held-out simulator data: a sanity floor
    assert m["n_train"] + m["n_test"] == 3000


def test_a_single_class_training_set_is_refused():
    with pytest.raises(ValueError):
        LR.train_link_risk_models(threshold_m=99.0)             # nothing is ever blocked at 99 m


def test_training_is_deterministic():
    a, b = LR.train_link_risk_models(), LR.train_link_risk_models()
    assert a.metrics == b.metrics


# ------------------------------------------------------------------------------------------------ prediction: shape and rules
def test_one_risk_per_routing_link_in_world_order_and_no_spurs(world, models):
    p = LR.predict_link_risk(world, forecast(world, 60), models)
    routing = [l.link_id for l in C.routing_links(world)]
    assert [l.link_id for l in p.links] == routing
    assert not {l.link_id for l in world.links if l.link_id not in routing} & {l.link_id for l in p.links}


def test_risks_are_probabilities(world, models):
    for rain in (10, 45, 140):
        assert all(0.0 <= l.risk <= 1.0 for l in LR.predict_link_risk(world, forecast(world, rain), models).links)


def test_links_follow_the_link_to_zone_map_and_share_their_zones_risk(world, models):
    p = LR.predict_link_risk(world, forecast(world, 45), models)
    zmap = link_zone_map(world)
    seen = {}
    for l in p.links:
        assert l.zone_id == zmap[l.link_id]
        assert seen.setdefault(l.zone_id, l.risk) == l.risk


def test_each_links_risk_is_its_own_zones_model_probability(world, models):
    """Independent recomputation: the model's probability for the zone's own features, not a shared or first-zone value."""
    st = forecast(world, 45)
    zinfo = {z.zone_id: z for z in world.zones}
    drains = {x.zone_id: x for x in world.drains}
    want = {}
    for zs in st.zones:
        z, dr = zinfo[zs.zone_id], drains[zs.zone_id]
        X = LR._features([(zs.rainfall_mm_hr, zs.intervention, dr.capacity_l_s, dr.blockage, dr.has_secondary, z.elevation_m,
                           z.population_density)])
        want[zs.zone_id] = round(float(models.model.predict_proba(X)[0, 1]), 4)
    p = LR.predict_link_risk(world, st, models)
    assert all(l.risk == want[l.zone_id] for l in p.links)
    assert len({l.risk for l in p.links}) > 1                      # zones differ at 45 mm/hr in this world: not one shared number


def test_forecast_rainfall_and_labels_are_carried(world, models):
    p = LR.predict_link_risk(world, forecast(world, 45), models)
    d = p.as_dict()
    assert p.rainfall_mm_hr == 45 and d["label"] == "SYNTHETIC" and "not real incident data" in d["basis"]
    assert "not structural" in d["basis"] and d["kind"] == "predicted_link_flood_block_risk"
    assert p.risk_by_link() == {l.link_id: l.risk for l in p.links}


def test_prediction_is_deterministic_and_changes_nothing(world, models):
    st = forecast(world, 60)
    before = st.summary()
    a, b = LR.predict_link_risk(world, st, models), LR.predict_link_risk(world, st, models)
    assert a == b and st.summary() == before


@pytest.mark.parametrize("zone", [z.zone_id for z in build_world().zones])
def test_sanity_direction_against_the_simulator(world, models, zone):
    """Sanity only (not an outcome): heavy rain with no intervention is no less risky than light rain with the best intervention."""
    hi = by_zone(LR.predict_link_risk(world, forecast(world, 140, "none"), models))
    lo = by_zone(LR.predict_link_risk(world, forecast(world, 10, "combine"), models))
    if zone in hi:
        assert hi[zone] >= lo[zone]


def test_more_forecast_rain_raises_risk_for_the_same_intervention(world, models):
    lo = by_zone(LR.predict_link_risk(world, forecast(world, 10, "none"), models))
    hi = by_zone(LR.predict_link_risk(world, forecast(world, 60, "none"), models))
    assert all(hi[z] >= lo[z] for z in lo) and any(hi[z] > lo[z] + 0.5 for z in lo)      # direction sanity against the simulator


def test_an_intervention_lowers_the_zones_risk_at_moderate_rain(world, models):
    none = by_zone(LR.predict_link_risk(world, forecast(world, 60, "none"), models))
    comb = by_zone(LR.predict_link_risk(world, forecast(world, 60, "combine"), models))
    assert all(comb[z] <= none[z] for z in none) and any(comb[z] < none[z] - 0.5 for z in none)


def test_unknown_intervention_is_refused(world, models):
    st = build_residual_state(world, 60, {})
    object.__setattr__(st.zones[0], "intervention", "teleport")      # the frozen record is altered only to provoke the refusal
    with pytest.raises(ValueError):
        LR.predict_link_risk(world, st, models)


# ------------------------------------------------------------------------------------------------ boundaries
def test_the_predictor_imports_no_optimizer_planner_validation_or_state():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            names |= set((n.module or "").split(".")) | {a.name for a in n.names}
        elif isinstance(n, ast.Import):
            names |= {part for a in n.names for part in a.name.split(".")}
    for banned in ("planning", "repair", "allocation", "robust", "response", "stress_eval", "sequence_checks", "runner",
                   "operational_state", "integrated", "validation", "optimization"):
        assert banned not in names, banned


def test_no_link_id_or_plan_word_is_hardcoded(world):
    ids = {l.link_id for l in world.links}
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    assert not {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)} & ids


def test_source_is_labelled_simulator_based_and_not_structural():
    text = SRC.read_text(encoding="utf-8")
    assert "SYNTHETIC" in text and "not real incident data" in text and "NOT structural" in text


# ------------------------------------------------------------------------------------------------ how it reaches the optimizer
def to_updates(pred):
    return [OS.LinkFailureRisk(l, r) for l, r in sorted(pred.risk_by_link().items())]


def test_a_prediction_enters_only_the_predicted_tier_and_closes_nothing(world, models):
    st = OS.initial_state()
    for u in to_updates(LR.predict_link_risk(world, forecast(world, 140), models)):
        st = OS.apply_update(st, u, "ml link-risk (SYNTHETIC)")
    assert st.confirmed.failed_links == () and all(h.tier == "predicted" for h in st.history)
    assert len(st.predicted.link_failure_risk) == len({l.link_id for l in C.routing_links(world)})


@pytest.fixture(scope="module")
def R():
    return RN.Runner()


def full_state(R, risks):
    d = R.demand(60)
    st = OS.initial_state()
    for z, v in d.items():
        st = OS.apply_update(st, OS.ZoneImpactPredicted(z, 0.5, v), "ml")
    st = OS.apply_update(st, OS.UnitsObserved(10), "ops")
    for l, r in risks:
        st = OS.apply_update(st, OS.LinkFailureRisk(l, r), "ml")
    return st


def test_predicted_risks_prepare_plans_but_never_change_the_active_plan(R, world, models):
    S = RS.ResponseSettings(20, R.d_ref / 10)                          # the default threshold
    base = RS.respond(R.world, full_state(R, ()), S)
    risks = sorted(LR.predict_link_risk(R.world, forecast(R.world, 60), models).risk_by_link().items())
    r = RS.respond(R.world, full_state(R, risks), S)
    assert r.active == base.active and r.decision == base.decision          # nothing is executed
    flagged = {l for l, v in risks if v >= S.risk_threshold}
    assert {l for l, _ in r.flagged_risks} == flagged and {p.trigger_link for p in r.prepared} == flagged
    assert flagged                                                      # at 60 mm/hr without intervention some links are flagged
    assert all("NOT ACTIVE" in d["status"] for d in r.as_dict()["prepared"])


# ------------------------------------------------------------------------------------------------ the 0.5 threshold
def test_the_default_threshold_is_one_half():
    assert RS.RISK_THRESHOLD == 0.5 and RS.ResponseSettings(20, 1.0).risk_threshold == 0.5


def test_a_risk_exactly_at_the_threshold_prepares_a_plan_and_just_below_does_not(R):
    S = RS.ResponseSettings(20, R.d_ref / 10)
    at = RS.respond(R.world, full_state(R, [(FIRST, 0.5)]), S)
    below = RS.respond(R.world, full_state(R, [(FIRST, 0.49)]), S)
    assert [p.trigger_link for p in at.prepared] == [FIRST] and [l for l, _ in at.flagged_risks] == [FIRST]
    assert below.prepared == () and below.flagged_risks == ()
