"""Stage 4, Family 2: tests for the R-A repair rule (Adapted Plan A; SYNTHETIC DECK SCENARIO).

R-A: preserve unaffected assignments (same route, same units); repair only zones whose Plan A route used the first
failed link, each with its own units and its shortest open route within T (ties: lexicographically smallest node
sequence); leave unrepaired zones unserved and idle units idle; report idle units and reachable-but-unserved demand.

Plan A is built here from the real graph with plain networkx (no Plan A builder exists, and no solver is called).
Oracles are independent of the module: link-set membership, and `nx.shortest_path_length` on separately built graphs.
The pair ids below are only test input; the module under test contains no link id. No Plan B, gate, policy or sweep.
"""
import ast, json
from pathlib import Path
import networkx as nx
import pytest
from floodops.world import build_world
from floodops.stage4 import closure as C, family2 as F2, grid as G, repair as RP, sequence_checks as S
from floodops.stage4.allocation import Candidate, units_needed

ROOT = Path(__file__).resolve().parents[1]
W = build_world(42)
DEP = W.resources.depot_node
NODE = {z.zone_id: z.center_node for z in W.zones}
FIRST, SECOND = "bridge_2", "bridge_1"
CAP = 10.0                                                      # capacity per unit for these tests: one unit = 10 demand points
DEMAND = {"zone_subway": 45.0, "zone_chakala": 11.0, "zone_seepz": 6.0, "zone_marol": 25.0,
          "zone_jb_nagar": 9.0, "zone_saki_naka": 4.0}          # units needed: 5, 2, 1, 3, 1, 1


def sc(first=FIRST, second=SECOND, T=20, units=10):
    ids = tuple(x for x in (first, second) if x is not None)
    return F2.SyntheticBridgeScenario(60, units, T, False, ids)


def graph(ids):
    return C.effective_graph(W, F2.multipliers(W, F2.SyntheticBridgeScenario(60, 10, 20, False, tuple(ids))))


def cand(g, zone):
    p = nx.shortest_path(g, DEP, NODE[zone], weight="w")
    return Candidate(zone, tuple(p), frozenset(g[u][v]["link_id"] for u, v in zip(p, p[1:])),
                     sum(g[u][v]["w"] for u, v in zip(p, p[1:])))


def plan(g, zones):
    return {z: cand(g, z) for z in zones}


G0, G1 = graph([]), graph([FIRST])
PLAN_A_ZONES = ["zone_subway", "zone_marol", "zone_jb_nagar", "zone_saki_naka"]      # units 5 + 3 + 1 + 1 = 10


def need(z):
    return units_needed(DEMAND[z], CAP)


# ------------------------------------------------------------------------------------- the rule on the real graph
def test_preconditions_about_this_world():
    assert FIRST in cand(G0, "zone_subway").links and SECOND in cand(G1, "zone_subway").links
    assert FIRST not in cand(G0, "zone_marol").links


def test_unaffected_assignments_are_preserved_exactly_same_route_same_units():
    a = plan(G0, PLAN_A_ZONES)
    out = RP.repair_plan_a(W, sc(), a, DEMAND, CAP)
    for z in PLAN_A_ZONES:
        if FIRST not in a[z].links:
            assert out.assignments[z] is a[z] and out.origin[z] == "preserved"      # same object: route, links, minutes
            assert units_needed(DEMAND[z], CAP) == need(z)


def test_only_zones_whose_route_used_the_failed_link_are_repaired():
    a = plan(G0, PLAN_A_ZONES)
    out = RP.repair_plan_a(W, sc(), a, DEMAND, CAP)
    affected = {z for z, c in a.items() if FIRST in c.links}
    assert affected and affected < set(PLAN_A_ZONES)
    assert {z for z, o in out.origin.items() if o == "repaired"} == affected
    assert {z for z, o in out.origin.items() if o == "preserved"} == set(PLAN_A_ZONES) - affected


def test_a_repaired_zone_takes_the_shortest_open_route_within_t_and_keeps_its_own_units():
    a = plan(G0, PLAN_A_ZONES)
    out = RP.repair_plan_a(W, sc(), a, DEMAND, CAP)
    r = out.assignments["zone_subway"]
    assert out.origin["zone_subway"] == "repaired" and FIRST not in r.links
    oracle = nx.shortest_path_length(G1, DEP, NODE["zone_subway"], weight="w")      # independent oracle
    assert r.minutes == pytest.approx(oracle) and r.minutes <= 20 + 1e-9
    assert units_needed(DEMAND["zone_subway"], CAP) == 5                            # unchanged: unit need is route-independent
    assert all(S.assignment_valid(G1, c, 20) for c in out.assignments.values())


def test_a_preserved_route_is_kept_even_when_it_is_not_the_shortest():
    longer = None
    for path in nx.shortest_simple_paths(G0, DEP, NODE["zone_chakala"], weight="w"):
        links = frozenset(G0[u][v]["link_id"] for u, v in zip(path, path[1:]))
        if FIRST not in links and path != tuple(nx.shortest_path(G0, DEP, NODE["zone_chakala"], weight="w")):
            longer = Candidate("zone_chakala", tuple(path), links, sum(G0[u][v]["w"] for u, v in zip(path, path[1:])))
            break
    assert longer is not None
    a = {"zone_chakala": longer, **plan(G0, ["zone_subway"])}
    out = RP.repair_plan_a(W, sc(T=30), a, DEMAND, CAP)
    assert out.assignments["zone_chakala"] is longer                                # not re-routed to the shorter route


def test_unrepairable_zone_stays_unserved_and_its_units_stay_idle_over_time_limit():
    a = plan(G0, PLAN_A_ZONES)
    out = RP.repair_plan_a(W, sc(T=15), a, DEMAND, CAP)                             # Subway's detour takes about 17.2 minutes
    assert "zone_subway" not in out.assignments and out.unrepaired == {"zone_subway": "over_time_limit"}
    assert out.zone_states["zone_subway"] == "over_time_limit"
    assert out.units_held == 5 and out.idle_units == 5 and out.units_available == 10
    assert out.unrepaired_demand == DEMAND["zone_subway"]


def test_unreachable_zones_are_unrepaired_with_reason_unreachable():
    depot_link = next(l.link_id for l in C.routing_links(W) if DEP in (l.a, l.b))
    a = plan(G0, PLAN_A_ZONES)
    out = RP.repair_plan_a(W, sc(first=depot_link, second=None), a, DEMAND, CAP)
    assert out.assignments == {} or set(out.assignments) <= {z for z, c in a.items() if depot_link not in c.links}
    affected = {z for z, c in a.items() if depot_link in c.links}
    assert affected and all(out.unrepaired[z] == "unreachable" for z in affected)


def test_idle_units_are_not_reallocated_to_zones_plan_a_never_served():
    a = plan(G0, PLAN_A_ZONES)                                                      # Seepz (1 unit, 14.1 min) was never served
    out = RP.repair_plan_a(W, sc(T=15), a, DEMAND, CAP)
    assert out.idle_units >= units_needed(DEMAND["zone_seepz"], CAP)                # capacity exists, and it stays unused
    assert "zone_seepz" not in out.assignments and out.zone_states["zone_seepz"] == "unserved_capacity"
    assert "zone_seepz" in out.reachable_unserved_zones
    assert out.reachable_unserved_demand == sum(DEMAND[z] for z in out.reachable_unserved_zones)


def test_reachable_but_unserved_demand_is_reported_and_states_use_the_existing_vocabulary():
    a = plan(G0, PLAN_A_ZONES)
    out = RP.repair_plan_a(W, sc(T=15), a, DEMAND, CAP)
    assert set(out.zone_states) == set(NODE) and set(out.zone_states.values()) <= set(G.ZONE_STATES)
    assert out.zone_states["zone_chakala"] == "over_time_limit"                     # 15.4 min after the first failure, over T=15
    assert out.reachable_unserved_zones == tuple(sorted(z for z, s in out.zone_states.items() if s == "unserved_capacity"))


def test_units_are_never_split_or_added_and_idle_is_the_difference():
    for T in (15, 20, 30):
        out = RP.repair_plan_a(W, sc(T=T), plan(G0, PLAN_A_ZONES), DEMAND, CAP)
        assert out.units_held == sum(need(z) for z in out.assignments)
        assert out.idle_units == out.units_available - out.units_held >= 0


def test_only_the_first_failure_is_used_the_second_is_ignored_here():
    a = plan(G0, PLAN_A_ZONES)
    two = RP.repair_plan_a(W, sc(FIRST, SECOND), a, DEMAND, CAP)
    one = RP.repair_plan_a(W, sc(FIRST, None), a, DEMAND, CAP)
    assert two.assignments == one.assignments and two.zone_states == one.zone_states


# ----------------------------------------------------------------------------- tie-break and the routing primitive
def _square():
    g = nx.Graph()
    for u, v, w in (("D", "B", 1.0), ("D", "C", 1.0), ("B", "T", 1.0), ("C", "T", 1.0), ("D", "T", 5.0)):
        g.add_edge(u, v, w=w, link_id=f"{u}{v}")
    return g


def test_equal_length_routes_pick_the_lexicographically_smallest_node_sequence():
    route, minutes = RP.shortest_route(_square(), "D", "T", 10)
    assert route == ("D", "B", "T") and minutes == pytest.approx(2.0)


def test_floating_point_near_ties_are_still_ties():
    g = nx.Graph()
    for u, v, w in (("D", "A", 0.1), ("A", "T", 0.2), ("D", "B", 0.3), ("B", "T", 0.0)):      # 0.1+0.2 != 0.3 in floats
        g.add_edge(u, v, w=w, link_id=f"{u}{v}")
    assert 0.1 + 0.2 != 0.3
    assert RP.shortest_route(g, "D", "T", 10)[0] == ("D", "A", "T")                           # smaller node sequence wins the tie


def test_shortest_route_reports_unreachable_and_over_time_limit():
    g = _square()
    assert RP.shortest_route(g, "D", "T", 1.5) == (None, "over_time_limit")
    g.add_node("Z")
    assert RP.shortest_route(g, "D", "Z", 10) == (None, "unreachable")


# ------------------------------------------- recomputed, not hardcoded: oracle over every candidate failure link
CANDIDATES = sorted(l.link_id for l in C.routing_links(W) if l.kind == "existing" and DEP not in (l.a, l.b))


@pytest.mark.parametrize("failed", CANDIDATES)
def test_repair_matches_an_independent_oracle_for_every_candidate_first_failure(failed):
    g1 = graph([failed])
    reachable = [z for z in NODE if nx.has_path(g1, DEP, NODE[z])]
    a = plan(graph([]), list(NODE))
    out = RP.repair_plan_a(W, sc(failed, None, T=10_000, units=100), a, DEMAND, CAP)
    affected = {z for z, c in a.items() if failed in c.links}
    for z in NODE:
        if z in affected:
            if z in reachable:
                assert out.origin[z] == "repaired" and failed not in out.assignments[z].links
                assert out.assignments[z].minutes == pytest.approx(nx.shortest_path_length(g1, DEP, NODE[z], weight="w"))
            else:
                assert out.unrepaired[z] == "unreachable"
        else:
            assert out.assignments[z] is a[z] and out.origin[z] == "preserved"


# ---------------------------------------------------------- works with the V1-V6 checks (still no plan builder)
def test_the_repaired_plan_feeds_the_sequence_checks():
    a = plan(G0, PLAN_A_ZONES)
    out = RP.repair_plan_a(W, sc(T=20), a, DEMAND, CAP)
    r = {c.check: c for c in S.evaluate_sequence(W, sc(T=20), a, out.assignments, {"part1": "solved_optimal"}).checks}
    assert [r[c].status for c in S.CHECKS] == ["pass"] * 6
    low = RP.repair_plan_a(W, sc(T=15), a, DEMAND, CAP)
    rep = S.evaluate_sequence(W, sc(T=15), a, low.assignments, {"part1": "solved_optimal"})
    assert rep.verdict == "Sequence not realised — Bridge 2 does not invalidate any Adapted Plan A assignment"


# ------------------------------------------------------------------------------------------ guards and labelling
def test_inputs_are_validated_and_not_mutated():
    a = plan(G0, PLAN_A_ZONES)
    snapshot = dict(a)
    RP.repair_plan_a(W, sc(), a, DEMAND, CAP)
    assert a == snapshot
    with pytest.raises(ValueError):
        RP.repair_plan_a(W, sc(FIRST, None).__class__(60, 10, 20, False, ()), a, DEMAND, CAP)      # no failure named
    with pytest.raises(ValueError):
        RP.repair_plan_a(W, G.main_grid()[0], a, DEMAND, CAP)                                       # Family 1 scenario
    with pytest.raises(ValueError):
        RP.repair_plan_a(W, sc(), a, {k: v for k, v in DEMAND.items() if k != "zone_seepz"}, CAP)   # demand missing a zone
    with pytest.raises(ValueError):
        RP.repair_plan_a(W, sc(), {"zone_nowhere": a["zone_subway"]}, DEMAND, CAP)                  # unknown zone
    with pytest.raises(ValueError):
        RP.repair_plan_a(W, sc(units=5), a, DEMAND, CAP)                                            # Plan A holds 10 units, only 5
    with pytest.raises(ValueError):
        RP.repair_plan_a(W, sc(), a, DEMAND, 0)
    with pytest.raises(ValueError):
        RP.repair_plan_a(W, sc(T=1), plan(G0, ["zone_saki_naka"]), DEMAND, CAP)                   # unaffected route (2.8 min) exceeds T=1: Plan A not valid


def test_report_is_labelled_synthetic_deck_scenario_and_json_serialisable():
    d = RP.repair_plan_a(W, sc(T=15), plan(G0, PLAN_A_ZONES), DEMAND, CAP).as_dict()
    assert d["family"] == "F2" and d["label"] == "SYNTHETIC DECK SCENARIO" and d["rule"] == "R-A"
    assert d["failure_event"] == "failure_1" and d["failure_link"] == FIRST
    json.dumps(d)


def test_the_module_hardcodes_no_link_id_calls_no_solver_and_stays_in_scope():
    src = (ROOT / "src/floodops/stage4/repair.py").read_text()
    tree = ast.parse(src)
    strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not (strings & {l.link_id for l in W.links}) and not any(s.startswith("bridge_") for s in strings)
    imported = {(n.module or "") + "." + a.name if isinstance(n, ast.ImportFrom) else a.name
                for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    assert not [i for i in imported if any(f in i for f in ("runner", "optimization", "demo", "grid_g2", "simulator"))]
    assert "solve" not in {i.split(".")[-1] for i in imported}                      # no solver
    assert "solve(" not in src
