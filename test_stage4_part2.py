"""Stage 4, Family 2: Plan B Part 2 (robust.py + planning.plan_b_part2) and fixed-plan stress evaluation (stress_eval.py).

SYNTHETIC DECK SCENARIO tests. They check mechanics against independent oracles and exact arithmetic; they assert no
experimental outcome (no claim that Part 2 beats Part 1). Link ids appear only in these tests as inputs.
"""
import ast
import random
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
import networkx as nx
import pytest
from floodops import geography as geo
from floodops.stage4 import (allocation as A, closure as C, family2 as F2, grid as G, planning as P, robust as RB,
                             runner as RN, stress_eval as SE)
from floodops.stage4.allocation import Candidate
from floodops.stage4.stress_library import StressLink

ROOT = Path(__file__).resolve().parents[1]
STAGE4 = ROOT / "src/floodops/stage4"
FIRST, SECOND = "bridge_2", "bridge_1"                      # test input only
CONFIGS = {"reference": (60, 10, 20), "variant1": (60, 5, 20), "variant2": (60, 10, 15)}


@pytest.fixture(scope="module")
def R():
    return RN.Runner()


def setup(R, name, failed=(FIRST, SECOND)):
    rain, units, T = CONFIGS[name]
    sc = F2.SyntheticBridgeScenario(rain, units, T, False, tuple(failed))
    d, c = R.demand(rain), R.d_ref / sc.capacity_divisor
    g = P.network_after(R.world, sc, 2)
    return sc, d, c, g, SE.closure_sets(R.world, g, sc.failed_link_ids)


# --------------------------------------------------------------------------------------------------- closure sets
@pytest.mark.parametrize("name", CONFIGS)
def test_candidates_equal_the_library_after_the_two_failures(R, name):
    sc, d, c, g, sets = setup(R, name)
    ids = [s.link_id for s in sets.candidates]
    assert len(ids) == 14 and not set(ids) & set(sc.failed_link_ids)
    assert ids == [l.link_id for l in R.world.links
                   if geo.NODES[l.a]["kind"] not in ("hospital", "shelter") and geo.NODES[l.b]["kind"] not in ("hospital", "shelter")
                   and l.link_id not in sc.failed_link_ids]
    assert sum(s.kind == "detour" for s in sets.candidates) == 2 and len(sets.existing_candidate_ids) == 12


@pytest.mark.parametrize("name", CONFIGS)
def test_isolating_closures_are_found_by_reachability_independently(R, name):
    sc, d, c, g, sets = setup(R, name)
    w, dep = R.world, R.world.resources.depot_node
    centres = [z.center_node for z in w.zones]
    indep = []
    for s in sets.candidates:                                    # rebuild the graph from scratch, no production helpers
        h = nx.Graph()
        for l in w.links:
            if (geo.NODES[l.a]["kind"] in ("hospital", "shelter") or geo.NODES[l.b]["kind"] in ("hospital", "shelter")
                    or l.link_id in sc.failed_link_ids or l.link_id == s.link_id):
                continue
            h.add_edge(l.a, l.b)
        h.add_node(dep)
        if not any(cn in h and nx.has_path(h, dep, cn) for cn in centres):
            indep.append(s.link_id)
    assert list(sets.isolating) == indep and len(indep) >= 1
    assert sets.optimized == tuple(i for i in sets.candidate_ids if i not in set(indep))
    assert len(sets.optimized) == 14 - len(indep)


def test_isolation_is_decided_by_reachability_not_link_name(R):
    # same world, a different pair of failures: the isolating set is recomputed, not looked up by name
    w = R.world
    a = SE.closure_sets(w, P.network_after(w, F2.SyntheticBridgeScenario(60, 10, 20, False, (FIRST, SECOND)), 2), (FIRST, SECOND))
    other = ("gundavali__seepz", "midc_marol__seepz")
    b = SE.closure_sets(w, P.network_after(w, F2.SyntheticBridgeScenario(60, 10, 20, False, other), 2), other)
    assert a.candidate_ids != b.candidate_ids
    assert set(b.isolating) <= set(b.candidate_ids)


def test_closure_set_refuses_a_candidate_that_is_not_an_open_edge(R):
    sc, d, c, g, sets = setup(R, "reference")
    h = g.copy()
    u, v = next((u, v) for u, v, dd in h.edges(data=True) if dd["link_id"] == sets.candidate_ids[0])
    h.remove_edge(u, v)
    with pytest.raises(ValueError):
        SE.closure_sets(R.world, h, sc.failed_link_ids)


# ---------------------------------------------------------------------------------------------- module boundaries
def _imports(path):
    tree = ast.parse(path.read_text())
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            out.add((n.module or "") + "." + ",".join(a.name for a in n.names))
        elif isinstance(n, ast.Import):
            out.update(a.name for a in n.names)
    return out


def test_stress_eval_imports_no_optimizer():
    txt = " ".join(_imports(STAGE4 / "stress_eval.py"))
    for banned in ("allocation", "robust", "planning", "runner", "ortools", "repair", "sequence_checks"):
        assert banned not in txt, banned


def test_robust_imports_no_stress_or_planning_modules():
    txt = " ".join(_imports(STAGE4 / "robust.py"))
    for banned in ("stress_eval", "planning", "runner", "stress_library", "closure", "family2"):
        assert banned not in txt, banned


@pytest.mark.parametrize("module", ["robust.py", "stress_eval.py", "planning.py"])
def test_no_link_id_or_node_id_is_hardcoded_in_the_new_modules(R, module):
    tree = ast.parse((STAGE4 / module).read_text())
    strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    ids = {l.link_id for l in R.world.links} | set(geo.NODES)
    assert not strings & ids


def test_cents_helper_matches_the_optimizers_exactly():
    for x in [0, 0.004, 0.005, 0.015, 1.005, 12.345, 59.07, 202.22, 1e3 + 0.125, 3.14159]:
        assert SE.cents(x) == A._cents(x)


# ------------------------------------------------------------------------------ evaluator vs an independent oracle
def _random_plans(R, g, sc, d, rnd, n=12):
    cands = P.candidate_routes(R.world, g, R.world.resources.depot_node, sc.service_time_min)
    elig = {z: v for z, v in cands.items() if isinstance(v, list)}
    plans = []
    for _ in range(n):
        plans.append({z: rnd.choice(v) for z, v in elig.items() if rnd.random() < 0.7})
    return plans


@pytest.mark.parametrize("name", CONFIGS)
def test_evaluator_matches_an_independent_link_set_oracle(R, name):
    sc, d, c, g, sets = setup(R, name)
    rnd = random.Random(11)
    for chosen in _random_plans(R, g, sc, d, rnd):
        ev = SE.evaluate_plan(chosen, d, sets)
        D = round(sum(d.values()) * 100)
        for lk in sets.candidate_ids:                                      # independent: walk the route node pairs
            surv = 0
            for z, cand in chosen.items():
                pairs = {frozenset(p) for p in zip(cand.route, cand.route[1:])}
                lk_nodes = next(frozenset((l.a, l.b)) for l in R.world.links if l.link_id == lk)
                if lk_nodes not in pairs:
                    surv += round(d[z] * 100)
            assert ev.coverage_cents[lk] == surv
        assert ev.baseline_cents == sum(round(d[z] * 100) for z in chosen) and ev.total_demand_cents == D
        vals = [ev.coverage_cents[l] for l in sets.optimized]
        assert ev.worst_case_cents == min(vals) and ev.optimized_sum_cents == sum(vals)
        assert ev.metric_b_all == Fraction(sum(ev.coverage_cents.values()), 14 * D)
        assert ev.optimized_mean == Fraction(sum(vals), 13 * D)


@pytest.mark.parametrize("name", CONFIGS)
def test_isolating_closures_give_zero_coverage_for_every_valid_plan(R, name):
    sc, d, c, g, sets = setup(R, name)
    for chosen in _random_plans(R, g, sc, d, random.Random(5)):
        ev = SE.evaluate_plan(chosen, d, sets)
        assert all(v == 0 for v in ev.catastrophic_cases.values()) and set(ev.catastrophic_cases) == set(sets.isolating)
        assert ev.as_dict()["catastrophic_depot_isolation_cases"][sets.isolating[0]]["kind"] == SE.CATASTROPHIC


def test_a_plan_that_avoids_a_closure_keeps_its_baseline_under_it(R):
    sc, d, c, g, sets = setup(R, "reference")
    out = P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    ev = SE.evaluate_plan(out.plan.chosen, d, sets)
    used = set().union(*[cd.links for cd in out.plan.chosen.values()])
    for lk in sets.candidate_ids:
        if lk not in used:
            assert ev.coverage_cents[lk] == ev.baseline_cents


def test_evaluation_never_re_solves(R, monkeypatch):
    sc, d, c, g, sets = setup(R, "reference")
    out = P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    def boom(*a, **k):
        raise AssertionError("a solver or route generator was called during fixed-plan evaluation")
    monkeypatch.setattr(P, "solve", boom); monkeypatch.setattr(RB, "solve_robust", boom)
    monkeypatch.setattr(P, "candidate_routes", boom); monkeypatch.setattr(A, "solve", boom)
    e1 = SE.evaluate_plan(out.part1.chosen, d, sets)
    e2 = SE.evaluate_plan(out.plan.chosen, d, sets)
    SE.compare_part2_to_part1(e1, e2)


# ----------------------------------------------------------------------------- solver vs brute force: the real configs
@pytest.mark.parametrize("name", CONFIGS)
def test_solver_equals_the_brute_force_oracle_on_the_configs(R, name):
    sc, d, c, g, sets = setup(R, name)
    out = P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    assert out.status == "solved_optimal"
    cands = {z: v for z, v in P.candidate_routes(R.world, g, R.world.resources.depot_node, sc.service_time_min).items() if isinstance(v, list)}
    key, best = RB.brute_force_robust(cands, d, c, sc.units, sets.optimized, out.min_cents)
    assert out.plan.chosen == best                                            # the SAME plan, not only the same key
    assert RB.robust_key(out.plan.chosen, cands, d, c, sets.optimized) == key


# ---------------------------------------------------------------------------- solver vs brute force: random instances
def _instance(rnd):
    zones = [f"z{i}" for i in range(rnd.randint(2, 4))]
    links = ["l1", "l2", "l3", "l4", "l5"]
    cands = {}
    for z in zones:
        cs = []
        for j in range(rnd.randint(1, 3)):
            ls = frozenset(rnd.sample(links, rnd.randint(1, 3)))
            cs.append(Candidate(z, ("dep", f"{z}_{rnd.choice('abc')}{j}", z), ls, round(rnd.uniform(1, 20), 2)))
        cands[z] = cs
    demand = {z: round(rnd.uniform(5, 60), 2) for z in zones}
    c = round(rnd.uniform(8, 40), 2)
    closures = tuple(rnd.sample(links, rnd.randint(1, 4)))
    units = rnd.randint(1, 6)
    total = sum(A._cents(v) for v in demand.values())
    return cands, demand, c, units, closures, rnd.choice([0, 0, rnd.randint(0, total)])


def test_solver_equals_the_brute_force_oracle_on_random_instances():
    rnd = random.Random(2026)
    feasible = infeasible = 0
    for _ in range(120):
        cands, demand, c, units, closures, floor = _instance(rnd)
        key, best = RB.brute_force_robust(cands, demand, c, units, closures, floor)
        st, chosen, stages = RB.solve_robust(cands, demand, c, units, closures, floor)
        if best is None:
            assert st == "solver_failure" and chosen == {}
            infeasible += 1
            continue
        assert st == "solved_optimal"
        assert chosen == best, (cands, demand, c, units, closures, floor)
        assert RB.robust_key(chosen, cands, demand, c, closures) == key
        feasible += 1
    assert feasible > 60 and infeasible >= 1


def test_exact_ties_follow_the_final_tie_break():
    # two zones, identical demand/cost, one unit: only the tie-break decides. Zone "a" sorts first, and an unserved zone sorts
    # after any route, so "a" is served. Within a zone, the lexicographically smallest route wins.
    mk = lambda z, tag: Candidate(z, ("dep", tag, z), frozenset({"l1"}), 5.0)
    cands = {"a": [mk("a", "m2"), mk("a", "m1")], "b": [mk("b", "m1")]}
    demand = {"a": 10.0, "b": 10.0}
    st, chosen, _ = RB.solve_robust(cands, demand, 10.0, 1, ("l2",), 0)
    assert st == "solved_optimal" and set(chosen) == {"a"} and chosen["a"].route == ("dep", "m1", "a")
    key, best = RB.brute_force_robust(cands, demand, 10.0, 1, ("l2",), 0)
    assert best == chosen


def test_tie_break_is_not_the_reverse_of_the_oracle_key():
    cands = {"a": [Candidate("a", ("dep", "x", "a"), frozenset({"l1"}), 5.0)], "b": [Candidate("b", ("dep", "x", "b"), frozenset({"l1"}), 5.0)]}
    demand = {"a": 10.0, "b": 10.0}
    k_a = RB.robust_key({"a": cands["a"][0]}, cands, demand, 10.0, ("l2",))
    k_b = RB.robust_key({"b": cands["b"][0]}, cands, demand, 10.0, ("l2",))
    assert k_a > k_b                                      # serving the earlier zone id scores higher


def test_solver_refuses_an_empty_closure_list():
    with pytest.raises(ValueError):
        RB.solve_robust({"a": [Candidate("a", ("d", "a"), frozenset(), 1.0)]}, {"a": 1.0}, 1.0, 1, (), 0)


# ------------------------------------------------------------------------------------------ properties on the configs
@pytest.mark.parametrize("name", CONFIGS)
def test_part2_properties(R, name):
    sc, d, c, g, sets = setup(R, name)
    out = P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    again = P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    assert out.plan.chosen == again.plan.chosen and out.objective == again.objective          # deterministic
    p1 = out.part1
    e1, e2 = SE.evaluate_plan(p1.chosen, d, sets), SE.evaluate_plan(out.plan.chosen, d, sets)
    assert e2.worst_case_cents >= e1.worst_case_cents                                          # Part 1 is feasible for Part 2
    assert (e1.A - e2.A) * 100 <= Fraction(str(G.LOSS_LIMIT_PP))                              # baseline within the 2 pp cap
    assert out.plan.units_used <= sc.units and out.plan.units_used + out.plan.idle_units == sc.units
    assert out.min_cents <= e2.baseline_cents
    for z, cand in out.plan.chosen.items():                                                    # every route valid on the 2-failure network
        assert all(g.has_edge(u, v) for u, v in zip(cand.route, cand.route[1:])) and cand.minutes <= sc.service_time_min + 1e-9


@pytest.mark.parametrize("name", CONFIGS)
def test_reported_objective_equals_the_fixed_plan_evaluation(R, name):
    sc, d, c, g, sets = setup(R, name)
    out = P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    ev = SE.evaluate_plan(out.plan.chosen, d, sets)
    assert out.objective["worst_case_cents"] == ev.worst_case_cents
    assert out.objective["optimized_sum_cents"] == ev.optimized_sum_cents
    assert out.objective["baseline_cents"] == ev.baseline_cents
    assert out.objective["units_used"] == out.plan.units_used
    assert out.objective["minutes_x100"] == sum(round(cd.minutes * 100) for cd in out.plan.chosen.values())


def test_the_baseline_floor_is_exact_and_uses_all_units(R):
    sc, d, c, g, sets = setup(R, "reference")
    out = P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    D = round(sum(d.values()) * 100)
    a1 = sum(round(d[z] * 100) for z in out.part1.chosen)
    assert out.min_cents * 100 >= a1 * 100 - 2 * D and (out.min_cents - 1) * 100 < a1 * 100 - 2 * D     # the smallest integer satisfying it


def test_part2_uses_candidates_beyond_the_single_shortest_route(R, monkeypatch):
    sc, d, c, g, sets = setup(R, "reference")
    seen = {}
    real = RB.solve_robust
    def spy(cands, *a, **k):
        seen["max_routes"] = max(len(v) for v in cands.values())
        return real(cands, *a, **k)
    monkeypatch.setattr(RB, "solve_robust", spy)
    P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    assert seen["max_routes"] > 1                                                   # Part 2 chooses among alternatives (Part 1 does not)


# ------------------------------------------------------------------------------------------------------ edge cases
def test_empty_closure_set_is_undefined_not_zero(R):
    sc, d, c, g, sets = setup(R, "reference")
    out = P.plan_b_part2(R.world, sc, d, c, ())
    assert out.status == "undefined" and out.plan is None and "not 0" in out.reason and out.part1.solved


def test_run_level_no_access_gives_not_run(R):
    dep_link = next(l.link_id for l in R.world.links if R.world.resources.depot_node in (l.a, l.b) and l.kind == "existing"
                    and geo.NODES[l.a]["kind"] not in ("hospital", "shelter") and geo.NODES[l.b]["kind"] not in ("hospital", "shelter"))
    sc = F2.SyntheticBridgeScenario(60, 10, 20, False, (dep_link, FIRST))
    d, c = R.demand(60), R.d_ref / sc.capacity_divisor
    out = P.plan_b_part2(R.world, sc, d, c, (SECOND,))
    assert out.part1.status == "no_access" and out.status == "not_run" and out.plan is None


def test_part1_solver_failure_gives_not_run(R, monkeypatch):
    sc, d, c, g, sets = setup(R, "reference")
    monkeypatch.setattr(P, "solve", lambda *a, **k: ("solver_failure", {}))
    out = P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    assert out.part1.status == "solver_failure" and out.status == "not_run" and out.plan is None


def test_robust_solver_failure_is_reported_not_scored(R, monkeypatch):
    sc, d, c, g, sets = setup(R, "reference")
    monkeypatch.setattr(RB, "solve_robust", lambda *a, **k: ("solver_failure", {}, {}))
    out = P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    assert out.status == "solver_failure" and out.plan is None and out.part1.solved


def test_input_validation(R):
    sc, d, c, g, sets = setup(R, "reference")
    with pytest.raises(ValueError):
        P.plan_b_part2(R.world, G.main_grid()[0], d, c, sets.optimized)                        # Family 1 scenario refused
    with pytest.raises(ValueError):
        P.plan_b_part2(R.world, replace(sc, failed_link_ids=(FIRST,)), d, c, sets.optimized)    # needs two failures
    with pytest.raises(ValueError):
        P.plan_b_part2(R.world, sc, d, c, sets.optimized + (FIRST,))                           # a failed link is not a closure candidate
    with pytest.raises(ValueError):
        P.plan_b_part2(R.world, sc, d, c, (sets.optimized[0], sets.optimized[0]))              # duplicates
    spur = next(l.link_id for l in R.world.links
                if geo.NODES[l.a]["kind"] in ("hospital", "shelter") or geo.NODES[l.b]["kind"] in ("hospital", "shelter"))
    with pytest.raises(ValueError):
        P.plan_b_part2(R.world, sc, d, c, (spur,))                                              # not a routing link


def test_part1_is_unchanged_by_part2(R):
    sc, d, c, g, sets = setup(R, "reference")
    before = P.plan_b_part1(R.world, sc, d, c)
    out = P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    assert out.part1 == before


# ------------------------------------------------------------------------ comparison arithmetic: exact boundaries
def _mk_eval(baseline, cov, D, existing=None):
    ids = tuple(cov)
    sets = ClosureSetsT(tuple(StressLink(i, "existing", 1.0, "r", "") for i in ids), (), ids)
    n = len(ids)
    return SE.PlanEvaluation(baseline, D, dict(cov), sets, min(cov.values()), tuple(i for i in ids if cov[i] == min(cov.values())),
                             sum(cov.values()), Fraction(sum(cov.values()), n * D), Fraction(sum(cov.values()), n * D),
                             Fraction(sum(cov.values()), n * D), min(cov.values()), Fraction(sum(cov.values()), n * D))


ClosureSetsT = SE.ClosureSets
D0 = 10000                                                                     # 100.00 demand units


def test_delta_a_of_exactly_two_points_is_eligible_and_just_beyond_is_not():
    p1 = _mk_eval(5000, {"x": 1000, "y": 1000}, D0)
    ok = SE.compare_part2_to_part1(p1, _mk_eval(4800, {"x": 3000, "y": 3000}, D0))          # delta A = -2.00 pp exactly
    bad = SE.compare_part2_to_part1(p1, _mk_eval(4799, {"x": 3000, "y": 3000}, D0))         # -2.01 pp
    assert ok["part2_eligible"] and ok["selected"] == "part2" and ok["exact"]["delta_A_pp"] == "-2"
    assert not bad["part2_eligible"] and bad["selected"] == "part1"


def test_delta_b_of_exactly_half_a_point_is_not_selected_and_just_above_is():
    p1 = _mk_eval(5000, {"x": 1000, "y": 1000}, D0)                                          # B_all = 0.1
    half = SE.compare_part2_to_part1(p1, _mk_eval(5000, {"x": 1050, "y": 1050}, D0))         # +100 cents over N=2 => exactly 0.5 pp
    above = SE.compare_part2_to_part1(p1, _mk_eval(5000, {"x": 1051, "y": 1050}, D0))        # 0.505 pp
    assert half["exact"]["delta_B_all_pp"] == "1/2" and half["selected"] == "part1"
    assert above["selected"] == "part2" and above["delta_B_all_pp"] > 0.5


def test_delta_on_the_all_candidate_scale_is_the_optimized_scale_times_m_over_n(R):
    sc, d, c, g, sets = setup(R, "reference")
    cands = {z: v for z, v in P.candidate_routes(R.world, g, R.world.resources.depot_node, sc.service_time_min).items() if isinstance(v, list)}
    rnd = random.Random(3)
    plans = [{z: rnd.choice(v) for z, v in cands.items() if rnd.random() < 0.7} for _ in range(8)]
    N, M = len(sets.candidates), len(sets.optimized)
    assert (N, M) == (14, 13) and len(sets.isolating) == 1
    for a in plans:
        for b in plans:
            ea, eb = SE.evaluate_plan(a, d, sets), SE.evaluate_plan(b, d, sets)
            assert eb.metric_b_all - ea.metric_b_all == (eb.optimized_mean - ea.optimized_mean) * Fraction(M, N)


def test_comparison_reports_both_scales_worst_case_and_catastrophic_cases(R):
    sc, d, c, g, sets = setup(R, "reference")
    out = P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    cmp = SE.compare_part2_to_part1(SE.evaluate_plan(out.part1.chosen, d, sets), SE.evaluate_plan(out.plan.chosen, d, sets))
    for k in ("delta_A_pp", "delta_B_all_pp", "delta_B_optimized_set_pp", "delta_worst_case_pp", "A1", "A2", "B_all_1", "B_all_2",
              "worst_case_1", "worst_case_2", "catastrophic_cases_1", "catastrophic_cases_2", "reason", "selection_scale"):
        assert k in cmp
    assert cmp["label"] == "SYNTHETIC DECK SCENARIO" and cmp["catastrophic_depot_isolation_links"] == list(sets.isolating)
    assert "all-candidate" in cmp["selection_scale"]


def test_comparison_requires_the_same_situation(R):
    sc, d, c, g, sets = setup(R, "reference")
    a = SE.evaluate_plan({}, d, sets)
    kept = sets.candidates[:-1]
    sets2 = SE.ClosureSets(kept, tuple(i for i in sets.isolating if i in {s.link_id for s in kept}),
                           tuple(i for i in sets.optimized if i in {s.link_id for s in kept}))
    with pytest.raises(ValueError):
        SE.compare_part2_to_part1(a, SE.evaluate_plan({}, d, sets2))


def test_a_malformed_closure_set_is_refused(R):
    sc, d, c, g, sets = setup(R, "reference")
    with pytest.raises(ValueError):                                         # optimized names a link that is not a candidate
        SE.ClosureSets(sets.candidates[:-1], sets.isolating, sets.optimized)
    with pytest.raises(ValueError):                                         # isolating link also listed as optimized
        SE.ClosureSets(sets.candidates, sets.isolating, sets.candidate_ids)
    with pytest.raises(ValueError):                                         # a candidate is in neither set
        SE.ClosureSets(sets.candidates, sets.isolating, sets.optimized[:-1])


def test_zero_stress_candidates_means_undefined_not_zero():
    empty = SE.ClosureSets((), (), ())
    ev = SE.evaluate_plan({}, {"a": 1.0}, empty)
    assert ev.metric_b_all is None and ev.worst_case_cents is None
    cmp = SE.compare_part2_to_part1(ev, ev)
    assert cmp["selected"] is None and "undefined" in cmp["reason"]


def test_family1_and_legacy_fixture_are_not_touched():
    for m in ("robust.py", "stress_eval.py"):
        txt = " ".join(_imports(STAGE4 / m))
        assert "optimization" not in txt and "demo" not in txt and "roadgraph" not in txt
    assert not hasattr(G, "plan_b_part2")


# ------------------------------------------- the two scales differ when a closure isolates the depot (N=3, M=2 here)
def _mk_eval_iso(baseline, cov, D, iso):
    ids = tuple(cov)
    opt = tuple(i for i in ids if i != iso)
    sets = SE.ClosureSets(tuple(StressLink(i, "existing", 1.0, "r", "") for i in ids), (iso,), opt)
    n, m, tot, osum = len(ids), len(opt), sum(cov.values()), sum(cov[i] for i in opt)
    worst = min(cov[i] for i in opt)
    return SE.PlanEvaluation(baseline, D, dict(cov), sets, worst, tuple(i for i in opt if cov[i] == worst), osum,
                             Fraction(osum, m * D), Fraction(tot, n * D), Fraction(tot, n * D), worst, Fraction(osum, m * D))


def test_threshold_is_applied_on_the_all_candidate_scale_not_the_optimized_scale():
    D = 10000
    p1 = _mk_eval_iso(5000, {"a": 1000, "b": 1000, "iso": 0}, D, "iso")
    # summed coverage gain of 150 cents: exactly 0.5 pp over all 3 candidates, but 0.75 pp over the 2 optimized closures
    p2 = _mk_eval_iso(5000, {"a": 1075, "b": 1075, "iso": 0}, D, "iso")
    r = SE.compare_part2_to_part1(p1, p2)
    assert r["exact"]["delta_B_all_pp"] == "1/2" and r["exact"]["delta_B_optimized_set_pp"] == "3/4"
    assert r["selected"] == "part1"                                      # not strictly above 0.5 pp on the selection scale
    r2 = SE.compare_part2_to_part1(p1, _mk_eval_iso(5000, {"a": 1076, "b": 1075, "iso": 0}, D, "iso"))     # +151 cents
    assert r2["selected"] == "part2" and r2["delta_B_all_pp"] > 0.5
    assert r2["delta_B_all_pp"] < r2["delta_B_optimized_set_pp"]          # the scales really differ: 13/14-style shrinkage


def test_a_gain_of_exactly_half_a_point_on_the_optimized_scale_is_not_enough_on_the_all_candidate_scale():
    D = 10000
    p1 = _mk_eval_iso(5000, {"a": 1000, "b": 1000, "iso": 0}, D, "iso")
    p2 = _mk_eval_iso(5000, {"a": 1050, "b": 1050, "iso": 0}, D, "iso")           # +100 cents
    r = SE.compare_part2_to_part1(p1, p2)
    assert r["exact"]["delta_B_optimized_set_pp"] == "1/2" and r["selected"] == "part1" and r["delta_B_all_pp"] < 0.5


# ------------------------------------------------------------------ comparability: ids, not just counts (ported from v2)
def _eval_pair_over(sets1, sets2, demand=None):
    d = demand or {"a": 10.0}
    return SE.evaluate_plan({}, d, sets1), SE.evaluate_plan({}, d, sets2)


def _sets(cands, iso=(), opt=None):
    links = tuple(StressLink(i, "existing", 1.0, "r", "") for i in cands)
    return SE.ClosureSets(links, tuple(iso), tuple(opt if opt is not None else [i for i in cands if i not in set(iso)]))


def test_compare_refuses_same_sized_but_different_candidate_ids():
    e1, e2 = _eval_pair_over(_sets(["l1", "l2", "l3"], iso=["l1"]), _sets(["l1", "l2", "l9"], iso=["l1"]))
    assert len(e1.sets.candidates) == len(e2.sets.candidates) == 3          # same size, so a count check would pass
    with pytest.raises(ValueError, match="candidate closure ids") as e:
        SE.compare_part2_to_part1(e1, e2)
    assert "l3" in str(e.value) and "l9" in str(e.value)                    # names the ids that differ, per side


def test_compare_refuses_the_same_candidates_with_a_different_optimized_set():
    e1, e2 = _eval_pair_over(_sets(["l1", "l2", "l3"], iso=["l1"]), _sets(["l1", "l2", "l3"], iso=["l2"]))
    assert e1.sets.candidate_ids == e2.sets.candidate_ids and len(e1.sets.optimized) == len(e2.sets.optimized)
    with pytest.raises(ValueError, match="optimized closure ids") as e:
        SE.compare_part2_to_part1(e1, e2)
    assert "l2" in str(e.value) and "l1" in str(e.value)


@pytest.mark.parametrize("name", CONFIGS)
def test_a_real_pair_is_refused_if_one_side_used_a_different_optimized_set(R, name):
    sc, d, c, g, sets = setup(R, name)
    out = P.plan_b_part2(R.world, sc, d, c, sets.optimized)
    e1 = SE.evaluate_plan(out.part1.chosen, d, sets)
    moved = sets.optimized[0]                                               # treat one optimized closure as isolating on one side only
    other = SE.ClosureSets(sets.candidates, tuple(sets.isolating) + (moved,), tuple(l for l in sets.optimized if l != moved))
    with pytest.raises(ValueError, match="optimized closure ids"):
        SE.compare_part2_to_part1(e1, SE.evaluate_plan(out.plan.chosen, d, other))
    assert SE.compare_part2_to_part1(e1, SE.evaluate_plan(out.plan.chosen, d, sets))["selected"] in ("part1", "part2")


def test_id_comparison_is_order_sensitive_by_decision():
    """Decision 2026-12-09: ids are compared as ordered tuples in world.links order. The same ids in a different order are
    refused (not silently accepted), with a reason that says it is the order. A pair built the normal way always matches."""
    base = _sets(["l1", "l2", "l3", "l4"], iso=["l1"])
    rev = SE.ClosureSets(tuple(reversed(base.candidates)), base.isolating, tuple(reversed(base.optimized)))
    assert set(rev.candidate_ids) == set(base.candidate_ids) and rev.candidate_ids != base.candidate_ids
    e1, e2 = _eval_pair_over(base, rev)
    with pytest.raises(ValueError, match="same order"):
        SE.compare_part2_to_part1(e1, e2)
    same1, same2 = _eval_pair_over(base, _sets(["l1", "l2", "l3", "l4"], iso=["l1"]))
    assert SE.compare_part2_to_part1(same1, same2)["selected"] in ("part1", "part2")      # same ids, same order: comparable
    # only the optimized order differs: refused too, and the reason names the optimized ids
    swapped = SE.ClosureSets(base.candidates, base.isolating, tuple(reversed(base.optimized)))
    with pytest.raises(ValueError, match="optimized closure ids"):
        SE.compare_part2_to_part1(*_eval_pair_over(base, swapped))


def test_compare_refuses_a_different_demand_total():
    s = _sets(["l1", "l2"], iso=["l1"])
    with pytest.raises(ValueError, match="demand"):
        SE.compare_part2_to_part1(SE.evaluate_plan({}, {"a": 10.0}, s), SE.evaluate_plan({}, {"a": 11.0}, s))


# ------------------------------------------------------------- the floor must change the answer (tightened, ported from v2)
def test_dropping_the_baseline_floor_changes_the_answer():
    """One unit only (each zone needs 1). Zone a (9) routes through l1: under l1 it is lost, so serving a gives worst case 0.
    Zone b (1) avoids every optimized closure: worst case 100 but baseline only 100. Without a floor max-min serves b; a floor of
    900 cents makes b infeasible, so a must be served. The test pins both answers, so a solver that ignored the floor fails."""
    a = Candidate("a", ("dep", "a_x", "a"), frozenset({"l1"}), 1.0)
    b = Candidate("b", ("dep", "b_x", "b"), frozenset({"l9"}), 1.0)
    cands, dem, closures = {"a": [a], "b": [b]}, {"a": 9.0, "b": 1.0}, ("l1", "l2")
    st1, with_floor, s1 = RB.solve_robust(cands, dem, 9.0, 1, closures, 900)
    st0, no_floor, s0 = RB.solve_robust(cands, dem, 9.0, 1, closures, 0)
    assert st1 == st0 == "solved_optimal"
    assert set(with_floor) == {"a"} and s1["worst_case_cents"] == 0 and s1["baseline_cents"] == 900
    assert set(no_floor) == {"b"} and s0["worst_case_cents"] == 100 and s0["baseline_cents"] == 100
    for floor, got in ((900, with_floor), (0, no_floor)):                   # and the independent oracle agrees
        assert RB.brute_force_robust(cands, dem, 9.0, 1, closures, floor)[1] == got
