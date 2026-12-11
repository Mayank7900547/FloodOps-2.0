"""Stage 4: tests for the solver-produced Plan A and Plan B Part 1 (planning.py; Family 2, SYNTHETIC DECK SCENARIO).

The point of these tests is PARITY. planning.py must reproduce the CURRENT Stage 4 runner's candidate selection and
tie-breaking, so the equivalence tests compare it with the actual `Runner._candidates` and the actual `Runner.run` Part 1
output (the runner is imported here, in tests only; it is not modified and planning.py does not import it).
Other tests: an independent brute-force oracle for the objective, the result shape feeding `repair_plan_a` and
`evaluate_sequence`, the no_access / solver_failure / eligibility paths, and a source scan.
Plan B Part 1 (a fresh solve on the two-failure network) is tested in the later tests of this file. No adaptation, Part 2,
stress, gate or sweep is tested here, and no experimental outcome is asserted.
"""
import ast
from dataclasses import replace
from pathlib import Path
import networkx as nx
import pytest
from floodops.stage4 import (allocation as A, closure as C, family2 as F2, grid as G, planning as P, repair as RP,
                             runner as RN, sequence_checks as S)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def R():
    return RN.Runner()


def fam2(rain=60, units=10, T=20, failed=()):
    return F2.SyntheticBridgeScenario(rain, units, T, False, tuple(failed))


def f2_graph(R, failed):
    return C.effective_graph(R.world, F2.multipliers(R.world, fam2(failed=failed)))


def cap(R, sc):
    return R.d_ref / sc.capacity_divisor


FIRST, SECOND = "bridge_2", "bridge_1"                         # test input only; planning.py contains no link id
CONFIGS = {"reference": (60, 10, 20), "variant1": (60, 5, 20), "variant2": (60, 10, 15)}


# --------------------------------------------------------------------------- parity with the current runner: candidates
def test_k_routes_matches_the_runner():
    assert P.K_ROUTES == RN.K_ROUTES


@pytest.mark.parametrize("failed", [(), (FIRST,), (FIRST, SECOND)])
@pytest.mark.parametrize("T", [5, 15, 20, 30])
def test_candidate_routes_equal_the_runners_candidates_on_every_network_state(R, failed, T):
    g = f2_graph(R, failed)
    dep = R.world.resources.depot_node
    assert P.candidate_routes(R.world, g, dep, T) == R._candidates(g, dep, T)      # same routes, same order, same reasons


def test_candidate_routes_equal_the_runners_candidates_on_flooded_g1_networks(R):
    grid = G.main_grid()
    checked = 0
    for sc in grid[::27]:                                      # a spread over rainfall, d_block, style, T, units
        g = C.effective_graph(R.world, C.multipliers(R.world, R.state(sc.rainfall_mm_hr), sc))
        dep = R.world.resources.depot_node
        assert P.candidate_routes(R.world, g, dep, sc.service_time_min) == R._candidates(g, dep, sc.service_time_min)
        checked += 1
    assert checked == len(grid[::27]) >= 20


# ------------------------------------------------------------------ parity with the current runner: the Part 1 plan
def test_plan_equals_the_runners_part1_on_g1_rows(R):
    grid = G.main_grid()
    dep = R.world.resources.depot_node
    open_ones, closed_ones = [], []
    for sc in grid:
        g = C.effective_graph(R.world, C.multipliers(R.world, R.state(sc.rainfall_mm_hr), sc))
        (open_ones if C.depot_has_access(R.world, g) else closed_ones).append((sc, g))
    assert open_ones and closed_ones
    sample = open_ones + closed_ones[:4]                       # every row with depot access, plus some run-level no_access rows
    for sc, g in sample:
        row = R.run(sc)
        res = P.plan_coverage_max(R.world, g, sc.service_time_min, R.demand(sc.rainfall_mm_hr),
                                  R.d_ref / sc.capacity_divisor, sc.units)
        p1 = row["part1"]
        assert res.status == p1["status"], sc.key
        assert sorted(res.chosen) == sorted(p1["served"]), sc.key
        if res.status != "no_access":
            assert {z: list(c.route) for z, c in res.chosen.items()} == p1["routes"], sc.key
            assert res.units_used == p1["units_used"], sc.key
            assert res.zone_states == p1["zone_states"], sc.key
            assert round(res.served_demand / row["total_demand"], 4) == pytest.approx(p1["A"], abs=1e-3), sc.key
    assert len(sample) >= 20


# ------------------------------------------------------------------ tie-breaking: what the runner does, recorded
def _tie_world(edge_order):
    from types import SimpleNamespace as NS
    g = nx.Graph()
    for u, v in edge_order:
        g.add_edge(u, v, w=1.0, link_id=u + v)
    return NS(zones=[NS(zone_id="z", center_node="T")]), g


@pytest.mark.parametrize("edges,first", [([("D", "B"), ("B", "T"), ("D", "C"), ("C", "T")], ("D", "B", "T")),
                                         ([("D", "C"), ("C", "T"), ("D", "B"), ("B", "T")], ("D", "C", "T"))])
def test_on_an_exact_tie_the_runners_choice_follows_edge_insertion_order_and_planning_matches_it(edges, first):
    """The runner does NOT break ties lexicographically (R-A does). planning.py preserves the runner's behaviour exactly."""
    world, g = _tie_world(edges)
    r = RN.Runner.__new__(RN.Runner)
    r.world = world
    mine, theirs = P.candidate_routes(world, g, "D", 10), r._candidates(g, "D", 10)
    assert mine == theirs and mine["z"][0].route == first
    lex = RP.shortest_route(g, "D", "T", 10)[0]
    assert lex == ("D", "B", "T")                                                    # R-A's rule; differs when B is inserted second


def test_this_world_has_no_exact_shortest_route_ties_on_any_family_2_network_state(R):
    """Why the tie-break difference is currently moot: over g0, every single failure and every ordered failure pair of
    existing non-depot links, no zone has two shortest routes within 1e-9 minutes. If the world ever changes this fails,
    which is the signal to decide the tie-break before relying on Plan A routes."""
    import itertools
    w = R.world
    dep = w.resources.depot_node
    ids = sorted(l.link_id for l in C.routing_links(w) if l.kind == "existing" and dep not in (l.a, l.b))
    states = [()] + [(a,) for a in ids] + list(itertools.permutations(ids, 2))
    assert len(states) == 1 + len(ids) + len(ids) * (len(ids) - 1)
    for st in states:
        g = f2_graph(R, st)
        for z in w.zones:
            if z.center_node in g and nx.has_path(g, dep, z.center_node):
                cs = P.candidate_routes(w, g, dep, 10_000, k=2)[z.zone_id]
                assert len(cs) == 1 or cs[1].minutes > cs[0].minutes + 1e-9, (st, z.zone_id)


# ---------------------------------------------------- the generator against an independent oracle (objective)
@pytest.mark.parametrize("name", list(CONFIGS))
def test_objective_equals_the_brute_force_oracle(R, name):
    rain, units, T = CONFIGS[name]
    sc = fam2(rain, units, T)
    g = f2_graph(R, ())
    demand, c = R.demand(rain), cap(R, sc)
    res = P.plan_a(R.world, sc, demand, c)
    first = {z: [v[0]] for z, v in P.candidate_routes(R.world, g, R.world.resources.depot_node, T).items()
             if isinstance(v, list)}
    assert A.plan_key(res.chosen, demand, c) == A.brute_force(first, demand, c, units)


# ----------------------------------------------------------------------------- Plan A on the Family 2 network
@pytest.mark.parametrize("name", list(CONFIGS))
def test_plan_a_is_valid_on_the_baseline_network_and_within_the_resources(R, name):
    rain, units, T = CONFIGS[name]
    sc = fam2(rain, units, T)
    res = P.plan_a(R.world, sc, R.demand(rain), cap(R, sc))
    g0 = f2_graph(R, ())
    assert res.solved and res.chosen
    assert all(S.assignment_valid(g0, c, T) for c in res.chosen.values())
    assert res.units_used <= units and res.idle_units == units - res.units_used >= 0
    assert set(res.zone_states) == {z.zone_id for z in R.world.zones} and set(res.zone_states.values()) <= set(G.ZONE_STATES)
    assert all(res.zone_states[z] == "served" for z in res.chosen)
    assert res.served_demand == pytest.approx(sum(R.demand(rain)[z] for z in res.chosen), abs=1e-3)


def test_named_failures_are_ignored_plan_a_is_the_plan_before_any_failure(R):
    d, c = R.demand(60), cap(R, fam2())
    base = P.plan_a(R.world, fam2(), d, c)
    assert P.plan_a(R.world, fam2(failed=(FIRST,)), d, c) == base
    assert P.plan_a(R.world, fam2(failed=(FIRST, SECOND)), d, c) == base


def test_plan_a_is_deterministic(R):
    d, c = R.demand(60), cap(R, fam2())
    assert P.plan_a(R.world, fam2(), d, c) == P.plan_a(R.world, fam2(), d, c)


def test_plan_a_refuses_a_family_1_scenario_and_bad_inputs(R):
    d, c = R.demand(60), cap(R, fam2())
    with pytest.raises(ValueError):
        P.plan_a(R.world, G.main_grid()[0], d, c)
    with pytest.raises(ValueError):
        P.plan_a(R.world, fam2(), {k: v for k, v in d.items() if k != "zone_seepz"}, c)
    with pytest.raises(ValueError):
        P.plan_a(R.world, fam2(), d, 0)


# --------------------------------------------- the result feeds repair_plan_a and the sequence checks, unchanged shape
@pytest.mark.parametrize("name", list(CONFIGS))
def test_chosen_feeds_repair_and_the_sequence_checks(R, name):
    rain, units, T = CONFIGS[name]
    sc = fam2(rain, units, T, (FIRST, SECOND))
    d, c = R.demand(rain), cap(R, sc)
    plan = P.plan_a(R.world, sc, d, c)
    assert isinstance(plan.chosen, dict) and all(isinstance(v, A.Candidate) for v in plan.chosen.values())
    adapted = RP.repair_plan_a(R.world, sc, plan.chosen, d, c)                       # accepts the solver's plan as is
    assert adapted.units_held <= units
    rep = S.evaluate_sequence(R.world, sc, plan.chosen, adapted.assignments, {"planning_test": "solved_optimal"})
    assert [r.check for r in rep.checks] == list(S.CHECKS)
    v = {r.check: r for r in rep.checks}
    assert v["V1"].status == "pass"                                                  # a solver-produced Plan A is valid at baseline
    assert v["V3"].status in ("pass", "fail")                                        # reported, never asserted as an outcome


# ------------------------------------------------------------------------------ eligibility, no_access, solver_failure
def test_unserved_reasons_use_the_existing_vocabulary(R):
    d = R.demand(60)
    tight = P.plan_a(R.world, fam2(units=1), d, cap(R, fam2()))                      # one unit: eligible zones left unserved
    assert "unserved_capacity" in tight.zone_states.values() and tight.units_used <= 1
    short = P.plan_a(R.world, fam2(T=1), d, cap(R, fam2()))                          # T = 1 minute: far zones over the limit
    assert "over_time_limit" in short.zone_states.values()
    assert all(s != "served" or z in short.chosen for z, s in short.zone_states.items())


def test_run_level_no_access_when_the_depot_reaches_no_zone(R):
    dep_link = next(l.link_id for l in C.routing_links(R.world) if R.world.resources.depot_node in (l.a, l.b))
    g = f2_graph(R, (dep_link,))
    res = P.plan_coverage_max(R.world, g, 20, R.demand(60), cap(R, fam2()), 10)
    assert res.status == "no_access" and res.chosen == {} and res.idle_units == 10 and res.served_demand == 0.0
    assert set(res.zone_states.values()) == {"unreachable"}


def test_solver_failure_is_passed_through_not_hidden(R, monkeypatch):
    monkeypatch.setattr(P, "solve", lambda *a, **k: ("solver_failure", {}))
    res = P.plan_a(R.world, fam2(), R.demand(60), cap(R, fam2()))
    assert res.status == "solver_failure" and res.chosen == {} and not res.solved and res.zone_states == {}


# ----------------------------------------------------------------------------------- labelling and scope
def test_result_is_labelled_synthetic_deck_scenario_and_json_serialisable(R):
    import json
    d = P.plan_a(R.world, fam2(), R.demand(60), cap(R, fam2())).as_dict()
    assert d["family"] == "F2" and d["label"] == "SYNTHETIC DECK SCENARIO" and d["plan"] == "Plan A"
    json.dumps(d)


def test_the_module_hardcodes_no_link_id_and_does_not_import_the_runner_or_legacy_code(R):
    src = (ROOT / "src/floodops/stage4/planning.py").read_text()
    tree = ast.parse(src)
    strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not (strings & {l.link_id for l in R.world.links}) and not any(s.startswith("bridge_") for s in strings)
    imported = {(n.module or "") + "." + a.name if isinstance(n, ast.ImportFrom) else a.name
                for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    assert not [i for i in imported if any(f in i for f in ("runner", "optimization", "demo", "validation", "grid_g2",
                                                            "repair", "sequence_checks", "stress_library", "simulator"))]


# =================================================================================== Plan B Part 1 (two-failure network)
def two(R, rain=60, units=10, T=20):
    return fam2(rain, units, T, (FIRST, SECOND))


@pytest.mark.parametrize("k", [0, 1, 2])
def test_network_after_equals_the_sequence_checks_network_states(R, k):
    sc = two(R)
    mine, theirs = P.network_after(R.world, sc, k), S._routes_state(R.world, sc, k)
    assert sorted(mine.nodes) == sorted(theirs.nodes)
    assert {frozenset(e[:2]): e[2] for e in mine.edges(data=True)} == {frozenset(e[:2]): e[2] for e in theirs.edges(data=True)}


def test_network_after_uses_event_order_by_position_and_validates_k(R):
    sc = two(R)
    assert not P.network_after(R.world, sc, 1).has_edge(*_ends(R, FIRST))                 # the first event has happened
    assert P.network_after(R.world, sc, 1).has_edge(*_ends(R, SECOND))                  # the second event has not happened yet
    for bad in (-1, 3):
        with pytest.raises(ValueError):
            P.network_after(R.world, sc, bad)
    with pytest.raises(ValueError):
        P.network_after(R.world, fam2(failed=(FIRST,)), 2)                              # only one failure named
    with pytest.raises(ValueError):
        P.network_after(R.world, G.main_grid()[0], 0)                                   # Family 1 scenario


def _ends(R, link_id):
    l = next(l for l in R.world.links if l.link_id == link_id)
    return l.a, l.b


@pytest.mark.parametrize("name", list(CONFIGS))
def test_plan_b_part1_is_plan_coverage_max_on_the_two_failure_graph(R, name):
    rain, units, T = CONFIGS[name]
    sc = two(R, rain, units, T)
    d, c = R.demand(rain), cap(R, sc)
    direct = P.plan_coverage_max(R.world, f2_graph(R, (FIRST, SECOND)), T, d, c, units, label="Plan B Part 1")
    assert P.plan_b_part1(R.world, sc, d, c) == direct


def test_plan_a_stays_the_no_failure_wrapper_and_plan_b_uses_both_failures(R):
    sc, d, c = two(R), R.demand(60), cap(R, two(R))
    a, b = P.plan_a(R.world, sc, d, c), P.plan_b_part1(R.world, sc, d, c)
    g2 = f2_graph(R, (FIRST, SECOND))
    assert a == P.plan_a(R.world, fam2(), d, c)                                          # failures named or not: same Plan A
    assert all(S.assignment_valid(g2, cd, 20) for cd in b.chosen.values())              # Plan B is valid after both failures
    stale = [z for z, cd in a.chosen.items() if not S.assignment_valid(g2, cd, 20)]     # computed from the graph, not hardcoded
    assert stale and a.chosen != b.chosen and not (set(stale) & {z for z, cd in b.chosen.items() if a.chosen.get(z) == cd})


def test_when_the_failures_touch_no_candidate_route_plan_b_equals_plan_a(R):
    import itertools
    w, dep = R.world, R.world.resources.depot_node
    ids = sorted(l.link_id for l in C.routing_links(w) if l.kind == "existing" and dep not in (l.a, l.b))
    base = P.candidate_routes(w, f2_graph(R, ()), dep, 20)
    pair = next((p for p in itertools.permutations(ids, 2) if P.candidate_routes(w, f2_graph(R, p), dep, 20) == base), None)
    assert pair is not None, "no failure pair leaves every candidate route unchanged; update this test"
    sc, d, c = fam2(failed=pair), R.demand(60), cap(R, fam2())
    a, b = P.plan_a(w, sc, d, c), P.plan_b_part1(w, sc, d, c)
    assert (a.status, a.chosen, a.zone_states) == (b.status, b.chosen, b.zone_states) and a.label != b.label


@pytest.mark.parametrize("name", list(CONFIGS))
def test_plan_b_part1_is_valid_within_resources_and_matches_the_oracle(R, name):
    rain, units, T = CONFIGS[name]
    sc, d, c = two(R, rain, units, T), R.demand(rain), cap(R, two(R, rain, units, T))
    res = P.plan_b_part1(R.world, sc, d, c)
    g2 = f2_graph(R, (FIRST, SECOND))
    assert res.label == "Plan B Part 1" and res.units_available == units
    assert res.units_used <= units and res.idle_units == units - res.units_used >= 0
    assert all(S.assignment_valid(g2, cd, T) for cd in res.chosen.values())
    first = {z: [v[0]] for z, v in P.candidate_routes(R.world, g2, R.world.resources.depot_node, T).items() if isinstance(v, list)}
    assert A.plan_key(res.chosen, d, c) == A.brute_force(first, d, c, units)
    assert res.solved and set(res.zone_states) == {z.zone_id for z in R.world.zones}
    assert set(res.zone_states.values()) <= set(G.ZONE_STATES)


def test_plan_b_part1_is_a_fresh_solve_with_all_units_and_no_carried_assignments(R, monkeypatch):
    import inspect
    assert list(inspect.signature(P.plan_b_part1).parameters) == ["world", "scenario", "demand", "capacity_per_unit"]   # no Adapted Plan A input
    seen = {}
    real = P.solve
    def spy(cands, demand, c, units, *a, **k):
        seen.update(cands=cands, units=units, extra=(a, k))
        return real(cands, demand, c, units, *a, **k)
    monkeypatch.setattr(P, "solve", spy)
    sc = two(R, units=7)
    P.plan_b_part1(R.world, sc, R.demand(60), cap(R, sc))
    assert seen["units"] == 7 and seen["extra"] == ((), {})                               # all units; no exposure, no min coverage
    assert all(len(v) == 1 for v in seen["cands"].values())                               # one shortest candidate per zone, none pre-assigned


def test_plan_b_part1_does_not_depend_on_adapted_plan_a(R):
    sc, d, c = two(R), R.demand(60), cap(R, two(R))
    before = P.plan_b_part1(R.world, sc, d, c)
    RP.repair_plan_a(R.world, sc, P.plan_a(R.world, sc, d, c).chosen, d, c)               # produce an Adapted Plan A in between
    assert P.plan_b_part1(R.world, sc, d, c) == before


@pytest.mark.parametrize("name", list(CONFIGS))
def test_plan_b_status_feeds_v6_and_v6_is_reported_as_computed_not_forced(R, name):
    rain, units, T = CONFIGS[name]
    sc, d, c = two(R, rain, units, T), R.demand(rain), cap(R, two(R, rain, units, T))
    plan = P.plan_a(R.world, sc, d, c)
    adapted = RP.repair_plan_a(R.world, sc, plan.chosen, d, c)
    b = P.plan_b_part1(R.world, sc, d, c)
    v6 = {r.check: r for r in S.evaluate_sequence(R.world, sc, plan.chosen, adapted.assignments,
                                                  {"part1": b.status}).checks}["V6"]
    assert v6.status == ("pass" if b.solved else "fail")                                  # V6 mirrors the status; nothing adjusted


def test_plan_b_part1_failure_paths(R, monkeypatch):
    d, c = R.demand(60), cap(R, fam2())
    for bad in (fam2(), fam2(failed=(FIRST,))):
        with pytest.raises(ValueError):
            P.plan_b_part1(R.world, bad, d, c)                                              # needs exactly two failures
    with pytest.raises(ValueError):
        P.plan_b_part1(R.world, G.main_grid()[0], d, c)                                     # Family 1 scenario
    with pytest.raises(ValueError):
        P.plan_b_part1(R.world, two(R), {k: v for k, v in d.items() if k != "zone_seepz"}, c)
    dep_link = next(l.link_id for l in C.routing_links(R.world) if R.world.resources.depot_node in (l.a, l.b))
    iso = P.plan_b_part1(R.world, fam2(failed=(dep_link, FIRST)), d, c)
    assert iso.status == "no_access" and iso.chosen == {} and iso.idle_units == 10         # depot isolated: no_access, not a solver error
    monkeypatch.setattr(P, "solve", lambda *a, **k: ("solver_failure", {}))
    assert P.plan_b_part1(R.world, two(R), d, c).status == "solver_failure"
