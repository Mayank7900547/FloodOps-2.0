"""Stage 4, Family 2 INPUTS only (SYNTHETIC DECK SCENARIO): explicit closures-off, named link failures by real
link id, and separation from Family 1 (G1 / capacity side-sweep / G2) and from the legacy hand-picked fixture.

Link ids used as inputs below are REAL ids of this repository's world. The two literal ids in the pair tests are
arbitrary real ids chosen only to exercise the input; they are NOT the selected bridge pair (selection is not
implemented and not decided). No plan, solver, stress case, gate or sweep runs here.
"""
import ast, hashlib, inspect, json
from pathlib import Path
import pytest
from floodops.world import build_world, build_residual_state
from floodops.stage4 import grid as G, grid_g2 as G2, closure as C, family2 as F2

ROOT = Path(__file__).resolve().parents[1]
W = build_world(42)
ROUTING_IDS = [l.link_id for l in C.routing_links(W)]
# arbitrary REAL ids, only to exercise the input (not the selected pair)
LINK_X, LINK_Y = "gundavali__chakala", "seepz__kondivita"


def sc(**kw):
    base = dict(rainfall_mm_hr=60, units=10, service_time_min=20, flood_closures=False)
    base.update(kw)
    return F2.SyntheticBridgeScenario(**base)


# --------------------------------------------------------------------------------------- real ids
def test_the_literal_ids_used_here_are_real_existing_routing_links():
    kinds = {l.link_id: l.kind for l in C.routing_links(W)}
    assert kinds[LINK_X] == "existing" and kinds[LINK_Y] == "existing"
    assert len(ROUTING_IDS) == 16


# --------------------------------------------------------------------------------------- closures off
def test_flood_closures_is_an_explicit_required_input_and_only_off_is_defined():
    with pytest.raises(TypeError):
        F2.SyntheticBridgeScenario(rainfall_mm_hr=60, units=10, service_time_min=20)       # omitted: refused
    with pytest.raises(ValueError, match="OFF"):
        sc(flood_closures=True)                                                            # on: not specified
    with pytest.raises(ValueError):
        sc(flood_closures=None)                                                            # truthy/falsy look-alikes refused
    assert sc(flood_closures=False).record()["flood_closures"] is False


def test_with_closures_off_and_no_failures_every_routing_link_is_open_at_free_flow():
    m = F2.multipliers(W, sc())
    assert set(m) == set(ROUTING_IDS) and set(m.values()) == {1.0}


def test_closures_off_ignores_flood_depth_entirely():
    # no flood state is an input, and rainfall (which only drives demand here) cannot change the multipliers
    assert list(inspect.signature(F2.multipliers).parameters) == ["world", "sc"]
    assert F2.multipliers(W, sc(rainfall_mm_hr=30)) == F2.multipliers(W, sc(rainfall_mm_hr=90))


def test_family2_closures_off_really_differs_from_family1_flood_closures_at_the_same_rainfall():
    f1 = G.Scenario(rainfall_mm_hr=90, d_block_m=0.15, style="binary", units=10, service_time_min=20)
    flood = C.multipliers(W, build_residual_state(W, 90), f1)
    assert sum(1 for v in flood.values() if v == 0) > 0                        # Family 1 closes links by flood depth
    assert all(v == 1.0 for v in F2.multipliers(W, sc(rainfall_mm_hr=90)).values())   # Family 2 does not


# --------------------------------------------------------------------------------------- named failures
@pytest.mark.parametrize("link_id", ROUTING_IDS)
def test_every_real_routing_link_can_be_named_and_closes_exactly_that_link(link_id):
    m = F2.multipliers(W, sc(failed_link_ids=(link_id,)))
    assert m[link_id] == 0.0
    assert [k for k, v in m.items() if v != 1.0] == [link_id]                 # nothing else closed or slowed


def test_two_named_failures_close_exactly_those_two_and_keep_their_order():
    s = sc(failed_link_ids=(LINK_X, LINK_Y))
    m = F2.multipliers(W, s)
    assert sorted(k for k, v in m.items() if v == 0.0) == sorted([LINK_X, LINK_Y])
    assert all(v == 1.0 for k, v in m.items() if k not in (LINK_X, LINK_Y))
    rec = s.record()
    assert rec["failed_link_ids"] == [LINK_X, LINK_Y]
    assert rec["failure_roles"] == {"failure_1": LINK_X, "failure_2": LINK_Y}   # role names, not legacy bridge_N
    assert sc(failed_link_ids=(LINK_Y, LINK_X)).key != s.key                    # order is part of the scenario identity


def test_a_one_failure_scenario_leaves_the_second_role_empty():
    assert sc(failed_link_ids=(LINK_X,)).record()["failure_roles"] == {"failure_1": LINK_X, "failure_2": None}
    assert sc().record()["failure_roles"] == {"failure_1": None, "failure_2": None}


def test_effective_graph_loses_exactly_the_named_links_and_no_other_edge_changes():
    base = C.effective_graph(W, F2.multipliers(W, sc()))
    cut = C.effective_graph(W, F2.multipliers(W, sc(failed_link_ids=(LINK_X, LINK_Y))))
    key = lambda g: {d["link_id"]: d["w"] for _, _, d in g.edges(data=True)}
    kb, kc = key(base), key(cut)
    assert set(kb) - set(kc) == {LINK_X, LINK_Y} and set(kc) <= set(kb)
    assert all(kc[k] == kb[k] for k in kc)                                     # no slow-down on any remaining link
    by_id = {l.link_id: l for l in C.routing_links(W)}
    assert all(kb[k] == by_id[k].base_minutes for k in kb)                     # free-flow base minutes


def test_naming_failures_does_not_mutate_the_world():
    before = [(l.link_id, l.base_minutes, l.length_km) for l in W.links]
    F2.multipliers(W, sc(failed_link_ids=(LINK_X, LINK_Y)))
    assert [(l.link_id, l.base_minutes, l.length_km) for l in W.links] == before


# --------------------------------------------------------------------------------------- refusals
def test_invalid_failure_inputs_are_refused():
    spur = next(l.link_id for l in W.links if C.is_spur(l))
    with pytest.raises(ValueError, match="unknown link id 'no_such_link'"):
        F2.multipliers(W, sc(failed_link_ids=("no_such_link",)))
    with pytest.raises(ValueError, match="spur"):
        F2.multipliers(W, sc(failed_link_ids=(spur,)))                          # real id, but not a routing link
    with pytest.raises(ValueError, match="distinct"):
        sc(failed_link_ids=(LINK_X, LINK_X))
    with pytest.raises(ValueError, match="at most 2"):
        sc(failed_link_ids=(LINK_X, LINK_Y, "bridge_3"))
    for bad in ("", None, 7):
        with pytest.raises(ValueError):
            sc(failed_link_ids=(bad,))
    with pytest.raises(ValueError):
        sc(failed_link_ids=LINK_X)                                              # a bare string is not a tuple of ids


def test_scalar_inputs_are_validated():
    for kw in (dict(units=0), dict(units=True), dict(service_time_min=0), dict(rainfall_mm_hr=-1),
               dict(capacity_divisor=0)):
        with pytest.raises(ValueError):
            sc(**kw)


# --------------------------------------------------------------------------------------- labelling
def test_every_family2_record_is_labelled_synthetic_deck_scenario_and_is_json_serialisable():
    s = sc(failed_link_ids=(LINK_X,))
    rec = s.record()
    assert s.label == "SYNTHETIC DECK SCENARIO" and rec["label"] == "SYNTHETIC DECK SCENARIO"
    assert rec["family"] == "F2" == s.family
    assert json.loads(json.dumps(rec)) == rec


# --------------------------------------------------------------------------------------- Family 1 / Family 2 separation
def test_family2_keys_carry_their_own_prefix_and_are_disjoint_from_every_family1_key():
    s = sc(failed_link_ids=(LINK_X, LINK_Y))
    assert s.key.startswith("F2_")
    f1_keys = ({x.key for x in G.main_grid()} | {x.key for x in G.calibration_grid()} | {x.key for x in G2.g2_grid()})
    assert s.key not in f1_keys and not any(k.startswith("F2_") for k in f1_keys)


def test_existing_grid_guards_refuse_a_family2_scenario():
    s = sc()
    with pytest.raises(ValueError, match="belongs to no defined grid"):
        G2.grid_id_of(s)
    with pytest.raises(ValueError):
        G2.require_single_grid(G.main_grid()[:3] + [s])


def test_family1_grids_contain_no_family2_rows_and_are_unchanged():
    for rows in (G.main_grid(), G.calibration_grid(), G2.g2_grid()):
        assert not any(F2.is_family2(x) for x in rows)
    assert len(G.main_grid()) == 540
    assert hashlib.sha256((ROOT / "data/sweep_grid.json").read_bytes()).hexdigest() == G2.G1_FILE_SHA256


def test_family2_scenarios_are_not_family1_scenarios_and_cannot_carry_family1_inputs():
    s = sc()
    assert not isinstance(s, (G.Scenario, G2.ScenarioG2))
    fields = set(F2.SyntheticBridgeScenario.__dataclass_fields__)
    assert not fields & {"d_block_m", "style", "d_free_m", "intervention"}
    with pytest.raises(TypeError):
        F2.SyntheticBridgeScenario(rainfall_mm_hr=60, units=10, service_time_min=20, flood_closures=False,
                                   d_block_m=0.5)


def test_require_family2_accepts_only_family2_rows():
    assert F2.require_family2([sc(), sc(failed_link_ids=(LINK_X,))]) == "F2"
    with pytest.raises(ValueError, match="refusing to mix"):
        F2.require_family2([sc()] + G.main_grid()[:1])
    with pytest.raises(ValueError):
        F2.require_family2(G.main_grid()[:2])
    with pytest.raises(ValueError):
        F2.require_family2([])


# --------------------------------------------------------------------------------------- legacy fixture separation
def test_family2_inputs_do_not_touch_the_legacy_hand_picked_bridge_fixture():
    tree = ast.parse(Path(inspect.getsourcefile(F2)).read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported.add(("." * node.level) + (node.module or ""))
            imported.update(n.name for n in node.names)
        elif isinstance(node, ast.Import):
            imported.update(n.name for n in node.names)
    legacy = {"optimization", "demo", "roadgraph", "validation", "floodops.optimization", "floodops.demo"}
    assert not {i.lstrip(".").split(".")[-1] for i in imported} & legacy
    assert "runner" not in {i.lstrip(".").split(".")[-1] for i in imported}      # no runner / plan machinery here
    # the legacy fixture speaks of "chokepoints"; Family 2 inputs are link ids and have no such input
    assert not any("chokepoint" in f for f in F2.SyntheticBridgeScenario.__dataclass_fields__)
