"""Stage 4 Family 2: tests for Plan B Part 2 (robust.py, stress_eval.py, planning.plan_b_part2). SYNTHETIC DECK SCENARIO.

No experimental outcome is asserted: the three configs are checked against an independent brute-force oracle and an
independent link-set evaluator, never against hand-picked expected plans."""
import ast
import random
from fractions import Fraction
from pathlib import Path
import pytest
from floodops.stage4 import (allocation as A, family2 as F2, grid as G, planning as P, robust as RB, runner as RN,
                             stress_eval as SE, stress_library as SL)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "floodops" / "stage4"
FIRST, SECOND = "bridge_2", "bridge_1"                     # test input only
CONFIGS = {"reference": (60, 10, 20), "variant1": (60, 5, 20), "variant2": (60, 10, 15)}


@pytest.fixture(scope="module")
def R():
    return RN.Runner()


def fam2(rain=60, units=10, T=20, failed=(FIRST, SECOND)):
    return F2.SyntheticBridgeScenario(rain, units, T, False, tuple(failed))


def setup(R, name):
    rain, u, T = CONFIGS[name]
    sc = fam2(rain, u, T)
    d, c = R.demand(rain), R.d_ref / sc.capacity_divisor
    g2 = P.network_after(R.world, sc, 2)
    sets = SE.closure_sets(R.world, g2, sc.failed_link_ids)
    return sc, d, c, g2, sets


def elig(R, g2, T):
    return {z: v for z, v in P.candidate_routes(R.world, g2, R.world.resources.depot_node, T).items() if isinstance(v, list)}


# ------------------------------------------------------------------------------------------------ closure sets
@pytest.mark.parametrize("name", CONFIGS)
def test_candidate_set_is_the_library_minus_the_two_failures(R, name):
    sc, d, c, g2, sets = setup(R, name)
    lib = [s.link_id for s in SL.stress_library(R.world, sc.failed_link_ids)]
    assert list(sets["candidates"]) == lib and not set(sc.failed_link_ids) & set(lib)
    assert len(lib) == len(SL.stress_library(R.world)) - 2


@pytest.mark.parametrize("name", CONFIGS)
def test_isolating_closures_found_by_reachability_and_optimized_set_is_the_rest(R, name):
    sc, d, c, g2, sets = setup(R, name)
    dep = R.world.resources.depot_node
    centres = [z.center_node for z in R.world.zones]
    import networkx as nx
    for lid in sets["candidates"]:
        g = g2.copy()
        g.remove_edges_from([(u, v) for u, v, e in g2.edges(data=True) if e["link_id"] == lid])
        reach = any(ctr in g and nx.has_path(g, dep, ctr) for ctr in centres)
        assert (lid in sets["isolating"]) == (not reach)
    assert set(sets["optimized"]) == set(sets["candidates"]) - set(sets["isolating"])
    assert len(sets["optimized"]) + len(sets["isolating"]) == len(sets["candidates"])
    assert sets["isolating"]                               # on this world the depot link isolates (observation, reported)


def test_closure_set_code_hardcodes_no_link_id(R):
    ids = {l.link_id for l in R.world.links}
    for f in ("stress_eval.py", "robust.py"):
        consts = {n.value for n in ast.walk(ast.parse((SRC / f).read_text())) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        assert not consts & ids, f
    consts = {n.value for n in ast.walk(ast.parse((SRC / "planning.py").read_text())) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not consts & ids


# -------------------------------------------------------------------------------------------- fixed-plan evaluator
@pytest.mark.parametrize("name", CONFIGS)
def test_evaluator_matches_an_independent_link_set_oracle(R, name):
    sc, d, c, g2, sets = setup(R, name)
    p1 = P.plan_b_part1(R.world, sc, d, c)
    ev = SE.evaluate_fixed_plan(p1.chosen, d, sets)
    for lid in sets["candidates"]:
        surv = [z for z, cd in p1.chosen.items() if lid not in cd.links]
        assert ev["coverage_cents"][lid] == sum(round(d[z] * 100) for z in surv)
    assert ev["baseline_cents"] == sum(round(d[z] * 100) for z in p1.chosen)
    assert ev["D_cents"] == round(sum(d.values()) * 100)
    assert ev["worst_cents"] == min(ev["coverage_cents"][l] for l in sets["optimized"])
    assert set(ev["worst_links"]) == {l for l in sets["optimized"] if ev["coverage_cents"][l] == ev["worst_cents"]}


@pytest.mark.parametrize("name", CONFIGS)
def test_isolating_closures_zero_out_any_plan_that_needs_the_depot_link(R, name):
    sc, d, c, g2, sets = setup(R, name)
    p1 = P.plan_b_part1(R.world, sc, d, c)
    ev = SE.evaluate_fixed_plan(p1.chosen, d, sets)
    assert ev["catastrophic_count"] == len(sets["isolating"]) and ev["catastrophic_links"] == sets["isolating"]
    for lid in sets["isolating"]:
        # every route starts at the depot, so a closure that isolates the depot lies on every served route
        assert all(lid in cd.links for cd in p1.chosen.values())
        assert ev["coverage_cents"][lid] == 0


def test_plan_avoiding_every_closure_has_coverage_equal_to_baseline():
    cd = A.Candidate("z", ("a", "b"), frozenset({"L0"}), 1.0)
    sets = dict(candidates=("L1", "L2"), isolating=(), optimized=("L1", "L2"))
    ev = SE.evaluate_fixed_plan({"z": cd}, {"z": 10.0}, sets)
    assert ev["worst_cents"] == ev["baseline_cents"] == 1000 and ev["sum_all_cents"] == 2000


def test_empty_optimized_set_is_undefined_not_zero():
    cd = A.Candidate("z", ("a", "b"), frozenset({"L0"}), 1.0)
    sets = dict(candidates=("L0",), isolating=("L0",), optimized=())
    ev = SE.evaluate_fixed_plan({"z": cd}, {"z": 10.0}, sets)
    assert ev["worst_cents"] is None and SE.fractions(ev)["worst"] is None and SE.fractions(ev)["mean_opt"] is None
    assert SE.fractions(ev)["mean_all"] == 0
    assert RB.solve_robust({"z": [cd]}, {"z": 10.0}, 10.0, 5, (), 0)[0] == "undefined"


def test_stress_eval_imports_no_optimizer():
    tree = ast.parse((SRC / "stress_eval.py").read_text())
    mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
           {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not {m for m in mods if m and any(t in m for t in ("allocation", "robust", "planning", "ortools", "runner", "repair"))}
    assert "from . import" in (SRC / "stress_eval.py").read_text()
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module is None for a in n.names}
    assert not imported & {"allocation", "robust", "planning", "runner", "repair"}


# --------------------------------------------------------------------------------------------------- the solver
@pytest.mark.parametrize("name", CONFIGS)
def test_solver_equals_the_brute_force_oracle_including_the_tie_break(R, name):
    sc, d, c, g2, sets = setup(R, name)
    r = P.plan_b_part2(R.world, sc, d, c, sets["optimized"])
    cands = elig(R, g2, sc.service_time_min)
    best = RB.brute_force_robust(cands, d, c, sc.units, sets["optimized"], r.min_cents)
    assert r.plan.status == "solved_optimal"
    assert RB._key(r.plan.chosen, cands, d, c, sets["optimized"]) == best[0]
    assert {z: cd.route for z, cd in r.plan.chosen.items()} == {z: cd.route for z, cd in best[1].items()}


def _random_instance(rng):
    zones = [f"z{i}" for i in range(rng.randint(2, 4))]
    links = [f"L{i}" for i in range(rng.randint(3, 6))]
    cands, demand = {}, {}
    for z in zones:
        demand[z] = round(rng.uniform(1, 9), 2)
        cands[z] = [A.Candidate(z, tuple(f"n{rng.random():.6f}" for _ in range(2)),
                                frozenset(rng.sample(links, rng.randint(1, 3))), round(rng.uniform(1, 20), 2))
                    for _ in range(rng.randint(1, 3))]
    opt = tuple(rng.sample(links, rng.randint(1, len(links))))
    return cands, demand, opt


def test_solver_equals_the_oracle_on_random_small_instances_including_ties():
    rng = random.Random(7)
    n_tie_cases = 0
    for _ in range(60):
        cands, demand, opt = _random_instance(rng)
        if rng.random() < 0.4:                                     # force exact ties: identical minutes and link sets
            for z in cands:
                cands[z] = [A.Candidate(z, cd.route, cands[z][0].links, cands[z][0].minutes) for cd in cands[z]]
                n_tie_cases += 1
        c, units = 3.0, rng.randint(1, 6)
        mc = rng.choice([0, 0, 200])
        best = RB.brute_force_robust(cands, demand, c, units, opt, mc)
        st, chosen, obj = RB.solve_robust(cands, demand, c, units, opt, mc)
        if best is None:
            assert st == "solver_failure"
            continue
        assert st == "solved_optimal"
        assert RB._key(chosen, cands, demand, c, opt) == best[0]
        assert {z: cd.route for z, cd in chosen.items()} == {z: cd.route for z, cd in best[1].items()}
    assert n_tie_cases > 0


def test_tie_break_prefers_the_lexicographically_smallest_route_and_unserved_sorts_last():
    # two identical-value, identical-time, identical-links routes: the smaller route tuple must win, and a tie between
    # serving and not serving cannot arise because serving adds baseline A
    lo, hi = A.Candidate("z", ("a", "b"), frozenset({"L"}), 5.0), A.Candidate("z", ("a", "c"), frozenset({"L"}), 5.0)
    for order in ([hi, lo], [lo, hi]):
        st, chosen, _ = RB.solve_robust({"z": order}, {"z": 5.0}, 5.0, 3, ("M",), 0)
        assert chosen["z"].route == ("a", "b")
    ranks = RB._rank_tables({"z": [hi, lo]})["z"]
    assert ranks[0][("a", "b")] < ranks[0][("a", "c")] < ranks[1]


# ----------------------------------------------------------------------------------------------- properties
@pytest.mark.parametrize("name", CONFIGS)
def test_part2_properties(R, name):
    sc, d, c, g2, sets = setup(R, name)
    r = P.plan_b_part2(R.world, sc, d, c, sets["optimized"])
    e1 = SE.evaluate_fixed_plan(r.part1.chosen, d, sets)
    e2 = SE.evaluate_fixed_plan(r.plan.chosen, d, sets)
    assert e2["worst_cents"] >= e1["worst_cents"]                         # Part 1 is feasible for Part 2
    assert (e1["baseline_cents"] - e2["baseline_cents"]) * 100 <= 2 * e1["D_cents"]    # within 2 pp
    assert r.plan.units_used <= sc.units and r.plan.units_used + r.plan.idle_units == sc.units
    for z, cd in r.plan.chosen.items():                                   # every route valid on the two-failure network
        assert all(g2.has_edge(u, v) for u, v in zip(cd.route, cd.route[1:])) and cd.minutes <= sc.service_time_min + 1e-9
        assert not cd.links & set(sc.failed_link_ids)
    r2 = P.plan_b_part2(R.world, sc, d, c, sets["optimized"])
    assert r2.plan.chosen == r.plan.chosen and r2.objective == r.objective


@pytest.mark.parametrize("name", CONFIGS)
def test_solver_objective_equals_the_evaluators_values_and_no_stage_resolves(R, name, monkeypatch):
    sc, d, c, g2, sets = setup(R, name)
    calls = []
    monkeypatch.setattr(P, "solve", lambda *a, **k: calls.append(1) or A.solve(*a, **k))
    r = P.plan_b_part2(R.world, sc, d, c, sets["optimized"])
    e2 = SE.evaluate_fixed_plan(r.plan.chosen, d, sets)
    assert r.objective.worst_cents == e2["worst_cents"]
    assert r.objective.sum_cents == e2["sum_opt_cents"] == e2["sum_all_cents"]    # isolating closures add 0
    assert r.objective.baseline_cents == e2["baseline_cents"]
    assert len(calls) == 1                                                # only plan_b_part1's coverage solve; no re-solve under a closure


def test_part2_uses_the_closure_input_not_its_own_definition(R):
    sc, d, c, g2, sets = setup(R, "reference")
    r = P.plan_b_part2(R.world, sc, d, c, sets["optimized"][:3])
    assert r.optimized_links == tuple(sets["optimized"][:3])


# ----------------------------------------------------------------------------------------------- edge cases
def test_part2_not_run_when_part1_is_not_solved(R, monkeypatch):
    sc, d, c, g2, sets = setup(R, "reference")
    monkeypatch.setattr(P, "solve", lambda *a, **k: ("solver_failure", {}))
    r = P.plan_b_part2(R.world, sc, d, c, sets["optimized"])
    assert r.plan.status == "not_run" and r.plan.chosen == {} and r.objective is None and r.min_cents is None


def test_part2_undefined_with_empty_closure_set(R):
    sc, d, c, g2, sets = setup(R, "reference")
    r = P.plan_b_part2(R.world, sc, d, c, ())
    assert r.plan.status == "undefined" and r.objective is None


def test_part2_requires_two_failures_and_family2(R):
    sc, d, c, g2, sets = setup(R, "reference")
    with pytest.raises(ValueError):
        P.plan_b_part2(R.world, fam2(failed=(FIRST,)), d, c, sets["optimized"])
    with pytest.raises(ValueError):
        P.plan_b_part2(R.world, G.main_grid()[0], d, c, sets["optimized"])


def test_part2_no_access_is_not_run(R):
    sc, d, c, g2, sets = setup(R, "reference")
    dep_link = sets["isolating"][0]
    r = P.plan_b_part2(R.world, fam2(failed=(dep_link, FIRST)), d, c, sets["optimized"])
    assert r.part1.status == "no_access" and r.plan.status == "not_run"


# ----------------------------------------------------------------------------------- the comparison arithmetic
def _ev(base, covs, D, n_iso, prefix="L", iso_prefix="I"):
    """Synthetic evaluation: n_all = len(covs)+n_iso candidates, isolating ones contribute 0. Ids carry the given prefixes."""
    cov = {f"{prefix}{i}": v for i, v in enumerate(covs)}
    cov.update({f"{iso_prefix}{i}": 0 for i in range(n_iso)})
    return dict(D_cents=D, baseline_cents=base, coverage_cents=cov, worst_cents=min(covs), worst_links=(),
                candidate_ids=tuple(cov), optimized_ids=tuple(f"{prefix}{i}" for i in range(len(covs))),
                sum_all_cents=sum(covs), n_all=len(cov), sum_opt_cents=sum(covs), n_opt=len(covs),
                catastrophic_links=tuple(f"{iso_prefix}{i}" for i in range(n_iso)), catastrophic_count=n_iso)


def test_threshold_uses_the_all_candidate_scale_not_the_optimized_scale():
    D = 10000
    e1 = _ev(5000, [0] * 13, D, 1)
    # delta_all = S/(14*D)*100 pp, delta_opt = S/(13*D)*100 pp. S = 0.005*14*D = 700 gives delta_all = 0.5 exactly.
    e2 = _ev(5000, [700] + [0] * 12, D, 1)
    out = SE.compare(e1, e2)
    assert out["B_all_diff_pp"] == Fraction(1, 2)
    assert out["B_opt_diff_pp"] > Fraction(1, 2)                         # would have cleared 0.5 on the wrong scale
    assert out["outcome"] == "part1_selected"                            # exactly 0.5 pp is NOT selected
    e3 = _ev(5000, [701] + [0] * 12, D, 1)
    assert SE.compare(e1, e3)["outcome"] == "part2_selected"             # just over 0.5 on the all-candidate scale


def test_delta_b_all_equals_delta_b_opt_times_13_over_14():
    D = 10000
    out = SE.compare(_ev(5000, [10] * 13, D, 1), _ev(5000, [100] * 13, D, 1))
    assert out["B_all_diff_pp"] == out["B_opt_diff_pp"] * Fraction(13, 14)


def test_two_pp_baseline_loss_is_exactly_eligible_and_more_is_not():
    D = 10000
    e1 = _ev(5000, [0] * 13, D, 1)
    big = [1000] * 13                                                   # large B gain
    assert SE.compare(e1, _ev(4800, big, D, 1))["part2_eligible"] is True          # exactly -2.00 pp
    assert SE.compare(e1, _ev(4800, big, D, 1))["outcome"] == "part2_selected"
    o = SE.compare(e1, _ev(4799, big, D, 1))
    assert o["part2_eligible"] is False and o["outcome"] == "part1_selected"


def test_comparison_refuses_different_candidate_sets_and_reports_catastrophic_counts():
    with pytest.raises(ValueError):
        SE.compare(_ev(5000, [1] * 13, 10000, 1), _ev(5000, [1] * 12, 10000, 1))
    out = SE.compare(_ev(5000, [1] * 13, 10000, 1), _ev(5000, [1] * 13, 10000, 1))
    assert out["catastrophic_cases"] == dict(part1=1, part2=1)


def test_evaluation_retains_the_candidate_and_optimized_ids(R):
    sc, d, c, g2, sets = setup(R, "reference")
    ev = SE.evaluate_fixed_plan(P.plan_b_part1(R.world, sc, d, c).chosen, d, sets)
    assert ev["candidate_ids"] == tuple(sets["candidates"]) and ev["optimized_ids"] == tuple(sets["optimized"])
    assert set(ev["candidate_ids"]) - set(ev["optimized_ids"]) == set(sets["isolating"])


def test_comparison_refuses_same_sized_but_different_candidate_sets():
    a, b = _ev(5000, [1] * 13, 10000, 1), _ev(5000, [1] * 13, 10000, 1, prefix="M")     # 14 vs 14, no common optimized id
    assert a["n_all"] == b["n_all"] == 14 and a["D_cents"] == b["D_cents"]
    with pytest.raises(ValueError, match="different candidate closure sets") as e:
        SE.compare(a, b)
    assert "L0" in str(e.value) and "M0" in str(e.value)                                  # names the differing ids
    c = _ev(5000, [1] * 13, 10000, 1)
    c["candidate_ids"] = tuple(c["candidate_ids"][:-1]) + ("X9",)                       # one candidate swapped, still 14
    c["coverage_cents"] = {k: v for k, v in c["coverage_cents"].items() if k != "I0"} | {"X9": 0}
    with pytest.raises(ValueError, match="different candidate closure sets"):
        SE.compare(_ev(5000, [1] * 13, 10000, 1), c)


def test_comparison_refuses_different_optimized_sets_over_the_same_candidates():
    a = _ev(5000, [1] * 13, 10000, 1)
    b = dict(_ev(5000, [1] * 13, 10000, 1))
    b["optimized_ids"] = tuple(a["optimized_ids"][1:]) + ("I0",)        # same 14 candidates; I0 optimized instead of L0
    b["n_opt"] = len(b["optimized_ids"])
    with pytest.raises(ValueError, match="different optimized closure sets") as e:
        SE.compare(a, b)
    assert "L0" in str(e.value) and "I0" in str(e.value)


def test_comparison_ignores_id_order_and_refuses_evaluations_without_ids_or_inconsistent_ones():
    a = _ev(5000, [3] * 13, 10000, 1)
    b = _ev(5000, [3] * 13, 10000, 1)
    b["candidate_ids"], b["optimized_ids"] = tuple(reversed(b["candidate_ids"])), tuple(reversed(b["optimized_ids"]))
    assert SE.compare(a, b)["outcome"] == "part1_selected"                 # same sets, different order: comparable
    old = {k: v for k, v in a.items() if k not in ("candidate_ids", "optimized_ids")}
    with pytest.raises(ValueError, match="no candidate_ids"):
        SE.compare(old, a)
    bad = dict(a, n_all=99)
    with pytest.raises(ValueError, match="internally inconsistent"):
        SE.compare(a, bad)
    with pytest.raises(ValueError, match="same demand total"):
        SE.compare(a, _ev(5000, [3] * 13, 9999, 1))


@pytest.mark.parametrize("name", CONFIGS)
def test_a_real_evaluation_pair_is_refused_if_one_side_used_a_different_optimized_set(R, name):
    sc, d, c, g2, sets = setup(R, name)
    r = P.plan_b_part2(R.world, sc, d, c, sets["optimized"])
    e1 = SE.evaluate_fixed_plan(r.part1.chosen, d, sets)
    smaller = dict(sets, optimized=sets["optimized"][:-1])                # drop one optimized closure on one side only
    e2 = SE.evaluate_fixed_plan(r.plan.chosen, d, smaller)
    with pytest.raises(ValueError, match="different optimized closure sets"):
        SE.compare(e1, e2)
    assert SE.compare(e1, SE.evaluate_fixed_plan(r.plan.chosen, d, sets))["outcome"] in ("part1_selected", "part2_selected")


def test_comparison_constants_match_the_grid_contract():
    assert SE.TIE_BAND_PP == Fraction(str(G.TIE_BAND_PP)) and SE.LOSS_LIMIT_PP == Fraction(str(G.LOSS_LIMIT_PP))


@pytest.mark.parametrize("name", CONFIGS)
def test_comparison_on_the_configs_uses_exact_arithmetic(R, name):
    sc, d, c, g2, sets = setup(R, name)
    r = P.plan_b_part2(R.world, sc, d, c, sets["optimized"])
    out = SE.compare(SE.evaluate_fixed_plan(r.part1.chosen, d, sets), SE.evaluate_fixed_plan(r.plan.chosen, d, sets))
    assert isinstance(out["B_all_diff_pp"], Fraction) and isinstance(out["A_diff_pp"], Fraction)
    assert out["outcome"] in ("part1_selected", "part2_selected")


def test_floor_rule_matches_the_runners_float_rule_on_the_configs(R):
    import math
    for name in CONFIGS:
        sc, d, c, g2, sets = setup(R, name)
        r = P.plan_b_part2(R.world, sc, d, c, sets["optimized"])
        D = round(sum(d.values()) * 100)
        a1 = sum(round(d[z] * 100) for z in r.part1.chosen)
        assert r.min_cents == max(math.ceil((a1 / D - G.LOSS_LIMIT_PP / 100) * D - 1e-9), 0)


# --------------------------------------------------------------------------------------- mutation guards (in-test)
def test_mutation_including_isolating_closures_would_flatten_the_worst_case(R):
    sc, d, c, g2, sets = setup(R, "reference")
    r = P.plan_b_part2(R.world, sc, d, c, sets["optimized"])
    ev_all = SE.evaluate_fixed_plan(r.plan.chosen, d, dict(sets, optimized=sets["candidates"]))
    assert ev_all["worst_cents"] == 0 < SE.evaluate_fixed_plan(r.plan.chosen, d, sets)["worst_cents"]


def test_mutation_mean_instead_of_worst_case_is_distinguishable():
    # one unit only. Serving zone a (10) over a route through L1: coverage 0 / 1000 / 1000 under L1 / L2 / L3 (higher mean,
    # worst 0). Serving zone b (6) over a route avoiding every closure: 600 everywhere (lower mean, worst 600).
    # Max-min must pick b; a mean-first rule would pick a.
    a = A.Candidate("a", ("n", "a"), frozenset({"L1"}), 1.0)
    b = A.Candidate("b", ("n", "b"), frozenset({"L9"}), 1.0)
    dem, opt = {"a": 10.0, "b": 6.0}, ("L1", "L2", "L3")
    _, chosen, obj = RB.solve_robust({"a": [a], "b": [b]}, dem, 10.0, 1, opt, 0)
    assert set(chosen) == {"b"} and obj.worst_cents == 600
    ka, kb = RB._key({"a": a}, {"a": [a], "b": [b]}, dem, 10.0, opt), RB._key({"b": b}, {"a": [a], "b": [b]}, dem, 10.0, opt)
    assert ka[1] > kb[1] and ka[0] < kb[0]                       # a really has the higher sum and the lower worst case


def test_mutation_dropping_the_two_pp_floor_changes_the_answer():
    # one unit only (each zone needs 1). Opt closures L1, L2. Zone a (9) routes through L1: under L1 it is lost, so serving a gives
    # worst case 0; zone b (1) avoids both closures: serving b gives worst case 100 but baseline only 100.
    # Without a floor max-min serves b; with a floor of 900 cents b is infeasible, so a must be served.
    a = A.Candidate("a", ("n", "a"), frozenset({"L1"}), 1.0)
    b = A.Candidate("b", ("n", "b"), frozenset({"L9"}), 1.0)
    cands, dem, opt = {"a": [a], "b": [b]}, {"a": 9.0, "b": 1.0}, ("L1", "L2")
    st1, with_floor, o1 = RB.solve_robust(cands, dem, 9.0, 1, opt, 900)
    st0, no_floor, o0 = RB.solve_robust(cands, dem, 9.0, 1, opt, 0)
    assert st1 == st0 == "solved_optimal"
    assert set(with_floor) == {"a"} and o1.worst_cents == 0 and o1.baseline_cents == 900
    assert set(no_floor) == {"b"} and o0.worst_cents == 100 and o0.baseline_cents == 100
    assert set(with_floor) != set(no_floor)                                    # the floor really changes the answer
    for floor, got in ((900, with_floor), (0, no_floor)):                      # and both agree with the independent oracle
        assert set(RB.brute_force_robust(cands, dem, 9.0, 1, opt, floor)[1]) == set(got)
