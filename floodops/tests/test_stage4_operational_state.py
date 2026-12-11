"""Stage 4: tests for the operational state and the adaptation engine (operational_state.py; SYNTHETIC; REBUILT).

The adaptation engine only updates the state, keeps history and notifies. These tests check exactly that, and that nothing
else (plan validity, re-planning decisions, planners, assignments) can happen in the module.
"""
import ast
import dataclasses
import math
from pathlib import Path
import pytest
from floodops.stage4 import operational_state as OS

SRC = Path(__file__).resolve().parents[1] / "src" / "floodops" / "stage4" / "operational_state.py"


def fresh():
    return OS.initial_state()


# ---------------------------------------------------------------------------------------------- confirmed tier
def test_failures_accumulate_in_order_with_no_cap():
    s = fresh()
    for i in range(6):
        s = OS.apply_update(s, OS.LinkFailed(f"L{i}"))
    assert s.confirmed.failed_links == tuple(f"L{i}" for i in range(6)) and s.revision == 6


def test_duplicate_failure_and_unknown_restoration_are_refused_and_change_nothing():
    s = OS.apply_update(fresh(), OS.LinkFailed("A"))
    for ev in (OS.LinkFailed("A"), OS.LinkRestored("B")):
        with pytest.raises(OS.StateUpdateError):
            OS.apply_update(s, ev)
    assert s.revision == 1 and s.confirmed.failed_links == ("A",)


def test_restoration_removes_only_that_failure_and_keeps_order():
    s = fresh()
    for l in "ABC":
        s = OS.apply_update(s, OS.LinkFailed(l))
    s = OS.apply_update(s, OS.LinkRestored("B"))
    assert s.confirmed.failed_links == ("A", "C")
    assert OS.apply_update(s, OS.LinkFailed("B")).confirmed.failed_links == ("A", "C", "B")


def test_observed_rainfall_and_units():
    s = OS.apply_update(OS.apply_update(fresh(), OS.RainfallObserved(45)), OS.UnitsObserved(7))
    assert s.confirmed.rainfall_mm_hr == 45.0 and s.confirmed.units_available == 7


@pytest.mark.parametrize("bad", [OS.RainfallObserved(-1), OS.RainfallObserved(math.nan), OS.RainfallObserved(math.inf),
                                 OS.RainfallObserved(True), OS.UnitsObserved(-1), OS.UnitsObserved(2.5), OS.UnitsObserved(True),
                                 OS.LinkFailed(""), OS.LinkFailed(3), OS.LinkRestored(" ")])
def test_bad_confirmed_records_are_refused(bad):
    with pytest.raises(OS.StateUpdateError):
        OS.apply_update(fresh(), bad)


# ---------------------------------------------------------------------------------------------- predicted tier
def test_a_prediction_never_closes_a_link_or_touches_the_confirmed_tier():
    base = OS.apply_update(fresh(), OS.LinkFailed("A"))
    s = base
    for ev in (OS.LinkFailureRisk("B", 1.0), OS.RainfallForecast(80), OS.ZoneImpactPredicted("z1", 0.9, 55.0)):
        s = OS.apply_update(s, ev)
    assert s.confirmed == base.confirmed and s.confirmed.failed_links == ("A",)
    assert dict(s.predicted.link_failure_risk) == {"B": 1.0}


def test_predictions_replace_per_key_and_stay_sorted():
    s = fresh()
    for ev in (OS.LinkFailureRisk("B", .2), OS.LinkFailureRisk("A", .5), OS.LinkFailureRisk("B", .9),
               OS.ZoneImpactPredicted("z2", 1, 2), OS.ZoneImpactPredicted("z1", 3, 4), OS.ZoneImpactPredicted("z2", 5, 6)):
        s = OS.apply_update(s, ev)
    assert s.predicted.link_failure_risk == (("A", .5), ("B", .9))
    assert s.predicted.zone_impact == (("z1", 3.0, 4.0), ("z2", 5.0, 6.0))


@pytest.mark.parametrize("bad", [OS.LinkFailureRisk("A", 1.01), OS.LinkFailureRisk("A", -.1), OS.LinkFailureRisk("A", math.nan),
                                 OS.RainfallForecast(-5), OS.ZoneImpactPredicted("z", -1, 1), OS.ZoneImpactPredicted("z", 1, math.nan),
                                 OS.ZoneImpactPredicted("", 1, 1)])
def test_bad_predicted_records_are_refused(bad):
    with pytest.raises(OS.StateUpdateError):
        OS.apply_update(fresh(), bad)


def test_unknown_record_types_are_refused():
    for bad in ("fail bridge", 3, None, {"link": "A"}):
        with pytest.raises(OS.StateUpdateError):
            OS.apply_update(fresh(), bad)


# ---------------------------------------------------------------------------------------------- history and purity
def test_history_is_append_only_with_before_and_after_and_a_monotonic_revision():
    s0 = fresh()
    s1 = OS.apply_update(s0, OS.LinkFailed("A"), source="field report 1")
    s2 = OS.apply_update(s1, OS.LinkFailureRisk("B", .7), source="ml")
    assert s0.history == () and s1.history == s2.history[:1] and len(s2.history) == 2
    h = s1.history[0]
    assert (h.revision, h.tier, h.kind, h.before, h.after, h.source) == (1, "confirmed", "LinkFailed", (), ("A",), "field report 1")
    assert [e.revision for e in s2.history] == [1, 2] and s2.history[1].tier == "predicted"


def test_states_are_immutable_and_updates_do_not_alter_the_input():
    s = OS.apply_update(fresh(), OS.LinkFailed("A"))
    snap = s.as_dict()
    OS.apply_update(s, OS.LinkFailed("B"))
    assert s.as_dict() == snap
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.revision = 9
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.confirmed.failed_links = ()


def test_same_updates_give_the_same_state():
    seq = [OS.LinkFailed("A"), OS.RainfallObserved(60), OS.LinkFailureRisk("B", .4)]
    a = b = fresh()
    for ev in seq:
        a, b = OS.apply_update(a, ev), OS.apply_update(b, ev)
    assert a == b


def test_provenance_label_is_kept_and_required():
    assert fresh().provenance == "SYNTHETIC"
    s = OS.apply_update(OS.initial_state("SYNTHETIC DECK SCENARIO"), OS.LinkFailed("A"))
    assert s.provenance == "SYNTHETIC DECK SCENARIO" and s.as_dict()["provenance"] == "SYNTHETIC DECK SCENARIO"
    with pytest.raises(OS.StateUpdateError):
        OS.initial_state(" ")


# ---------------------------------------------------------------------------------------------- the engine
def test_engine_notifies_after_every_accepted_update_predicted_or_confirmed():
    eng, seen = OS.AdaptationEngine(), []
    eng.subscribe(lambda st, en: seen.append((st.revision, en.tier, en.kind)))
    eng.update(OS.LinkFailureRisk("A", .9))
    eng.update(OS.LinkFailed("A"))
    assert seen == [(1, "predicted", "LinkFailureRisk"), (2, "confirmed", "LinkFailed")]
    assert eng.state.revision == 2


def test_a_refused_update_notifies_nobody_and_changes_nothing():
    eng, seen = OS.AdaptationEngine(), []
    eng.subscribe(lambda *a: seen.append(a))
    eng.update(OS.LinkFailed("A"))
    before = eng.state
    with pytest.raises(OS.StateUpdateError):
        eng.update(OS.LinkFailed("A"))
    assert eng.state is before and len(seen) == 1


def test_engine_ignores_what_subscribers_do_and_passes_the_state_it_committed():
    eng = OS.AdaptationEngine()
    got = []
    eng.subscribe(lambda st, en: got.append(st))
    eng.subscribe(lambda st, en: "any return value is ignored")
    eng.update(OS.RainfallObserved(30))
    assert got[0] is eng.state


def test_a_failing_subscriber_raises_but_the_state_is_already_committed():
    eng = OS.AdaptationEngine()
    eng.subscribe(lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        eng.update(OS.LinkFailed("A"))
    assert eng.state.confirmed.failed_links == ("A",)


def test_subscribe_needs_a_callable():
    with pytest.raises(TypeError):
        OS.AdaptationEngine().subscribe(42)


def test_a_reader_can_use_the_state_without_the_engine():
    s = OS.apply_update(fresh(), OS.LinkFailed("A"))
    assert OS.AdaptationEngine(s).state is s


# ---------------------------------------------------------------------------------------------- boundary scan
def code_only(tree):
    """Identifiers and string constants outside docstrings."""
    doc_ids = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) and n.body and isinstance(n.body[0], ast.Expr) \
                and isinstance(n.body[0].value, ast.Constant) and isinstance(n.body[0].value.value, str):
            doc_ids.add(id(n.body[0].value))
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            out.append(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            out.append(n.name)
        elif isinstance(n, ast.Attribute):
            out.append(n.attr)
        elif isinstance(n, ast.arg):
            out.append(n.arg)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc_ids:
            out.append(n.value)
    return out


def test_module_imports_only_the_standard_library():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    mods = []
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            assert n.level == 0
            mods.append(n.module)
        elif isinstance(n, ast.Import):
            mods += [a.name for a in n.names]
    assert set(mods) <= {"__future__", "dataclasses", "math"}


def test_module_code_has_no_planning_vocabulary_and_reads_no_clock():
    words = ("plan", "route", "assign", "solve", "optim", "repair", "candidate", "feasib", "stress", "world", "graph", "runner",
             "valid")
    clock = ("now", "today", "utcnow", "perf_counter", "monotonic")
    for name in code_only(ast.parse(SRC.read_text(encoding="utf-8"))):
        low = name.lower()
        assert not any(w in low for w in words), name
        assert low not in clock, name                              # no wall clock (imports are already limited to the stdlib set)


def test_the_state_has_no_plan_field():
    for cls in (OS.OperationalState, OS.ConfirmedState, OS.PredictedState):
        for f in dataclasses.fields(cls):
            assert not any(w in f.name for w in ("plan", "route", "assign", "unit_plan"))
