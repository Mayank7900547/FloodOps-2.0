"""Stage 4: tests for the risk-weighted stress figure (stress_eval.risk_weighted_coverage; SYNTHETIC; reported beside Metric B).

Validation-side arithmetic on a FIXED plan's closure coverage, checked against an independent float recomputation and against the
definition it generalises (equal risks give Metric B). It never changes the agreed Part 1 vs Part 2 rule.
"""
import ast
import random
from fractions import Fraction
from pathlib import Path
import pytest
from floodops.stage4 import family2 as F2, link_risk as LR, planning as P, runner as RN, stress_eval as SE
from floodops.world.residual import build_residual_state

SRC = Path(__file__).resolve().parents[1] / "src" / "floodops" / "stage4" / "stress_eval.py"


@pytest.fixture(scope="module")
def R():
    return RN.Runner()


@pytest.fixture(scope="module")
def ev(R):
    sc = F2.SyntheticBridgeScenario(60, 10, 20, False, ("bridge_2", "bridge_1"))
    d, c = R.demand(60), R.d_ref / sc.capacity_divisor
    p1 = P.plan_b_part1(R.world, sc, d, c)
    return SE.evaluate_plan(p1.chosen, d, SE.closure_sets(R.world, P.network_after(R.world, sc, 2), sc.failed_link_ids))


def ids(ev):
    return list(ev.sets.candidate_ids)


@pytest.mark.parametrize("r", [1, 0.5, 0.0123])
def test_equal_risks_reproduce_metric_b_exactly(ev, r):
    assert SE.risk_weighted_coverage(ev, {l: r for l in ids(ev)})["value"] == ev.metric_b_all


def test_a_single_weighted_closure_gives_that_closures_coverage(ev):
    for lid in ids(ev):
        risks = {l: 0 for l in ids(ev)}
        risks[lid] = 0.7
        assert SE.risk_weighted_coverage(ev, risks)["value"] == Fraction(ev.coverage_cents[lid], ev.total_demand_cents)


def test_matches_an_independent_float_recomputation(ev):
    rnd = random.Random(2)
    for _ in range(25):
        risks = {l: round(rnd.random(), 4) for l in ids(ev)}
        tw = sum(risks.values())
        want = sum(risks[l] * ev.coverage_cents[l] for l in risks) / (ev.total_demand_cents * tw)
        assert float(SE.risk_weighted_coverage(ev, risks)["value"]) == pytest.approx(want, rel=1e-12)


def test_zero_total_risk_is_undefined_not_zero(ev):
    out = SE.risk_weighted_coverage(ev, {l: 0 for l in ids(ev)})
    assert out["value"] is None and out["weight_total"] == 0


def test_a_missing_candidate_risk_is_refused_and_extra_ids_are_ignored(ev):
    with pytest.raises(ValueError, match="no risk given"):
        SE.risk_weighted_coverage(ev, {l: 0.5 for l in ids(ev)[1:]})
    base = SE.risk_weighted_coverage(ev, {l: 0.5 for l in ids(ev)})["value"]
    assert SE.risk_weighted_coverage(ev, {**{l: 0.5 for l in ids(ev)}, "not_a_link": 1.0})["value"] == base


@pytest.mark.parametrize("bad", [-0.1, 1.1, float("nan"), "0.5", True, None])
def test_invalid_risks_are_refused(ev, bad):
    risks = {l: 0.5 for l in ids(ev)}
    risks[ids(ev)[0]] = bad
    with pytest.raises(ValueError):
        SE.risk_weighted_coverage(ev, risks)


def test_the_value_lies_between_zero_and_one(ev):
    rnd = random.Random(9)
    for _ in range(20):
        v = SE.risk_weighted_coverage(ev, {l: round(rnd.random(), 4) for l in ids(ev)})["value"]
        assert v is None or 0 <= v <= 1


def test_heavier_risk_on_a_lower_coverage_closure_lowers_the_figure(ev):
    lo = min(ids(ev), key=lambda l: ev.coverage_cents[l])
    hi = max(ids(ev), key=lambda l: ev.coverage_cents[l])
    assert ev.coverage_cents[lo] < ev.coverage_cents[hi]
    a = SE.risk_weighted_coverage(ev, {**{l: 0.5 for l in ids(ev)}, lo: 0.9, hi: 0.1})["value"]
    b = SE.risk_weighted_coverage(ev, {**{l: 0.5 for l in ids(ev)}, lo: 0.1, hi: 0.9})["value"]
    assert a < b


def test_it_works_on_the_real_ml_risks_and_is_labelled_simulator_based(R, ev):
    pred = LR.predict_link_risk(R.world, build_residual_state(R.world, 60, {}), LR.train_link_risk_models())
    out = SE.risk_weighted_coverage(ev, pred.risk_by_link())
    assert out["value"] is not None and 0 <= out["value"] <= 1 and "SIMULATOR-BASED" in out["label"]


def test_the_agreed_selection_rule_does_not_use_it_and_the_module_still_imports_no_optimizer():
    text = SRC.read_text(encoding="utf-8")
    tree = ast.parse(text)
    for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in ("compare_part2_to_part1", "require_same_situation")):
        assert "risk_weighted" not in (ast.get_source_segment(text, fn) or "")
    mods = {(n.module or "") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not {m for m in mods if m.split(".")[-1] in ("allocation", "robust", "planning", "runner")}


# ------------------------------------------------------------------------------------------------ in the optimizer's record
from floodops.stage4 import operational_state as OS, response as RS     # noqa: E402

FIRST, SECOND = "bridge_2", "bridge_1"


def _state(R, risks=()):
    st = OS.initial_state()
    for z, v in R.demand(60).items():
        st = OS.apply_update(st, OS.ZoneImpactPredicted(z, 0.5, v), "ml")
    st = OS.apply_update(st, OS.UnitsObserved(10), "ops")
    for l in (FIRST, SECOND):
        st = OS.apply_update(st, OS.LinkFailed(l), "field")
    for l, r in risks:
        st = OS.apply_update(st, OS.LinkFailureRisk(l, r), "ml")
    return st


@pytest.fixture(scope="module")
def ml_risks(R):
    return sorted(LR.predict_link_risk(R.world, build_residual_state(R.world, 60, {}), LR.train_link_risk_models()).risk_by_link().items())


def test_plan_b_candidates_carry_the_figure_when_ml_risks_exist_and_it_matches_a_direct_computation(R, ml_risks):
    S = RS.ResponseSettings(20, R.d_ref / 10, None)                  # preparation off: only the confirmed-state decision is looked at
    r = RS.respond(R.world, _state(R, ml_risks), S)
    assert r.decision.startswith("plan_b") and len(r.candidates) == 2
    sc = F2.SyntheticBridgeScenario(60, 10, 20, False, (FIRST, SECOND))
    d, c = R.demand(60), R.d_ref / 10
    sets = SE.closure_sets(R.world, P.network_after(R.world, sc, 2), sc.failed_link_ids)
    p1, p2 = P.plan_b_part1(R.world, sc, d, c), P.plan_b_part2(R.world, sc, d, c, sets.optimized).plan
    for cand, plan in zip(r.candidates, (p1, p2)):
        want = SE.risk_weighted_coverage(SE.evaluate_plan(plan.chosen, d, sets), dict(ml_risks))["value"]
        assert cand["risk_weighted_stress"] == round(float(want), 6)
        assert set(cand["assignments"]) == set(plan.chosen)


def test_the_figure_is_absent_without_ml_risks_and_never_changes_the_decision(R, ml_risks):
    S = RS.ResponseSettings(20, R.d_ref / 10, None)
    without, with_ = RS.respond(R.world, _state(R), S), RS.respond(R.world, _state(R, ml_risks), S)
    assert all(c["risk_weighted_stress"] is None for c in without.candidates)
    assert (without.decision, without.reason) == (with_.decision, with_.reason) and without.active == with_.active
    assert without.comparison == with_.comparison


def test_a_partial_set_of_risks_gives_no_figure_not_a_guess(R, ml_risks):
    S = RS.ResponseSettings(20, R.d_ref / 10, None)
    r = RS.respond(R.world, _state(R, ml_risks[:3]), S)
    assert all(c["risk_weighted_stress"] is None for c in r.candidates)
