import random
import pytest
from floodops.stage4 import grid as G, allocation as A, runner as RN
from floodops.stage4.allocation import Candidate


def cand(z, minutes=5.0, links=("l1",)):
    return Candidate(z, ("depot", z), frozenset(links), minutes)


# ---- allocation rule: pooling yes, splitting no ------------------------------------------------
def test_units_pool_to_serve_one_zone():
    c = 10.0                                           # one unit = 10 demand points
    demand = {"a": 25.0}                               # needs ceil(25/10) = 3 units
    assert A.units_needed(25.0, c) == 3
    st, ch = A.solve({"a": [cand("a")]}, demand, c, units=3)
    assert st == "solved_optimal" and set(ch) == {"a"}
    st, ch = A.solve({"a": [cand("a")]}, demand, c, units=2)      # 2 pooled units are not enough: all-or-nothing
    assert ch == {}


def test_a_unit_is_never_split_across_zones():
    c = 10.0
    demand = {"a": 4.0, "b": 4.0}                      # each needs 1 whole unit although 4 < 10
    st, ch = A.solve({"a": [cand("a")], "b": [cand("b")]}, demand, c, units=1)
    assert len(ch) == 1                                # 8 points of demand would fit in one unit's capacity, but a unit is indivisible
    st, ch = A.solve({"a": [cand("a")], "b": [cand("b")]}, demand, c, units=2)
    assert set(ch) == {"a", "b"}


def test_cpsat_matches_the_brute_force_oracle_on_random_instances():
    rnd = random.Random(7)
    for _ in range(40):
        zs = [f"z{i}" for i in range(rnd.randint(2, 5))]
        demand = {z: round(rnd.uniform(5, 100), 2) for z in zs}
        cands = {z: [cand(z, rnd.uniform(1, 20), links=tuple(rnd.sample(["l1", "l2", "l3", "l4"], rnd.randint(1, 3))))
                     for _ in range(rnd.randint(1, 3))] for z in zs}
        for i, z in enumerate(zs):                      # distinct routes so exposure can key on (zone, route)
            cands[z] = [Candidate(z, ("depot", f"{z}_{j}", z), cd.links, cd.minutes) for j, cd in enumerate(cands[z])]
        expo = {(z, cd.route): 4 - len(cd.links) for z, cs in cands.items() for cd in cs}
        c, units = rnd.uniform(15, 40), rnd.randint(2, 9)
        for kw in ({}, dict(exposure=expo), dict(exposure=expo, min_cents=int(0.3 * sum(demand.values()) * 100))):
            st, ch = A.solve(cands, demand, c, units, **kw)
            best = A.brute_force(cands, demand, c, units, **kw)
            if best is None:
                assert ch == {} or st == "solver_failure"
            else:
                assert st == "solved_optimal" and A.plan_key(ch, demand, c, kw.get("exposure")) == best


# ---- runner: closures, time limit, statuses ---------------------------------------------------
@pytest.fixture(scope="module")
def R():
    return RN.Runner()


def test_depot_isolation_is_detected_before_the_solver_is_called(R, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("solver must not be invoked for a depot-isolated run")
    monkeypatch.setattr(RN, "solve", boom)
    row = R.run(G.Scenario(60, 0.3, "binary", 10, 20))
    assert row["depot_isolated"] is True
    assert row["part1"]["status"] == row["part2"]["status"] == "no_access"
    # revised: a run-level no_access is NOT a tie. A is a valid 0.0; Metric B is undefined; the comparison is not_comparable.
    assert row["part1"]["A"] == 0.0 and row["part1"]["B"] is None and row["part2"]["B"] is None
    assert row["comparison"]["outcome"] == "not_comparable"


def test_connected_depot_with_a_cut_off_zone_is_not_no_access(R):
    row = R.run(G.Scenario(30, 0.75, "binary", 10, 20))
    assert row["depot_isolated"] is False
    assert row["zone_states"]["zone_subway"] == "unreachable"          # zone-level, not depot-wide
    assert row["part1"]["status"] in ("solved_optimal", "solved_feasible")


def test_service_time_limit_really_excludes_zones(R):
    # T=8 is OUTSIDE the approved grid; used only to prove the limit is applied (Chakala is ~9.1 min from the depot)
    long_t = R.run(G.Scenario(30, 0.75, "binary", 15, 30))
    short_t = R.run(G.Scenario(30, 0.75, "binary", 15, 8))
    assert short_t["zone_states"]["zone_chakala"] == "over_time_limit"
    assert long_t["zone_states"]["zone_chakala"] == "eligible"
    assert short_t["part1"]["A"] < long_t["part1"]["A"]


def test_graded_slowdown_lengthens_travel_times_and_can_trip_the_limit(R):
    # at 30 mm/hr zone_marol depth is 0.57 m; d_block 0.75, graded-0.33 => d_free 0.2475: links slowed, not closed
    sc_b, sc_g = G.Scenario(30, 0.75, "binary", 10, 30), G.Scenario(30, 0.75, "graded-0.33", 10, 30)
    rb, rg = R.run(sc_b), R.run(sc_g)
    assert rg["slowed_links"] and not rb["slowed_links"]
    assert rg["closed_links"] == rb["closed_links"]                    # same closures, only speeds differ
    tight = R.run(G.Scenario(30, 0.75, "graded-0.33", 10, 8))
    assert tight["zone_states"]["zone_marol"] in ("over_time_limit", "eligible")
    assert sum(1 for v in tight["zone_states"].values() if v == "over_time_limit") >= \
           sum(1 for v in R.run(G.Scenario(30, 0.75, "binary", 10, 8))["zone_states"].values() if v == "over_time_limit")


def test_solver_failure_is_stored_not_scored_as_zero(R, monkeypatch):
    monkeypatch.setattr(RN, "solve", lambda *a, **k: ("solver_failure", {}))
    row = R.run(G.Scenario(30, 0.75, "binary", 10, 20))
    assert row["part1"]["status"] == "solver_failure" and row["part1"]["A"] is None
    assert row["comparison"]["outcome"] == "not_comparable"


def test_part2_is_never_worse_on_B_and_respects_the_A_loss_limit(R):
    for sc in (G.Scenario(30, 0.75, "binary", 10, 20), G.Scenario(30, 0.75, "graded-0.67", 15, 30)):
        row = R.run(sc)
        assert row["part2"]["B"] >= row["part1"]["B"] - 1e-9
        assert row["comparison"]["A_diff_pp"] >= -G.LOSS_LIMIT_PP - 1e-9


def test_stress_library_is_16_routing_links_minus_flood_closed(R):
    row = R.run(G.Scenario(30, 0.75, "binary", 10, 20))
    assert row["stress_library_size"] == 16 - len(row["closed_links"])  # 14 existing + 2 synthetic detours
    assert row["stress"]["cases_evaluated"] == row["stress_library_size"] and row["stress"]["excluded"] == []


def test_a_broken_route_lowers_coverage_it_is_not_excluded(R):
    row = R.run(G.Scenario(30, 0.75, "binary", 10, 20))
    assert row["part1"]["B"] < row["part1"]["A"]                       # stress cases cost coverage; none dropped
    assert row["stress"]["excluded"] == []


def test_technical_failure_excludes_the_case_for_both_plans(R):
    R._d = {"a": 10.0, "b": 10.0}
    ch = {"a": Candidate("a", ("d", "a"), frozenset({"bridge_1"}), 1.0)}
    ch2 = {"a": Candidate("a", ("d", "a"), frozenset({"NOT_A_LINK"}), 1.0)}     # injected inconsistency in part2's plan
    valid = {"bridge_1", "bridge_2"}
    cov, excl = R._stress({"part1": ch, "part2": ch2}, ["bridge_1", "bridge_2"], 2000, valid)
    assert len(cov["part1"]) == len(cov["part2"]) == 0 and len(excl) == 2        # dropped for BOTH, with reasons
    assert all("unknown link" in r for _, r in excl)


def test_depot_exempt_is_a_flagged_diagnostic_only(R):
    row = R.run(G.Scenario(60, 0.3, "binary", 10, 20), depot_access_exempt=True)
    assert row["depot_access_exempt"] is True
    assert R.run(G.Scenario(60, 0.3, "binary", 10, 20))["depot_access_exempt"] is False
