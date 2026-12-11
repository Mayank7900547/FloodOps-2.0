"""Stage 4: tests for the optimization workflow `respond` (response.py; SYNTHETIC; merged from the other session's bundle and adapted to this chain's Part 2 API).

respond READS the operational state and decides everything itself: inputs, network (confirmed failures only), keep / still-valid /
prepared-activation, the planner rule (Plan A, R-A, Plan B Part 1 and 2 with the agreed selection rule), and contingency
preparation for PREDICTED failures. Scripted runs must reproduce the existing planners exactly; spies prove dispatch.
"""
import ast
import json
from pathlib import Path
import pytest
from floodops.stage4 import (closure as C, family2 as F2, operational_state as OS, planning as P, repair as RP,
                             response as RS, runner as RN, stress_eval as SE)

STAGE4 = Path(__file__).resolve().parents[1] / "src" / "floodops" / "stage4"
FIRST, SECOND = "bridge_2", "bridge_1"                         # test input only
CONFIGS = {"reference": (10, 20), "variant1": (5, 20), "variant2": (10, 15)}


@pytest.fixture(scope="module")
def R():
    return RN.Runner()


def sets_for(R, sc):
    """Closure sets for a two-failure Family 2 scenario on this chain's graph-level `stress_eval.closure_sets`."""
    return SE.closure_sets(R.world, P.network_after(R.world, sc, 2), sc.failed_link_ids)


def build_state(R, units=10, failed=(), risks=(), skip_zone=None):
    d = R.demand(60)
    st = OS.initial_state()
    for z, v in d.items():
        if z != skip_zone:
            st = OS.apply_update(st, OS.ZoneImpactPredicted(z, 0.5, v), "ml")
    if units is not None:
        st = OS.apply_update(st, OS.UnitsObserved(units), "ops")
    for l in failed:
        st = OS.apply_update(st, OS.LinkFailed(l), "field")
    for l, r in risks:
        st = OS.apply_update(st, OS.LinkFailureRisk(l, r), "ml")
    return st, d


def settings(R, T=20, thr=None):
    return RS.ResponseSettings(T, R.d_ref / 10, thr)


def add(st, *events):
    for e in events:
        st = OS.apply_update(st, e)
    return st


# ------------------------------------------------------------------------------------------------ network and generalizations
@pytest.mark.parametrize("k", [0, 1, 2])
def test_network_from_failures_equals_network_after(R, k):
    sc = F2.SyntheticBridgeScenario(60, 10, 20, False, (FIRST, SECOND))
    a, b = RS.network_from_failures(R.world, (FIRST, SECOND)[:k]), P.network_after(R.world, sc, k)
    key = lambda g: sorted((tuple(sorted((u, v))), d["link_id"], round(d["w"], 9)) for u, v, d in g.edges(data=True))
    assert key(a) == key(b)


def test_network_from_failures_refuses_non_routing_links_and_allows_any_count(R):
    with pytest.raises(ValueError):
        RS.network_from_failures(R.world, ("no_such_link",))
    routing = [l.link_id for l in C.routing_links(R.world)]
    assert RS.network_from_failures(R.world, routing[:4]) is not None          # four failures: no cap


@pytest.mark.parametrize("cfg", CONFIGS)
def test_graph_level_part2_equals_the_family2_caller(R, cfg):
    u, T = CONFIGS[cfg]
    sc = F2.SyntheticBridgeScenario(60, u, T, False, (FIRST, SECOND))
    d, c = R.demand(60), R.d_ref / 10
    g = P.network_after(R.world, sc, 2)
    sets = sets_for(R, sc)
    assert sets == SE.closure_sets(R.world, g, sc.failed_link_ids)
    old = P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    new = P.plan_b_part2_on(R.world, g, sc.failed_link_ids, T, u, d, c, sets.optimized,
                            P.plan_coverage_max(R.world, g, T, d, c, u, label="Plan B Part 1"))
    assert old == new


# ------------------------------------------------------------------------------------------------ scripted runs reproduce the planners
@pytest.mark.parametrize("cfg", CONFIGS)
def test_scripted_sequence_reproduces_plan_a_then_ra_then_plan_b(R, cfg):
    u, T = CONFIGS[cfg]
    d, c = R.demand(60), R.d_ref / 10
    st, _ = build_state(R, u)
    S = settings(R, T)
    r0 = RS.respond(R.world, st, S)
    sc2 = F2.SyntheticBridgeScenario(60, u, T, False, (FIRST, SECOND))
    plan_a = P.plan_a(R.world, sc2, d, c)
    assert r0.decision == "plan_a" and r0.active.assignments == plan_a.chosen
    st1 = add(st, OS.LinkFailed(FIRST))
    r1 = RS.respond(R.world, st1, S, r0)
    ra = RP.repair_plan_a(R.world, F2.SyntheticBridgeScenario(60, u, T, False, (FIRST,)), plan_a.chosen, d, c)
    assert r1.decision == "adapted_plan_a" and r1.active.assignments == ra.assignments
    st2 = add(st1, OS.LinkFailed(SECOND))
    r2 = RS.respond(R.world, st2, S, r1)
    p1 = P.plan_b_part1(R.world, sc2, d, c)
    sets = sets_for(R, sc2)
    p2 = P.plan_b_part2(R.world, sc2, d, c, sets.optimized)
    cmp_ = SE.compare_part2_to_part1(SE.evaluate_plan(p1.chosen, d, sets), SE.evaluate_plan(p2.plan.chosen, d, sets))
    if cfg == "variant2":                                    # the second failure changes nothing for Adapted Plan A
        assert r2.decision == "kept_still_valid" and r2.active.label == "Adapted Plan A"
    else:
        want = p2.plan if cmp_["selected"] == "part2" else p1
        assert r2.decision == f"plan_b_part{2 if cmp_['selected'] == 'part2' else 1}"
        assert r2.active.assignments == want.chosen and r2.comparison == cmp_
        assert [x["label"] for x in r2.candidates] == ["Plan B Part 1", "Plan B Part 2"]


def test_any_number_of_confirmed_failures_is_handled(R):
    sc = F2.SyntheticBridgeScenario(60, 10, 20, False, (FIRST, SECOND))
    base = {FIRST, SECOND}
    extra = None
    for l in C.routing_links(R.world):
        if l.link_id in base:
            continue
        g = RS.network_from_failures(R.world, (FIRST, SECOND, l.link_id))
        if C.depot_has_access(R.world, g):
            extra = l.link_id
            break
    assert extra
    st, _ = build_state(R, 10, (FIRST, SECOND, extra))
    r = RS.respond(R.world, st, settings(R))
    assert r.status == "ok" and r.decision.startswith("plan_b") and r.active.assumed_failed == (FIRST, SECOND, extra)


# ------------------------------------------------------------------------------------------------ dispatch (spies)
def spies(monkeypatch):
    calls = []
    for mod, name in ((RP, "repair_plan_a"), (P, "plan_coverage_max"), (P, "plan_b_part2_on")):
        real = getattr(mod, name)
        monkeypatch.setattr(mod, name, (lambda real, name: lambda *a, **k: (calls.append((name, k.get("label"))), real(*a, **k))[1])(real, name))
    return calls


def test_each_rule_branch_calls_exactly_the_right_planner(R, monkeypatch):
    calls = spies(monkeypatch)
    S = settings(R)
    st, _ = build_state(R, 10)
    r0 = RS.respond(R.world, st, S)
    assert calls == [("plan_coverage_max", "Plan A")]
    calls.clear()
    r1 = RS.respond(R.world, add(st, OS.LinkFailed(FIRST)), S, r0)
    assert calls == [("repair_plan_a", None)]
    calls.clear()
    RS.respond(R.world, add(st, OS.LinkFailed(FIRST), OS.LinkFailed(SECOND)), S, r1)
    assert calls == [("plan_coverage_max", "Plan B Part 1"), ("plan_b_part2_on", None)]


def test_no_planner_runs_when_the_plan_is_kept(R, monkeypatch):
    S = settings(R)
    st, _ = build_state(R, 10)
    r0 = RS.respond(R.world, st, S)
    calls = spies(monkeypatch)
    r = RS.respond(R.world, st, S, r0)
    assert r.decision == "kept_no_change" and calls == []
    r = RS.respond(R.world, add(st, OS.RainfallForecast(80), OS.LinkFailureRisk(FIRST, 1.0)), S, r0)
    assert r.decision == "kept_no_change" and calls == []


# ------------------------------------------------------------------------------------------------ states and non-ready cases
def test_missing_inputs_plan_nothing_and_say_what_is_missing(R, monkeypatch):
    calls = spies(monkeypatch)
    st, _ = build_state(R, 10, skip_zone="zone_marol")
    r = RS.respond(R.world, st, settings(R))
    assert r.status == "waiting_for_inputs" and r.active is None and r.missing == ("demand:zone_marol",) and calls == []
    st, _ = build_state(R, None)
    assert RS.respond(R.world, st, settings(R)).missing == ("units_available",)


def test_invalid_link_in_the_state_is_reported_not_crashed(R):
    st, _ = build_state(R, 10)
    r = RS.respond(R.world, add(st, OS.LinkFailed("no_such_link")), settings(R))
    assert r.status == "invalid_input"


def test_no_access_keeps_the_prior_plan_but_marks_it_not_valid(R):
    st, _ = build_state(R, 10)
    S = settings(R)
    r0 = RS.respond(R.world, st, S)
    cut = next(l.link_id for l in C.routing_links(R.world)
               if not C.depot_has_access(R.world, RS.network_from_failures(R.world, (l.link_id,))))
    r1 = RS.respond(R.world, add(st, OS.LinkFailed(cut)), S, r0)
    assert r1.status == "no_access" and r1.active is r0.active and r1.active_valid is False and r1.prepared == ()


def test_a_failure_that_leaves_the_plan_valid_keeps_it(R):
    st, _ = build_state(R, 10)
    S = settings(R)
    r0 = RS.respond(R.world, st, S)
    used = set().union(*[c.links for c in r0.active.assignments.values()])
    harmless = next(l.link_id for l in C.routing_links(R.world) if l.link_id not in used
                    and C.depot_has_access(R.world, RS.network_from_failures(R.world, (l.link_id,))))
    r1 = RS.respond(R.world, add(st, OS.LinkFailed(harmless)), S, r0)
    assert r1.decision == "kept_still_valid" and r1.active is r0.active


def test_units_dropping_below_what_the_plan_holds_forces_a_new_plan(R):
    S = settings(R)
    st, _ = build_state(R, 10)
    r0 = RS.respond(R.world, st, S)
    r1 = RS.respond(R.world, add(st, OS.UnitsObserved(3)), S, r0)
    assert r1.decision == "plan_a" and r1.active.units_used <= 3


# ------------------------------------------------------------------------------------------------ predicted vs confirmed
def test_predictions_never_change_the_network_or_the_state(R):
    st, _ = build_state(R, 10, risks=((FIRST, 1.0),))
    before = st.as_dict()
    r_pred = RS.respond(R.world, st, settings(R))
    assert st.as_dict() == before                                   # respond never edits the state
    st_clean, _ = build_state(R, 10)
    assert r_pred.active.assignments == RS.respond(R.world, st_clean, settings(R)).active.assignments
    assert r_pred.active.assumed_failed == ()                        # a predicted failure is not a confirmed one


def test_respond_is_deterministic_and_json_serialisable(R):
    st, _ = build_state(R, 10, risks=((FIRST, 0.9),))
    S = settings(R, thr=0.7)
    a, b = RS.respond(R.world, st, S), RS.respond(R.world, st, S)
    assert a.as_dict() == b.as_dict()
    d = json.loads(json.dumps(a.as_dict()))
    assert d["label"] == "SYNTHETIC" and d["gates_not_evaluated"] == ["G1", "G3", "G4", "G5"] and "not people" in d["demand_note"]


# ------------------------------------------------------------------------------------------------ contingency preparation
def test_a_high_predicted_risk_prepares_a_plan_but_does_not_activate_it(R):
    S = settings(R, thr=0.7)
    st, _ = build_state(R, 10, risks=((FIRST, 0.9),))
    r = RS.respond(R.world, st, S)
    assert r.active.label == "Plan A" and r.active.assumed_failed == ()
    assert [p.trigger_link for p in r.prepared] == [FIRST] and r.flagged_risks == ((FIRST, 0.9),)
    p = r.prepared[0]
    assert p.decision in ("prepared", "no_new_plan_needed")
    if p.decision == "prepared":
        assert p.assumed_failed == (FIRST,) and p.plan is not None
        assert r.as_dict()["prepared"][0]["status"] == "PREPARED FOR A PREDICTED EVENT; NOT ACTIVE"


def test_risk_below_the_threshold_or_threshold_off_prepares_nothing(R):
    st, _ = build_state(R, 10, risks=((FIRST, 0.69),))
    assert RS.respond(R.world, st, settings(R, thr=0.7)).prepared == ()
    st, _ = build_state(R, 10, risks=((FIRST, 1.0),))
    r = RS.respond(R.world, st, settings(R, thr=None))
    assert r.prepared == () and r.flagged_risks == ()


def test_the_prepared_plan_is_activated_when_the_failure_is_confirmed(R, monkeypatch):
    S = settings(R, thr=0.7)
    st, _ = build_state(R, 10, risks=((FIRST, 0.9),))
    r0 = RS.respond(R.world, st, S)
    prepared = r0.prepared[0]
    assert prepared.decision == "prepared"
    calls = spies(monkeypatch)
    st1 = add(st, OS.LinkFailed(FIRST))
    r1 = RS.respond(R.world, st1, S, r0)
    assert r1.decision == "activated_prepared" and r1.active.assignments == prepared.plan.assignments
    assert r1.active.assumed_failed == (FIRST,) and calls == []
    assert any("CONFIRMED" in n for n in r1.notes)


def test_a_different_confirmed_failure_replans_instead_of_using_the_prepared_plan(R):
    S = settings(R, thr=0.7)
    st, _ = build_state(R, 10, risks=((FIRST, 0.9),))
    r0 = RS.respond(R.world, st, S)
    r1 = RS.respond(R.world, add(st, OS.LinkFailed(SECOND)), S, r0)
    assert r1.decision != "activated_prepared"


def test_a_prepared_plan_is_dropped_when_the_prediction_goes_away(R):
    S = settings(R, thr=0.7)
    st, _ = build_state(R, 10, risks=((FIRST, 0.9),))
    r0 = RS.respond(R.world, st, S)
    r1 = RS.respond(R.world, add(st, OS.LinkFailureRisk(FIRST, 0.1)), S, r0)
    assert r1.prepared == () and r1.dropped_prepared[0][0] == FIRST and "no longer" in r1.dropped_prepared[0][1]


def test_a_predicted_failure_the_plan_survives_needs_no_new_plan(R):
    S = settings(R, thr=0.7)
    st, _ = build_state(R, 10)
    r0 = RS.respond(R.world, st, S)
    used = set().union(*[c.links for c in r0.active.assignments.values()])
    safe = next(l.link_id for l in C.routing_links(R.world) if l.link_id not in used)
    r = RS.respond(R.world, add(st, OS.LinkFailureRisk(safe, 0.95)), S, r0)
    assert r.prepared[0].decision == "no_new_plan_needed" and r.prepared[0].plan is None


# ------------------------------------------------------------------------------------------------ boundaries
def test_response_builds_no_assignments_and_does_not_import_the_solver_or_the_adaptation_module():
    tree = ast.parse((STAGE4 / "response.py").read_text(encoding="utf-8"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"Candidate", "solve", "solve_robust", "shortest_path", "shortest_simple_paths", "has_path", "CpModel"}
    froms = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    mods = [(n.module or "") for n in froms] + [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    assert not any(m.endswith(("operational_state", "robust")) for m in mods)
    alloc = [a.name for n in froms if (n.module or "").endswith("allocation") for a in n.names]
    assert alloc == ["units_needed"]                                  # a unit-count helper only; never the solver


def test_adaptation_never_imports_the_workflow():
    src = (STAGE4 / "operational_state.py").read_text(encoding="utf-8")
    assert "response" not in [(n.module or "") for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom)]


def test_no_link_id_is_hardcoded_in_response(R):
    ids = {l.link_id for l in R.world.links}
    strings = {n.value for n in ast.walk(ast.parse((STAGE4 / "response.py").read_text(encoding="utf-8")))
               if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not strings & ids


def test_the_risk_threshold_is_one_labelled_provisional_constant():
    assert RS.RISK_THRESHOLD == 0.7 and RS.ResponseSettings(20, 1.0).risk_threshold == RS.RISK_THRESHOLD
    assert "PROVISIONAL" in (STAGE4 / "response.py").read_text(encoding="utf-8")


# ------------------------------------------------------------------------------------------------ gaps found by mutation checks
def test_two_failures_confirmed_at_once_after_plan_a_use_plan_b_not_ra(R, monkeypatch):
    S = settings(R)
    st, _ = build_state(R, 10)
    r0 = RS.respond(R.world, st, S)
    calls = spies(monkeypatch)
    r = RS.respond(R.world, add(st, OS.LinkFailed(FIRST), OS.LinkFailed(SECOND)), S, r0)
    assert r.decision.startswith("plan_b") and ("repair_plan_a", None) not in calls


@pytest.mark.parametrize("pick", ["part1", "part2"])
def test_the_selected_plan_follows_the_agreed_comparison(R, monkeypatch, pick):
    real = SE.compare_part2_to_part1
    monkeypatch.setattr(SE, "compare_part2_to_part1", lambda a, b: {**real(a, b), "selected": pick, "outcome": "forced"})
    st, d = build_state(R, 10, (FIRST, SECOND))
    r = RS.respond(R.world, st, settings(R))
    sc = F2.SyntheticBridgeScenario(60, 10, 20, False, (FIRST, SECOND))
    sets = sets_for(R, sc)
    c = R.d_ref / 10
    want = (P.plan_b_part2(R.world, sc, d, c, sets.optimized).plan if pick == "part2" else P.plan_b_part1(R.world, sc, d, c))
    assert r.decision == f"plan_b_{pick}" and r.active.label == want.label and r.active.assignments == want.chosen


def test_a_prepared_plan_that_no_longer_fits_is_not_activated(R):
    S = settings(R, thr=0.7)
    st, _ = build_state(R, 10, risks=((FIRST, 0.9),))
    r0 = RS.respond(R.world, st, S)
    assert r0.prepared[0].decision == "prepared"
    r1 = RS.respond(R.world, add(st, OS.LinkFailed(FIRST), OS.UnitsObserved(1)), S, r0)
    assert r1.decision != "activated_prepared" and r1.active.units_used <= 1


def test_the_network_really_drops_every_confirmed_failure_beyond_two(R):
    routing = [l.link_id for l in C.routing_links(R.world)]
    g = RS.network_from_failures(R.world, routing[:4])
    open_ids = {d["link_id"] for _, _, d in g.edges(data=True)}
    assert not open_ids & set(routing[:4]) and len(open_ids) == len(set(routing) & open_ids)


def test_hypothetical_networks_keep_the_confirmed_failures(R):
    S = settings(R, thr=0.7)
    st, _ = build_state(R, 10, (FIRST,), risks=((SECOND, 0.95),))
    r0 = RS.respond(R.world, add(build_state(R, 10)[0]), S)
    r = RS.respond(R.world, st, S, r0)
    assert r.prepared and r.prepared[0].assumed_failed == (FIRST, SECOND)


def test_a_prepared_plan_never_becomes_the_active_plan_before_confirmation(R):
    S = settings(R, thr=0.7)
    st, _ = build_state(R, 10, risks=((FIRST, 0.9),))
    r = RS.respond(R.world, st, S)
    assert r.prepared[0].decision == "prepared" and r.active.assignments != r.prepared[0].plan.assignments
    assert r.active.label == "Plan A" and r.decision == "plan_a"


def test_a_prepared_plan_is_not_activated_for_a_different_confirmed_failure(R):
    """A plan prepared for a PREDICTED failure of X may be activated only when exactly that failure is CONFIRMED. If a different
    link Y fails instead, the workflow must plan for Y (here: R-A on Y), even when the prepared plan would still happen to be valid."""
    S = settings(R, thr=0.7)
    routing = [l.link_id for l in C.routing_links(R.world)]
    st, d = build_state(R, 10)
    r0 = RS.respond(R.world, st, S)
    used = set().union(*[c.links for c in r0.active.assignments.values()])
    checked = 0
    for x in routing:
        with_risk = add(st, OS.LinkFailureRisk(x, 0.9))
        rp = RS.respond(R.world, with_risk, S, r0)
        if not rp.prepared or rp.prepared[0].decision != "prepared":
            continue
        prepared_links = set().union(*[c.links for c in rp.prepared[0].plan.assignments.values()])
        for y in routing:
            if y == x or y not in used or y in prepared_links:      # witness: Y breaks the active plan, the prepared plan avoids Y
                continue
            r2 = RS.respond(R.world, add(with_risk, OS.LinkFailed(y)), S, rp)
            ra = RP.repair_plan_a(R.world, F2.SyntheticBridgeScenario(60, 10, 20, False, (y,)), r0.active.assignments, d, R.d_ref / 10)
            assert r2.decision == "adapted_plan_a" and r2.active.assignments == ra.assignments, (x, y, r2.decision)
            checked += 1
    assert checked > 0                                              # the search found at least one witness
