"""Two-fleet allocation engine (HYPOTHETICAL inputs; prototype). The engine searches every combination; these tests check it against an
independent pure-Python oracle on random scenarios, check every ledger number, and check that each generated explanation is true by
re-solving the scenario the way the explanation claims."""
import ast
import json
import pathlib
import random
from itertools import product

import pytest

from floodops.stage4 import fleetplan as FP

ROOT = pathlib.Path(__file__).resolve().parents[1]
NAMES = ["Z1", "Z2", "Z3", "Z4", "Z5", "Z6"]


def sc(zones, fleets=(("ambulances", 40), ("fire_brigades", 60)), t=20, label="t"):
    return FP.Scenario(fleets=tuple(fleets), time_limit_min=t, label=label,
                       zones=tuple(FP.Zone(n, p, tuple(nd)[:len(fleets)], m) for n, p, nd, m in zones))


def oracle(s):
    """Independent: plain itertools over the zones in listed order; returns (people, minutes100, vehicles, weight) of the best plan."""
    el = [z for z in s.zones if FP.eligibility(s)[z.name] is None]
    n = len(el)
    best = None
    for pick in product((0, 1), repeat=n):
        ch = [z for z, p in zip(el, pick) if p]
        if any(sum(z.needs[j] for z in ch) > s.fleets[j][1] for j in range(len(s.fleets))):
            continue
        k = (sum(z.people for z in ch), -sum(int(round(z.minutes * 100)) for z in ch), -sum(sum(z.needs) for z in ch),
             sum(p << (n - 1 - i) for i, p in enumerate(pick)))
        if best is None or k > best:
            best = k
    return best


def key_of(s, res):
    el = [z for z in s.zones if FP.eligibility(s)[z.name] is None]
    ch = set(res["chosen"]["zones"])
    return (res["chosen"]["people_saved"], -sum(int(round(z.minutes * 100)) for z in s.zones if z.name in ch),
            -res["chosen"]["vehicles_total"], sum((1 if z.name in ch else 0) << (len(el) - 1 - i) for i, z in enumerate(el)))


def rand_scenario(rng, n=None, fleets=2):
    n = n or rng.randint(1, 8)
    fl = tuple((f"f{j}", rng.randint(0, 25)) for j in range(fleets))
    zs = [(f"Z{i}", rng.randint(0, 60), [rng.randint(0, 12) for _ in range(fleets)], rng.choice([5, 10, 12.5, 15, 20, 25])) for i in range(n)]
    return sc(zs, fl, rng.choice([15, 20]))


# ------------------------------------------------------------------------------------------------ correctness
def test_matches_independent_oracle_on_random_scenarios():
    rng = random.Random(7)
    for _ in range(300):
        s = rand_scenario(rng, fleets=rng.choice([1, 2, 3]))
        r = FP.solve(s)
        assert r["status"] == "solved_optimal"
        assert key_of(s, r) == oracle(s)


def test_cp_sat_agrees_with_the_exhaustive_search():
    rng = random.Random(11)
    for _ in range(40):
        s = rand_scenario(rng)
        el = [z for z in s.zones if FP.eligibility(s)[z.name] is None]
        r = FP.solve(s)
        assert FP._cp_sat_key(el, s.fleets) == key_of(s, r)


def test_ranking_is_sorted_unique_and_starts_with_the_chosen_plan():
    rng = random.Random(3)
    for _ in range(60):
        s = rand_scenario(rng)
        r = FP.solve(s)
        rk = r["ranking"]
        assert rk[0]["zones"] == r["chosen"]["zones"] and rk[0]["people_gap"] == 0
        assert [x["rank"] for x in rk] == list(range(1, len(rk) + 1))
        assert len({tuple(x["zones"]) for x in rk}) == len(rk)
        assert all(rk[i]["people_saved"] >= rk[i + 1]["people_saved"] for i in range(len(rk) - 1))
        assert len(rk) == min(FP.TOP_K, r["search"]["feasible_combinations"])


def test_search_counts():
    s = sc([("A", 5, (1, 1), 10), ("B", 5, (1, 1), 10), ("C", 5, (99, 0), 10), ("D", 5, (1, 1), 99)])
    r = FP.solve(s)
    assert r["search"]["eligible_zones"] == 2 and r["search"]["combinations_checked"] == 4 and r["search"]["feasible_combinations"] == 4


def test_empty_choice_when_nothing_fits():
    r = FP.solve(sc([("A", 9, (50, 0), 10), ("B", 9, (1, 1), 30)]))
    assert r["chosen"]["zones"] == [] and r["chosen"]["people_saved"] == 0 and r["chosen"]["minutes_avg"] is None
    assert [z["state"] for z in r["zones"]] == ["needs_more_than_the_fleet", "over_time_limit"]


# ------------------------------------------------------------------------------------------------ the rule, level by level
def test_rule_people_first():
    r = FP.solve(sc([("A", 10, (20, 0), 5), ("B", 6, (10, 0), 5), ("C", 6, (10, 0), 5)], (("a", 20),)))
    assert r["chosen"]["zones"] == ["B", "C"] and r["chosen"]["people_saved"] == 12


def test_rule_minutes_second():
    r = FP.solve(sc([("A", 10, (5, 0), 15), ("B", 10, (5, 0), 9)], (("a", 5),)))
    assert r["chosen"]["zones"] == ["B"]


def test_rule_vehicles_third():
    r = FP.solve(sc([("A", 10, (6, 0), 10), ("B", 10, (4, 0), 10)], (("a", 6),)))
    assert r["chosen"]["zones"] == ["B"]


def test_rule_listed_order_last():
    r = FP.solve(sc([("A", 10, (5, 0), 10), ("B", 10, (5, 0), 10)], (("a", 5),)))
    assert r["chosen"]["zones"] == ["A"]


def test_two_fleets_are_separate_pools():
    # 10 ambulances cannot cover for fire brigades
    r = FP.solve(sc([("A", 10, (0, 8), 10), ("B", 7, (9, 0), 10)], (("amb", 10), ("fb", 5))))
    assert r["chosen"]["zones"] == ["B"] and r["zones"][0]["state"] == "needs_more_than_the_fleet"
    assert "fb" in r["zones"][0]["why"]


def test_time_limit_is_inclusive():
    r = FP.solve(sc([("A", 5, (1, 1), 20.0), ("B", 5, (1, 1), 20.01)], t=20))
    assert r["zones"][0]["state"] == "served" and r["zones"][1]["state"] == "over_time_limit"


# ------------------------------------------------------------------------------------------------ the ledger
def test_ledger_arithmetic():
    rng = random.Random(5)
    for _ in range(80):
        s = rand_scenario(rng)
        r = FP.solve(s)
        for j, L in enumerate(r["ledger"]):
            served = [z for z in s.zones if z.name in r["chosen"]["zones"]]
            assert L["allocated"] == sum(z.needs[j] for z in served) == r["chosen"]["vehicles"][L["fleet"]]
            assert L["remaining"] == L["available"] - L["allocated"] >= 0
            assert L["requested_all"] == sum(z.needs[j] for z in s.zones)
            assert L["shortfall"] == max(0, L["requested_all"] - L["available"])
            assert L["request_exceeds_fleet"] == (L["shortfall"] > 0)
            assert L["utilization"] == (L["allocated"] / L["available"] if L["available"] else None)


def test_infeasible_request_is_flagged_not_silently_allocated():
    r = FP.solve(sc([("A", 10, (30, 0), 10), ("B", 10, (30, 0), 10)], (("amb", 40),)))
    assert r["ledger"][0]["request_exceeds_fleet"] and r["ledger"][0]["shortfall"] == 20 and not r["request_fully_met"]
    assert r["ledger"][0]["allocated"] <= 40


def test_zero_size_fleet_has_no_utilization():
    r = FP.solve(sc([("A", 1, (0, 0), 5)], (("amb", 0), ("fb", 3))))
    assert r["ledger"][0]["utilization"] is None and r["chosen"]["zones"] == ["A"]


# ------------------------------------------------------------------------------------------------ the explanation is true
def facts(r, topic):
    return [f for f in r["explanation"] if f["topic"] == topic]


def test_marginal_claims_are_true_when_re_solved():
    rng = random.Random(21)
    checked = 0
    for _ in range(120):
        s = rand_scenario(rng)
        r = FP.solve(s)
        for f in facts(r, "marginal"):
            j = [fl[0] for fl in s.fleets].index(f["fleet"])
            d = f["data"]
            if d["extra"]:
                bigger = FP.Scenario(tuple((n, a + (d["extra"] if k == j else 0)) for k, (n, a) in enumerate(s.fleets)), s.zones, s.time_limit_min)
                smaller = FP.Scenario(tuple((n, a + (d["extra"] - 1 if k == j else 0)) for k, (n, a) in enumerate(s.fleets)), s.zones, s.time_limit_min)
                assert FP.solve(bigger)["chosen"]["people_saved"] == r["chosen"]["people_saved"] + d["gain"]
                assert FP.solve(smaller)["chosen"]["people_saved"] == r["chosen"]["people_saved"]     # the FIRST gain
                checked += 1
            else:
                big = FP.Scenario(tuple((n, a + (FP.MAX_EXTRA_SEARCH if k == j else 0)) for k, (n, a) in enumerate(s.fleets)), s.zones, s.time_limit_min)
                assert FP.solve(big)["chosen"]["people_saved"] == r["chosen"]["people_saved"]
    assert checked > 10


def test_not_chosen_alternative_is_the_best_plan_including_that_zone():
    rng = random.Random(33)
    seen = 0
    for _ in range(120):
        s = rand_scenario(rng)
        r = FP.solve(s)
        for z in r["zones"]:
            if z["state"] != "not_chosen" or z["alternative"] is None:
                continue
            forced = [q for q in s.zones if q.name == z["name"]]
            # independent: best people over subsets that contain the zone
            el = [q for q in s.zones if FP.eligibility(s)[q.name] is None]
            best = None
            for pick in product((0, 1), repeat=len(el)):
                ch = [q for q, p in zip(el, pick) if p]
                if z["name"] not in [q.name for q in ch]:
                    continue
                if any(sum(q.needs[j] for q in ch) > s.fleets[j][1] for j in range(len(s.fleets))):
                    continue
                v = sum(q.people for q in ch)
                best = v if best is None else max(best, v)
            assert best == z["alternative"]["people_saved"]
            assert z["alternative"]["people_gap"] == r["chosen"]["people_saved"] - best >= 0
            seen += 1
    assert seen > 20


def test_every_unserved_zone_has_a_fact_and_objective_fact_numbers_match():
    rng = random.Random(44)
    for _ in range(60):
        s = rand_scenario(rng)
        r = FP.solve(s)
        unserved = [z["name"] for z in r["zones"] if z["state"] != "served"]
        assert sorted(f["zone"] for f in facts(r, "zone")) == sorted(unserved)
        o = facts(r, "objective")[0]
        assert o["data"] == dict(saved=r["chosen"]["people_saved"], total=r["chosen"]["people_total"])
        assert str(o["data"]["saved"]) in o["text"] and str(o["data"]["total"]) in o["text"]


def test_blocked_fleet_fact_names_only_zones_that_really_do_not_fit():
    s = sc([("A", 50, (30, 0), 10), ("B", 20, (12, 0), 10), ("C", 5, (5, 0), 10)], (("amb", 40),))
    r = FP.solve(s)
    for f in facts(r, "fleet"):
        for name in f["data"]["blocked"]:
            z = next(q for q in s.zones if q.name == name)
            assert z.needs[0] > r["ledger"][0]["remaining"]


# ------------------------------------------------------------------------------------------------ presets
def run_presets():
    return {p["key"]: FP.solve(FP.preset_scenario(p, NAMES)) for p in FP.PRESETS}


def test_there_are_six_presets_over_six_zones():
    assert [p["key"] for p in FP.PRESETS] == ["S1", "S2", "S3", "S4", "S5", "S6"]
    assert all(len(p["rows"]) == 6 for p in FP.PRESETS)
    assert [p["title"] for p in FP.PRESETS] == ["Localized flooding", "Two-zone emergency", "Multi-zone escalation", "Hospital access disruption", "High-demand rescue", "Citywide emergency"]


def test_presets_all_solve_and_are_labelled_hypothetical():
    for k, r in run_presets().items():
        assert r["status"] == "solved_optimal" and r["label"].startswith("HYPOTHETICAL"), k


def test_preset_qualities_the_descriptions_promise():
    R = run_presets()
    assert R["S1"]["request_fully_met"] and len(R["S1"]["chosen"]["zones"]) == 6
    assert R["S2"]["request_fully_met"] and {L["fleet"] for L in R["S2"]["ledger"] if L["allocated"]} == {"ambulances", "fire_brigades"}
    amb = next(L for L in R["S3"]["ledger"] if L["fleet"] == "ambulances")
    fb = next(L for L in R["S3"]["ledger"] if L["fleet"] == "fire_brigades")
    assert amb["request_exceeds_fleet"] and not fb["request_exceeds_fleet"] and len(R["S3"]["chosen"]["zones"]) == 5
    assert [z["name"] for z in R["S4"]["zones"] if z["state"] == "over_time_limit"] == ["Z2", "Z4"]
    fb5 = next(L for L in R["S5"]["ledger"] if L["fleet"] == "fire_brigades")
    amb5 = next(L for L in R["S5"]["ledger"] if L["fleet"] == "ambulances")
    assert fb5["request_exceeds_fleet"] and not amb5["request_exceeds_fleet"]
    assert all(L["request_exceeds_fleet"] for L in R["S6"]["ledger"])


def test_preset_needs_one_name_per_row():
    with pytest.raises(FP.ScenarioError):
        FP.preset_scenario(FP.PRESETS[0], ["Z1"])


# ------------------------------------------------------------------------------------------------ input handling
GOOD = {"label": "x", "fleets": {"ambulances": 5, "fire_brigades": 7}, "time_limit_min": 20,
        "zones": [{"name": "A", "people": 4, "needs": {"ambulances": 2}, "minutes": 10, "note": "n"}, {"name": "B", "people": 3, "needs": {"fire_brigades": 3}, "minutes": 12}]}


def test_roundtrip():
    s = FP.from_dict(GOOD)
    d = FP.as_dict(s)
    assert FP.from_dict(d) == s
    assert d["zones"][0]["needs"] == {"ambulances": 2, "fire_brigades": 0}
    json.dumps(FP.solve(s))


def mutate(**kw):
    d = json.loads(json.dumps(GOOD))
    for k, v in kw.items():
        d[k] = v
    return d


@pytest.mark.parametrize("bad", [
    None, [], {}, mutate(fleets={}), mutate(fleets={"a": -1}), mutate(fleets={"a": 1.5}), mutate(fleets={"a": True}), mutate(fleets=[1]),
    mutate(fleets={"a": 1, "b": 1, "c": 1, "d": 1, "e": 1}), mutate(zones=[]), mutate(zones="x"), mutate(zones=[1]), mutate(time_limit_min=0),
    mutate(time_limit_min=float("nan")), mutate(time_limit_min=None),
    mutate(zones=[{"name": "A", "people": -1, "needs": {}, "minutes": 5}]), mutate(zones=[{"name": "A", "people": 1.5, "needs": {}, "minutes": 5}]),
    mutate(zones=[{"name": "A", "people": 1, "needs": {"nope": 1}, "minutes": 5}]), mutate(zones=[{"name": "A", "people": 1, "needs": {"ambulances": -1}, "minutes": 5}]),
    mutate(zones=[{"name": "A", "people": 1, "needs": {}, "minutes": -1}]), mutate(zones=[{"name": "A", "people": 1, "needs": {}, "minutes": float("inf")}]),
    mutate(zones=[{"name": " ", "people": 1, "needs": {}, "minutes": 5}]),
    mutate(zones=[{"name": "A", "people": 1, "needs": {}, "minutes": 5}, {"name": "A", "people": 1, "needs": {}, "minutes": 5}]),
    mutate(zones=[{"name": "A", "people": 1, "needs": {}, "minutes": 5, "note": 3}]),
    mutate(zones=[{"name": f"Z{i}", "people": 1, "needs": {}, "minutes": 5} for i in range(FP.MAX_ZONES + 1)]),
])
def test_bad_input_is_rejected(bad):
    with pytest.raises(FP.ScenarioError):
        FP.from_dict(bad)


def test_max_zones_is_accepted_and_fast():
    z = [{"name": f"Z{i}", "people": i, "needs": {"ambulances": 1}, "minutes": 5 + i % 5} for i in range(FP.MAX_ZONES)]
    r = FP.solve(FP.from_dict(mutate(zones=z)))
    assert r["status"] == "solved_optimal" and r["search"]["combinations_checked"] == 1 << FP.MAX_ZONES


def test_deterministic_and_input_not_modified():
    s = FP.from_dict(GOOD)
    a, b = FP.solve(s), FP.solve(s)
    assert a == b and FP.as_dict(s) == FP.as_dict(FP.from_dict(GOOD))


def test_what_changed():
    a = FP.solve(sc([("A", 5, (3, 0), 10), ("B", 4, (3, 0), 10)], (("amb", 3),)))
    b = FP.solve(sc([("A", 5, (3, 0), 10), ("B", 4, (3, 0), 10)], (("amb", 6),)))
    ch = FP.what_changed(a, b)
    assert ch["gained"] == ["B"] and ch["lost"] == [] and ch["people_saved_change"] == 4 and ch["vehicles_total_change"] == 3
    assert FP.what_changed(a, a)["summary"] == "the same zones are served"


def test_module_does_not_depend_on_the_flood_workflow():
    tree = ast.parse((ROOT / "src/floodops/stage4/fleetplan.py").read_text())
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            names |= {n.module or ""} | {a.name for a in n.names}
        elif isinstance(n, ast.Import):
            names |= {a.name for a in n.names}
    assert not {x for x in names if any(k in x for k in ("planning", "repair", "response", "operational_state", "allocation", "cycle", "story", "stress_eval"))}


def test_top_five_plans_are_shown():
    assert FP.TOP_K == 5
    r = FP.solve(sc([(f"Z{i}", i + 1, (1, 0), 10) for i in range(6)], (("a", 10),)))
    assert len(r["ranking"]) == 5


def test_minutes_outrank_vehicles_when_they_disagree():
    # same people saved; A uses fewer vehicles but is slower, B is faster but uses more vehicles -> the faster one wins
    r = FP.solve(sc([("A", 10, (2, 0), 15), ("B", 10, (6, 0), 9)], (("a", 6),)))
    assert r["chosen"]["zones"] == ["B"] and r["status"] == "solved_optimal"


# ------------------------------------------------------------------------------------------------ the six briefings (numbers as specified)
SPEC = {  # key: (people, ambulances requested, fire brigades requested)
    "S1": (110, 12, 16), "S2": (106, 25, 36), "S3": (434, 41, 44), "S4": (305, 32, 34), "S5": (478, 25, 143), "S6": (570, 54, 64)}


def test_each_preset_has_the_specified_input_totals_fleets_and_limit():
    for p in FP.PRESETS:
        s = FP.preset_scenario(p, NAMES)
        got = (sum(z.people for z in s.zones), sum(z.needs[0] for z in s.zones), sum(z.needs[1] for z in s.zones))
        assert got == SPEC[p["key"]], p["key"]
        assert s.fleets == (("ambulances", 40), ("fire_brigades", 60)) and s.time_limit_min == 20


def test_s1_s2_s4_zone_specifics():
    by = {p["key"]: FP.preset_scenario(p, NAMES) for p in FP.PRESETS}
    s1 = by["S1"]
    assert max(s1.zones, key=lambda z: z.people).name == "Z2"
    s2 = {z.name: z for z in by["S2"].zones}
    assert s2["Z2"].needs == (20, 0) and s2["Z4"].needs == (0, 30)
    s4 = {z.name: z for z in by["S4"].zones}
    assert (s4["Z2"].minutes, s4["Z4"].minutes) == (24, 22) and all(z.minutes <= 20 for n, z in s4.items() if n not in ("Z2", "Z4"))


def test_every_preset_has_a_situation_and_a_context_and_s4_says_what_is_not_modelled():
    for p in FP.PRESETS:
        assert len(p["situation"]) > 40 and isinstance(p["context"], str)
    s4 = next(p for p in FP.PRESETS if p["key"] == "S4")
    assert "NOT modelled" in s4["context"] and "response times" in s4["context"]
    assert FP.PRESET_SOURCE.startswith("SYNTHETIC SCENARIO INPUT") and FP.MANUAL_SOURCE.startswith("MANUALLY SUPPLIED SCENARIO")
