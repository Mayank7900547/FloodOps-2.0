"""Stage 4: one canonical stress-library definition (stage4/stress_library.py), used by the runner.

The runner used to build its own library with closure.open_library (now removed). This file pins that the
canonical definition reproduces the OLD outputs exactly over all 540 G1 scenarios (closure arithmetic only; no
solver, no sweep), and that the runner and the routing graph now go through the canonical definition.
"""
import hashlib, inspect, json
from collections import Counter
import pytest
from floodops import geography as geo
from floodops.world import build_world, build_residual_state
from floodops.stage4 import grid as G, closure as C, stress_library as SL, runner as RN

# sha256 of {scenario.key: [library link ids in order]} over the 540 G1 scenarios, captured from the OLD
# closure.open_library BEFORE the unification (commit f6e521f). Changing it requires a deliberate review.
OLD_OPEN_LIBRARY_SHA256 = "c9f561571edf0930a50778f952dd2aa1ee782b58e987a3124cf1513ed48a314c"
OLD_SIZE_COUNTS = {0: 297, 3: 54, 7: 54, 9: 108, 14: 27}      # library size -> number of G1 scenarios

W = build_world(42)
STATES = {r: build_residual_state(W, r) for r in G.RAINFALL_MM_HR}


def _mult(sc):
    return C.multipliers(W, STATES[sc.rainfall_mm_hr], sc)


def canonical_ids(sc):
    mult = _mult(sc)
    return [s.link_id for s in SL.stress_library(W, [k for k, m in mult.items() if not (m > 0)])]


def legacy_ids(sc):
    """The OLD definition, restated independently of the code under test: non-spur links (neither end a hospital or
    shelter node) in world.links order whose multiplier is > 0."""
    mult = _mult(sc)
    return [l.link_id for l in W.links
            if geo.NODES[l.a]["kind"] not in ("hospital", "shelter")
            and geo.NODES[l.b]["kind"] not in ("hospital", "shelter")
            and mult[l.link_id] > 0]


def test_canonical_library_equals_the_old_library_on_all_540_g1_scenarios():
    grid = G.main_grid()
    assert len(grid) == 540
    bad = [sc.key for sc in grid if canonical_ids(sc) != legacy_ids(sc)]       # ids AND order
    assert bad == []


def test_canonical_library_reproduces_the_pinned_old_outputs():
    out = {sc.key: canonical_ids(sc) for sc in G.main_grid()}
    blob = json.dumps(out, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(blob.encode()).hexdigest() == OLD_OPEN_LIBRARY_SHA256
    assert dict(sorted(Counter(len(v) for v in out.values()).items())) == OLD_SIZE_COUNTS


def test_library_is_the_routing_links_minus_closed_links_in_every_scenario():
    for sc in G.main_grid():
        mult = _mult(sc)
        assert canonical_ids(sc) == [l.link_id for l in C.routing_links(W) if mult[l.link_id] > 0]


def test_spur_definition_has_a_single_source_and_the_old_library_function_is_gone():
    assert C.is_spur is SL.is_spur
    assert C.SPUR_KINDS == SL.SPUR_NODE_KINDS == ("hospital", "shelter")
    assert not hasattr(C, "open_library")
    assert "open_library" not in inspect.getsource(RN)


@pytest.fixture(scope="module")
def R():
    return RN.Runner(42)


def test_the_runner_takes_its_library_from_the_canonical_function(R, monkeypatch):
    sc = G.Scenario(30, 0.75, "binary", 10, 20)            # a G1 scenario where the depot keeps access
    base = R.run(sc)
    assert base["depot_isolated"] is False
    assert base["stress_library_size"] == base["stress"]["library_size"] == len(canonical_ids(sc)) == 14
    real = SL.stress_library
    monkeypatch.setattr(SL, "stress_library", lambda world, closed=(): real(world, closed)[:-1])
    patched = R.run(sc)
    assert patched["stress_library_size"] == patched["stress"]["library_size"] == 13        # the runner followed the patch


def test_runner_row_library_size_matches_the_canonical_library(R):
    for sc in (G.Scenario(30, 0.75, "binary", 10, 20), G.Scenario(60, 0.15, "binary", 10, 20)):
        assert R.run(sc)["stress_library_size"] == len(canonical_ids(sc))
