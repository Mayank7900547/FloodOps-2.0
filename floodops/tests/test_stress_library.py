"""Stage 4 stress library: the approved 16-link definition (14 existing + 2 synthetic detours)."""
import inspect, pathlib
import pytest
from floodops import geography as geo
from floodops.world import build_world
from floodops.stage4 import stress_library as sl, grid as g

ROOT = pathlib.Path(__file__).resolve().parents[1]
W = build_world(42)


def _spurs():
    return [l for l in W.links if geo.NODES[l.a]["kind"] in ("hospital", "shelter")
            or geo.NODES[l.b]["kind"] in ("hospital", "shelter")]


def test_library_is_16_recomputed_from_the_world_not_hard_coded():
    lib = sl.stress_library(W)
    assert len(lib) == len(W.links) - len(_spurs()) == sl.LIBRARY_SIZE_NO_CLOSURES == 16
    assert sum(s.kind == "existing" for s in lib) == 14
    assert sum(s.kind == "detour" for s in lib) == 2


def test_the_two_detours_are_labelled_synthetic_not_real_roads():
    lib = sl.stress_library(W)
    det = [s for s in lib if s.kind == "detour"]
    assert {s.link_id for s in det} == {"detour_bridge_1", "detour_bridge_2"}
    for s in det:
        assert s.road.startswith("provisional detour")
        assert "SYNTHETIC" in s.label and "PROVISIONAL" in s.label and "not a real mapped road" in s.label
    assert all(s.label == "" for s in lib if s.kind == "existing")


def test_spur_links_are_excluded_and_depot_and_bridge_links_are_ordinary_members():
    ids = {s.link_id for s in sl.stress_library(W)}
    assert not ids & {l.link_id for l in _spurs()}
    assert "depot_marol_fire_brigade__marol_naka" in ids
    assert {"bridge_1", "bridge_2", "bridge_3"} <= ids      # in the library as ordinary links


def test_flood_closed_links_are_excluded_and_size_is_reported_per_scenario():
    base = sl.stress_library(W)
    closed = {"bridge_1", "detour_bridge_2", "gundavali__seepz"}
    lib = sl.stress_library(W, closed)
    assert len(lib) == 13 and not {s.link_id for s in lib} & closed
    assert [s.link_id for s in lib] == [s.link_id for s in base if s.link_id not in closed]   # order preserved
    spur_id = _spurs()[0].link_id
    assert sl.stress_library(W, {spur_id}) == base        # closing a spur does not change the library


def test_library_depends_only_on_world_and_closed_links_so_it_is_identical_for_both_plans():
    assert list(inspect.signature(sl.stress_library).parameters) == ["world", "closed_link_ids"]
    assert sl.stress_library(W, {"bridge_2"}) == sl.stress_library(W, ["bridge_2"])


def _cov(lib, f):
    return {s.link_id: f(s) for s in lib}


def test_metric_b_is_reported_for_all_links_and_for_the_14_existing_links_separately():
    lib = sl.stress_library(W)
    cov = _cov(lib, lambda s: 0.0 if s.kind == "detour" else 0.5)
    r = sl.metric_b_breakdown(cov, lib)
    assert r["all_links"]["library_size"] == 16 and r["all_links"]["valid"] == 16
    assert r["existing_links_only"]["library_size"] == 14 and r["existing_links_only"]["valid"] == 14
    assert r["existing_links_only"]["mean"] == pytest.approx(0.5)
    assert r["all_links"]["mean"] == pytest.approx(0.5 * 14 / 16)       # detours drag the all-link view only
    assert r["detours_in_library"] == 2


def test_breakdown_follows_a_scenarios_effective_library():
    lib = sl.stress_library(W, {"detour_bridge_1", "bridge_3"})
    r = sl.metric_b_breakdown(_cov(lib, lambda s: 1.0), lib)
    assert (r["all_links"]["library_size"], r["existing_links_only"]["library_size"], r["detours_in_library"]) == (14, 13, 1)


def test_low_coverage_is_a_valid_case_but_a_technical_failure_is_excluded_not_zero():
    lib = sl.stress_library(W)
    ids = [s.link_id for s in lib]
    a = {i: 0.6 for i in ids}; b = {i: 0.6 for i in ids}
    a[ids[0]] = 0.0                                  # broken route -> valid, lowers coverage
    b[ids[1]] = None                                 # technical failure for plan B only
    pa, pb = sl.pair_valid_cases(a, b)
    assert pa[ids[1]] is None and pb[ids[1]] is None           # excluded for BOTH plans
    assert pa[ids[0]] == 0.0 and pb[ids[0]] == 0.6             # the 0.0 case is kept
    ra, rb = sl.metric_b_breakdown(pa, lib), sl.metric_b_breakdown(pb, lib)
    assert ra["all_links"]["valid"] == rb["all_links"]["valid"] == 15
    assert ra["all_links"]["excluded"] == rb["all_links"]["excluded"] == 1


def test_zero_valid_cases_gives_no_metric_not_zero():
    lib = sl.stress_library(W)
    r = sl.metric_b_breakdown({s.link_id: None for s in lib}, lib)
    assert r["all_links"]["mean"] is None and r["existing_links_only"]["mean"] is None
    assert r["all_links"]["valid"] == 0 and r["all_links"]["excluded"] == 16


def test_breakdown_requires_coverage_for_exactly_the_library_links():
    lib = sl.stress_library(W)
    with pytest.raises(ValueError):
        sl.metric_b_breakdown({s.link_id: 1.0 for s in lib[:-1]}, lib)


def test_no_stale_14_count_in_contract_or_p21():
    contract = (ROOT / "docs/STAGE4_CONTRACT.md").read_text()
    assert "14 non-spur" not in contract and "16 links" in contract
    assert "SYNTHETIC" in contract and "existing (non-detour) links" in contract
    p21 = {p[0]: p for p in g.PROVISIONAL}["P21"]
    text = " ".join(p21)
    assert "14 non-spur" not in text and "16 non-spur" in text and "SYNTHETIC" in text
    assert "separately for the 14 existing links" in text
