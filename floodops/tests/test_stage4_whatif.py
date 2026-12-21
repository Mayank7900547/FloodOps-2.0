"""Stage 4: tests for the HYPOTHETICAL what-if engine (whatif.py).

The solver of record (staged CP-SAT) is checked against an independent brute-force oracle on random instances, including ties.
No experimental outcome is asserted: the concrete scenario below is the user's own illustration, and its result is checked
against the oracle, not against a hand-picked expected plan.
"""
import ast
import json
import random
from pathlib import Path
import pytest
from floodops.stage4 import whatif as W

SRC = Path(__file__).resolve().parents[1] / "src" / "floodops" / "stage4" / "whatif.py"


def Z(name, people, units, minutes, note=""):
    return W.WhatIfZone(name, people, units, minutes, note)


def scen(zones, units, T=20.0, label=""):
    return W.WhatIfScenario(tuple(zones), units, T, label)


def example(units=50, b_units=30):
    """The user's illustration: A = 46 people, 20 units, 15 min; B = 37 people, b_units units, 18 min; limit 20 min."""
    return scen([Z("Zone A", 46, 20, 15, "ambulances"), Z("Zone B", 37, b_units, 18, "fire brigades")], units)


# ------------------------------------------------------------------------------------------------ agreement with the oracle
def random_scenario(rnd, n):
    zones = [Z(f"z{i}", rnd.randint(0, 40), rnd.randint(1, 8), rnd.choice([5, 10, 12.5, 15, 18, 20, 25]), "") for i in range(n)]
    return scen(zones, rnd.randint(0, 20), rnd.choice([15.0, 20.0, 30.0]))


def test_solver_matches_the_brute_force_oracle_on_random_scenarios():
    rnd = random.Random(7)
    for _ in range(150):
        s = random_scenario(rnd, rnd.randint(1, 9))
        r = W.solve_whatif(s)
        best = W.brute_force(s)
        assert set(r.served) == (best[1] if best else set())
        assert r.status in ("solved_optimal", "solved_feasible")


def test_ties_are_broken_by_name_order_and_the_oracle_agrees():
    s = scen([Z("b", 10, 5, 10), Z("a", 10, 5, 10), Z("c", 10, 5, 10)], 5)       # three identical zones, room for one
    assert W.solve_whatif(s).served == ("a",) and W.brute_force(s)[1] == {"a"}


def test_a_forced_in_zone_matches_the_oracle():
    rnd = random.Random(11)
    for _ in range(40):
        s = random_scenario(rnd, rnd.randint(2, 8))
        r = W.solve_whatif(s)
        for name, alt in r.alternatives.items():
            best = W.brute_force(s, force_in=name)
            assert best is not None and alt["people_saved"] == best[0][0] and set(alt["zones"]) == best[1]


# ------------------------------------------------------------------------------------------------ the decision rule, step by step
def test_people_come_first_then_minutes_then_units():
    # more people beats everything else
    s = scen([Z("fast", 10, 1, 1), Z("big", 30, 9, 19)], 9)
    assert W.solve_whatif(s).served == ("big",)
    # equal people: fewer minutes wins even with more units
    s = scen([Z("near", 20, 6, 5), Z("far", 20, 2, 15)], 6)
    assert W.solve_whatif(s).served == ("near",)
    # equal people and minutes: fewer units wins
    s = scen([Z("lean", 20, 2, 10), Z("heavy", 20, 6, 10)], 6)
    assert W.solve_whatif(s).served == ("lean",)


def test_a_zone_is_served_whole_or_not_at_all_and_never_exceeds_the_pool():
    rnd = random.Random(3)
    for _ in range(60):
        s = random_scenario(rnd, rnd.randint(1, 8))
        r = W.solve_whatif(s)
        by = {z.name: z for z in s.zones}
        assert sum(by[n].units_needed for n in r.served) == r.units_used <= s.units_available
        assert r.units_idle == s.units_available - r.units_used
        assert r.people_saved + r.people_left == r.people_total


def test_zones_over_the_time_limit_or_bigger_than_the_pool_are_never_served():
    s = scen([Z("slow", 99, 1, 25), Z("huge", 99, 11, 5), Z("ok", 5, 1, 5)], 10, 20)
    r = W.solve_whatif(s)
    assert r.served == ("ok",) and r.zone_state["slow"] == "over_time_limit" and r.zone_state["huge"] == "needs_more_units_than_the_pool"
    assert "over the 20 min limit" in r.why["slow"] and "whole pool is 10" in r.why["huge"]


def test_a_zone_exactly_at_the_time_limit_is_eligible():
    assert W.solve_whatif(scen([Z("edge", 5, 1, 20)], 1, 20)).served == ("edge",)


def test_nothing_eligible_gives_an_empty_plan_not_an_error():
    r = W.solve_whatif(scen([Z("slow", 5, 1, 99)], 5, 20))
    assert r.served == () and r.people_saved == 0 and r.people_left == 5 and r.units_idle == 5 and r.status == "solved_optimal"


def test_zero_pool_serves_nobody():
    r = W.solve_whatif(example(units=0))
    assert r.served == () and all(s == "needs_more_units_than_the_pool" for s in r.zone_state.values())


# ------------------------------------------------------------------------------------------------ explanation and what-if comparison
def test_every_zone_has_a_reason_and_unserved_eligible_zones_report_the_best_plan_including_them():
    r = W.solve_whatif(example(units=30))                   # the pool cannot hold both A (20 units) and B (30 units)
    assert set(r.why) == {"Zone A", "Zone B"}
    assert r.served == ("Zone A",) and r.zone_state["Zone B"] == "not_chosen"
    alt = r.alternatives["Zone B"]
    assert alt["people_saved"] == 37 and alt["zones"] == ["Zone B"] and "saves 37 people" in r.why["Zone B"]


def test_the_users_illustration_with_enough_units_serves_both():
    r = W.solve_whatif(example(units=50))
    assert r.served == ("Zone A", "Zone B") and r.people_saved == 83 and r.units_used == 50


def test_adding_units_needed_in_one_zone_is_reported_as_a_change():
    before, after = W.solve_whatif(example(units=50, b_units=30)), W.solve_whatif(example(units=50, b_units=40))
    ch = W.what_changed(before, after)
    assert ch["dropped"] == ["Zone B"] and ch["people_saved_change"] == -37 and ch["units_used_change"] == -30
    assert "Zone B is no longer served" in ch["summary"]
    same = W.what_changed(before, before)
    assert same["summary"] == "the same zones are served" and same["people_saved_change"] == 0


def test_notes_are_display_only_and_do_not_change_the_decision():
    a = W.solve_whatif(example())
    s = example()
    plain = scen([Z(z.name, z.people, z.units_needed, z.minutes, "") for z in s.zones], s.units_available)
    assert W.solve_whatif(plain).served == a.served and W.solve_whatif(plain).units_used == a.units_used


def test_results_are_deterministic_and_json_serialisable_and_labelled():
    r1, r2 = W.solve_whatif(example(units=30)), W.solve_whatif(example(units=30))
    assert r1 == r2
    d = r1.as_dict()
    json.dumps(d)
    assert d["label"] == "HYPOTHETICAL (user-entered scenario)" and "nothing here is predicted or real" in d["note"]
    assert d["rule"][0] == "maximize people saved" and d["people"]["saved"] == r1.people_saved


def test_from_dict_round_trips_and_refuses_incomplete_input():
    s = example()
    d = dict(label="x", units_available=50, time_limit_min=20,
             zones=[dict(name=z.name, people=z.people, units_needed=z.units_needed, minutes=z.minutes, note=z.note) for z in s.zones])
    assert W.from_dict(d).zones == W.WhatIfScenario(s.zones, 50, 20, "x").zones
    with pytest.raises(W.ScenarioError):
        W.from_dict(dict(units_available=1, time_limit_min=5))
    with pytest.raises(W.ScenarioError):
        W.from_dict(dict(units_available=1, time_limit_min=5, zones=[dict(name="a")]))


# ------------------------------------------------------------------------------------------------ validation
@pytest.mark.parametrize("bad", [
    scen([], 5),
    scen([Z("a", 1, 1, 1), Z("a", 1, 1, 1)], 5),
    scen([Z("", 1, 1, 1)], 5),
    scen([Z("a", -1, 1, 1)], 5),
    scen([Z("a", 1, 0, 1)], 5),
    scen([Z("a", 1.5, 1, 1)], 5),
    scen([Z("a", 1, 1, -1)], 5),
    scen([Z("a", 1, 1, float("nan"))], 5),
    scen([Z("a", 1, 1, 1)], -1),
    scen([Z("a", 1, 1, 1)], 5, 0),
    scen([Z("a", True, 1, 1)], 5),
    scen([Z(f"z{i}", 1, 1, 1) for i in range(W.MAX_ZONES + 1)], 5),
])
def test_invalid_scenarios_are_refused(bad):
    with pytest.raises(W.ScenarioError):
        W.solve_whatif(bad)


def test_the_maximum_number_of_zones_is_accepted():
    rnd = random.Random(5)
    s = scen([Z(f"z{i:02d}", rnd.randint(1, 30), rnd.randint(1, 5), 10) for i in range(W.MAX_ZONES)], 40)
    r = W.solve_whatif(s)
    assert r.units_used <= 40 and r.status in ("solved_optimal", "solved_feasible")


# ------------------------------------------------------------------------------------------------ boundaries
def test_the_what_if_engine_imports_no_planner_world_or_state():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            names |= set((n.module or "").split(".")) | {a.name for a in n.names}
        elif isinstance(n, ast.Import):
            names |= {p for a in n.names for p in a.name.split(".")}
    for banned in ("planning", "repair", "response", "allocation", "robust", "closure", "operational_state", "runner", "world",
                   "stress_eval", "family2"):
        assert banned not in names, banned


def test_the_source_labels_inputs_as_hypothetical():
    text = SRC.read_text(encoding="utf-8")
    assert "HYPOTHETICAL" in text and "entered by the user" in text
