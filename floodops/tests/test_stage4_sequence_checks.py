"""Stage 4, Family 2: tests for the V1-V6 sequence checks (SYNTHETIC DECK SCENARIO).

The checks are RECOMPUTED from the scenario inputs and the plans handed in; these tests make that falsifiable:
  * the property tests compare the module with an INDEPENDENT oracle (link-set membership, with T made slack) over
    every ordered pair of real candidate links, so a hardcoded pair or event order cannot pass;
  * plans are built here from the real graph with plain networkx, not with any Plan A / Adapted Plan A / Plan B
    builder (those do not exist yet; the R-A repair rule is a separate step);
  * the pair (`FIRST`, `SECOND`) below is the pair CONFIRMED for the V1-V6 implementation. It is used only as test
    INPUT. The module under test contains no link id.
No solver, stress case, gate, policy or sweep runs here.
"""
import ast, itertools, json
from pathlib import Path
import networkx as nx
import pytest
from floodops.world import build_world
from floodops.stage4 import closure as C, family2 as F2, grid as G, sequence_checks as S
from floodops.stage4.allocation import Candidate

ROOT = Path(__file__).resolve().parents[1]
W = build_world(42)
DEP = W.resources.depot_node
NODE = {z.zone_id: z.center_node for z in W.zones}
FIRST, SECOND = "bridge_2", "bridge_1"            # confirmed pair: first event, second event (position defines order)


def sc(first=FIRST, second=SECOND, T=20, **kw):
    ids = tuple(x for x in (first, second) if x is not None)
    return F2.SyntheticBridgeScenario(rainfall_mm_hr=60, units=10, service_time_min=T, flood_closures=False,
                                      failed_link_ids=ids, **kw)


def graph(ids):
    return C.effective_graph(W, F2.multipliers(W, F2.SyntheticBridgeScenario(60, 10, 20, False, tuple(ids))))


def cand(g, zone):
    p = nx.shortest_path(g, DEP, NODE[zone], weight="w")
    return Candidate(zone, tuple(p), frozenset(g[u][v]["link_id"] for u, v in zip(p, p[1:])),
                     sum(g[u][v]["w"] for u, v in zip(p, p[1:])))


def plan(g, zones):
    return {z: cand(g, z) for z in zones}


G0, G1, G2 = graph([]), graph([FIRST]), graph([FIRST, SECOND])
ZONES = ["zone_subway", "zone_marol", "zone_jb_nagar", "zone_saki_naka"]


def results(report):
    return {c.check: c for c in report.checks}


# ------------------------------------------------------------------------------ world facts the scenarios rely on
def test_the_confirmed_pair_is_two_real_existing_non_depot_routing_links():
    kinds = {l.link_id: l.kind for l in C.routing_links(W)}
    depot_links = {l.link_id for l in C.routing_links(W) if DEP in (l.a, l.b)}
    for lid in (FIRST, SECOND):
        assert kinds[lid] == "existing" and lid not in depot_links


def test_precondition_subway_baseline_route_uses_the_first_failure_and_its_repaired_route_uses_the_second():
    assert FIRST in cand(G0, "zone_subway").links                   # Subway's baseline route is broken by the first failure
    assert SECOND in cand(G1, "zone_subway").links                  # ... its detour after that uses the second failure link
    assert FIRST not in cand(G0, "zone_marol").links and SECOND not in cand(G0, "zone_marol").links


# ------------------------------------------------------------------------------------------- assignment validity
def test_assignment_valid_rules():
    c = cand(G0, "zone_subway")
    assert S.assignment_valid(G0, c, 20) is True
    assert S.assignment_valid(G1, c, 20) is False                   # a link of the route is closed on this state
    assert S.assignment_valid(G0, c, c.minutes - 0.01) is False     # over the time limit
    assert S.assignment_valid(G0, Candidate("z", ("only",), frozenset(), 0.0), 20) is False


# ----------------------------------------------------------------------------------------------- the six checks
def test_all_six_pass_on_a_realised_sequence():
    plan_a = plan(G0, ZONES)
    adapted = {**plan(G1, ["zone_subway"]), **{z: plan_a[z] for z in ZONES if z != "zone_subway" and FIRST not in plan_a[z].links}}
    rep = S.evaluate_sequence(W, sc(), plan_a, adapted, {"part1": "solved_optimal"})
    r = results(rep)
    assert [r[c].status for c in S.CHECKS] == ["pass"] * 6, {k: v.reason for k, v in r.items()}
    assert rep.realised is True and rep.verdict == "Sequence realised"
    assert r["V2"].detail["invalidated_zones"] and r["V2"].detail["preserved_zones"]
    assert "zone_subway" in r["V4"].detail["invalidated_zones"]


def test_v1_fails_when_plan_a_is_empty_or_invalid_on_the_baseline():
    assert results(S.evaluate_sequence(W, sc(), {}, {}, {}))["V1"].reason == "plan_a_empty"
    subway = plan(G0, ["zone_subway"])                              # about 12.3 minutes: over a 5-minute limit
    assert results(S.evaluate_sequence(W, sc(T=5), subway, {}, {}))["V1"].reason == "plan_a_invalid_on_baseline"


def test_v2_distinguishes_nothing_invalidated_from_nothing_preserved():
    only_marol = plan(G0, ["zone_marol"])                            # untouched by the first failure
    r = results(S.evaluate_sequence(W, sc(), only_marol, {}, {}))["V2"]
    assert (r.status, r.reason) == ("fail", "no_assignment_invalidated")
    assert r.label == "Bridge 1 does not invalidate any Plan A assignment"
    only_subway = plan(G0, ["zone_subway"])                          # the only served zone is the broken one
    r = results(S.evaluate_sequence(W, sc(), only_subway, {}, {}))["V2"]
    assert (r.status, r.reason) == ("fail", "no_assignment_preserved") and r.label == "no assignments preserved"
    both = plan(G0, ["zone_subway", "zone_marol"])
    assert results(S.evaluate_sequence(W, sc(), both, {}, {}))["V2"].status == "pass"


def test_v3_fails_when_adapted_plan_is_still_broken_after_the_first_failure():
    plan_a = plan(G0, ZONES)                                         # unchanged Plan A is NOT adapted: Subway route is closed
    r = results(S.evaluate_sequence(W, sc(), plan_a, plan_a, {}))["V3"]
    assert (r.status, r.reason) == ("fail", "adapted_plan_invalid_after_bridge_1")
    assert results(S.evaluate_sequence(W, sc(), plan_a, {}, {}))["V3"].reason == "adapted_plan_empty"


def test_v4_fails_when_the_second_failure_invalidates_no_adapted_assignment():
    adapted = plan(G1, ["zone_marol", "zone_jb_nagar"])              # neither route uses the second failure link
    assert SECOND not in adapted["zone_marol"].links
    r = results(S.evaluate_sequence(W, sc(), plan(G0, ZONES), adapted, {}))["V4"]
    assert (r.status, r.reason) == ("fail", "no_adapted_assignment_invalidated")
    assert r.label == "Bridge 2 does not invalidate any Adapted Plan A assignment"
    with_subway = {**adapted, **plan(G1, ["zone_subway"])}
    assert results(S.evaluate_sequence(W, sc(), plan(G0, ZONES), with_subway, {}))["V4"].status == "pass"


def test_v5_is_about_reachability_within_t_after_both_failures():
    assert results(S.evaluate_sequence(W, sc(), None, None, None))["V5"].status == "pass"
    d = results(S.evaluate_sequence(W, sc(), None, None, None))["V5"].detail
    assert "zone_marol" in d["within_t_zones"] and len(d["reachable_zones"]) == 6
    # Subway's route after both failures takes more than 20 minutes: reachable but not within T
    assert d["minutes_by_zone"]["zone_subway"] > 20 and "zone_subway" not in d["within_t_zones"]
    r = results(S.evaluate_sequence(W, sc(T=0.1), None, None, None))["V5"]
    assert (r.status, r.reason) == ("fail", "no_zone_reachable_within_t")


def test_v6_reads_supplied_statuses():
    for ok in ("solved_optimal", "solved_feasible"):
        assert results(S.evaluate_sequence(W, sc(), None, None, {"part1": ok}))["V6"].status == "pass"
    assert results(S.evaluate_sequence(W, sc(), None, None, {"part1": "solved_feasible", "part2": "solver_failure"}))["V6"].status == "pass"
    for bad in ("solver_failure", "no_access"):
        r = results(S.evaluate_sequence(W, sc(), None, None, {"part1": bad, "part2": "solver_failure"}))["V6"]
        assert (r.status, r.reason) == ("fail", "no_plan_b_candidate_solved")
    assert results(S.evaluate_sequence(W, sc(), None, None, {}))["V6"].status == "fail"
    with pytest.raises(ValueError):
        S.evaluate_sequence(W, sc(), None, None, {"part1": "solved"})      # "solved" alone is not a status


def test_missing_inputs_are_not_evaluated_never_pass_or_fail():
    rep = S.evaluate_sequence(W, sc())
    r = results(rep)
    for c in ("V1", "V2", "V3", "V4", "V6"):
        assert r[c].status == "not_evaluated" and r[c].label is None
    assert r["V5"].status == "pass"
    assert rep.realised is None and "not fully evaluated" in rep.verdict


# ---------------------------------------------------------------------- recomputed, not hardcoded: oracle property
CANDIDATES = sorted(l.link_id for l in C.routing_links(W)
                    if l.kind == "existing" and DEP not in (l.a, l.b))


@pytest.mark.parametrize("first,second", list(itertools.permutations(CANDIDATES, 2)))
def test_v2_and_v4_equal_an_independent_link_set_oracle_for_every_ordered_pair(first, second):
    # T is made slack so that ONLY closures decide validity; the oracle never touches a graph.
    s = sc(first, second, T=10_000)
    g0, g1 = graph([]), graph([first])
    reach1 = [z for z in NODE if nx.has_path(g1, DEP, NODE[z])]
    plan_a = plan(g0, list(NODE))
    adapted = plan(g1, reach1)
    r = results(S.evaluate_sequence(W, s, plan_a, adapted, {"part1": "solved_optimal"}))
    broken_a = sorted(z for z, c in plan_a.items() if first in c.links)
    assert r["V2"].detail["invalidated_zones"] == broken_a
    assert r["V2"].detail["preserved_zones"] == sorted(set(plan_a) - set(broken_a))
    assert r["V2"].status == ("pass" if broken_a and len(broken_a) < len(plan_a) else "fail")
    assert r["V3"].status == "pass"                                  # shortest routes on the post-first-failure graph are valid there
    broken_ad = sorted(z for z, c in adapted.items() if second in c.links)
    assert r["V4"].detail["invalidated_zones"] == broken_ad
    assert r["V4"].status == ("pass" if broken_ad else "fail")


def test_event_order_comes_from_position_not_from_the_ids():
    plan_a = plan(G0, ZONES)
    forward = S.evaluate_sequence(W, sc(FIRST, SECOND), plan_a, None, None)
    reverse = S.evaluate_sequence(W, sc(SECOND, FIRST), plan_a, None, None)
    assert forward.events == {"failure_1": FIRST, "failure_2": SECOND}
    assert reverse.events == {"failure_1": SECOND, "failure_2": FIRST}
    assert forward.scenario_key != reverse.scenario_key
    # the two orders invalidate different Plan A assignments, so V2's recomputed detail differs
    assert (results(forward)["V2"].detail["invalidated_zones"] != results(reverse)["V2"].detail["invalidated_zones"]
            or results(forward)["V2"].status != results(reverse)["V2"].status
            or results(forward)["V2"].detail["preserved_zones"] != results(reverse)["V2"].detail["preserved_zones"])


# ------------------------------------------------------------------------------------------ guards and labelling
def test_needs_exactly_two_failures_and_a_family2_scenario():
    for ids in ((), (FIRST,)):
        with pytest.raises(ValueError):
            S.evaluate_sequence(W, F2.SyntheticBridgeScenario(60, 10, 20, False, ids))
    with pytest.raises(ValueError):
        S.evaluate_sequence(W, G.main_grid()[0])                      # a Family 1 scenario is refused


def test_report_is_labelled_synthetic_deck_scenario_and_json_serialisable():
    rep = S.evaluate_sequence(W, sc(), plan(G0, ZONES), None, None)
    d = rep.as_dict()
    assert d["family"] == "F2" and d["label"] == "SYNTHETIC DECK SCENARIO"
    assert d["events"] == {"failure_1": FIRST, "failure_2": SECOND}
    json.dumps(d)


def test_the_approved_wording_of_the_two_known_failure_labels():
    only_subway = plan(G0, ["zone_subway"])
    rep = S.evaluate_sequence(W, sc(), only_subway, None, None)
    assert rep.verdict == "Sequence not realised — no assignments preserved"
    adapted = plan(G1, ["zone_marol"])
    rep = S.evaluate_sequence(W, sc(), plan(G0, ZONES), adapted, {"part1": "solved_optimal"})
    assert rep.verdict == "Sequence not realised — Bridge 2 does not invalidate any Adapted Plan A assignment"


def test_the_module_hardcodes_no_link_id_and_stays_inputs_only():
    src = (ROOT / "src/floodops/stage4/sequence_checks.py").read_text()
    tree = ast.parse(src)
    strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    link_ids = {l.link_id for l in W.links}
    assert not (strings & link_ids), strings & link_ids
    assert not any(s.startswith("bridge_") for s in strings)
    imported = {a.name.split(".")[0] if isinstance(n, ast.Import) else (n.module or "") + "." + a.name
                for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    forbidden = ("runner", "optimization", "demo", "grid_g2", "simulator")
    assert not [i for i in imported if any(f in i for f in forbidden)], imported


def test_sequence_checks_leave_the_world_and_the_grids_unchanged():
    before = [l.link_id for l in W.links]
    S.evaluate_sequence(W, sc(), plan(G0, ZONES), plan(G1, ZONES[:1]), {"part1": "solved_optimal"})
    assert [l.link_id for l in W.links] == before
    assert len(G.main_grid()) == 540 and len(G.calibration_grid()) == 1080
