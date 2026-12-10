"""Stage 1 tests: redundant network with detours, and provenance."""
import hashlib, pathlib
import dataclasses
import networkx as nx
import pytest

from floodops import geography as geo, ml_prediction as mlp
from floodops import roadgraph as rg
from floodops.world import (build_world, build_road_graph, detour_report, Provenance,
                            has_provenance, BANNER, DEFAULT_SEED, PROVISIONAL_DEFAULTS)
from floodops.world import model as m

W = build_world()
G = build_road_graph(W)
FAILS = ["bridge_1", "bridge_2", "bridge_3"]


def _fe(g, fid):
    return next((u, v) for u, v, d in g.edges(data=True) if d["chokepoint"] == fid)


# ---- network / detours ----------------------------------------------------
def test_failure_links_are_not_cut_edges():
    cuts = {frozenset(e) for e in nx.bridges(G)}
    for f in FAILS:
        assert frozenset(_fe(G, f)) not in cuts, f"{f} is a single point of failure"

def test_each_single_failure_keeps_everything_connected():
    for f in FAILS:
        assert nx.is_connected(rg.apply_failures(G, [f])), f

def test_detours_increase_travel_time_for_bridge_1_and_2():
    for f in ["bridge_1", "bridge_2"]:
        rows = detour_report(W, [f])["zones"].values()
        assert all(r["reachable"] for r in rows)
        assert max(r["increase_pct"] for r in rows) >= 20.0  # provisional P7
        assert all(r["failed_min"] >= r["baseline_min"] for r in rows)

# Depot moved to the Marol fire brigade (Stage 1c). With the world's detour links, bridges 1+2
# still leave every zone reachable, but the delay now falls on the WEST zones; Marol and Saki Naka
# share the depot's cluster and are unaffected. Recorded as current behaviour, not endorsed.
def test_bridge_1_and_2_together_stay_connected_but_degraded():
    r = detour_report(W, ["bridge_1", "bridge_2"])["zones"]
    assert all(v["reachable"] for v in r.values())
    for z in ("zone_subway", "zone_chakala", "zone_seepz", "zone_jb_nagar"):
        assert r[z]["increase_pct"] > 0, z
    assert r["zone_marol"]["increase_pct"] == 0 and r["zone_saki_naka"]["increase_pct"] == 0

def test_bridge_2_plus_future_bridge_3_isolates_everything_but_marol():
    # (was: "isolates Marol by design" with the old Chakala depot)
    r = detour_report(W, ["bridge_2", "bridge_3"])["zones"]
    assert r["zone_marol"]["reachable"]
    for z in ("zone_subway", "zone_chakala", "zone_seepz", "zone_jb_nagar", "zone_saki_naka"):
        assert not r[z]["reachable"], z

def test_detours_are_the_only_new_links_and_use_existing_nodes():
    det = [l for l in W.links if l.kind == "detour"]
    assert len(det) == 2
    assert all(l.a in geo.NODES and l.b in geo.NODES and l.failure_id is None for l in det)
    assert len(W.links) == len(geo.EDGES) + 2

def test_existing_edge_minutes_match_legacy_graph():
    legacy = rg.build_graph()
    for u, v, d in legacy.edges(data=True):
        assert G[u][v]["base_minutes"] == d["base_minutes"]
        assert G[u][v]["chokepoint"] == d["chokepoint"]

def test_graph_works_with_legacy_routing_helpers():
    mins, path = rg.shortest_path_minutes(rg.apply_failures(G, ["bridge_1"]),
                                          geo.DEPOT, "andheri_subway")
    assert mins is not None and path[0] == geo.DEPOT

# ---- world contents -------------------------------------------------------
def test_world_reads_inherited_values():
    assert W.resources.units == geo.NODES[geo.DEPOT]["resources"] == 10
    assert {z.zone_id for z in W.zones} == set(geo.CATCHMENTS)
    assert {d.zone_id for d in W.drains} == set(geo.DRAIN_SEGMENTS)
    caps = {f.node_id: f.capacity for f in W.facilities}
    assert caps["hosp_sunita"] == 20 and caps["shelter_jb_nagar"] == 150   # Stage 1d: shortlist hospitals, simulated tier
    roles = {f.failure_id: f.role for f in W.failures}
    assert roles == {"bridge_1": "first_disruption", "bridge_2": "second_disruption",
                     "bridge_3": "future_scenario"}
    by = {f.failure_id: f.bypassed_by for f in W.failures}
    assert by["bridge_1"] == ("detour_bridge_1",) and by["bridge_2"] == ("detour_bridge_2",)

def test_seed_mirrors_ml_seed():
    assert DEFAULT_SEED == mlp.RNG_SEED

def test_provisional_defaults_listed():
    assert {p.id for p in PROVISIONAL_DEFAULTS} >= {"P1", "P2", "P3", "P4", "P5"}

# ---- provenance -----------------------------------------------------------
def test_every_world_object_has_simulated_provenance():
    for o in W.all_objects():
        assert has_provenance(o), o
        assert o.provenance.tag == "SIMULATED" and o.provenance.seed == 42
        assert o.provenance.generator.startswith("floodops.world")

def test_graph_nodes_edges_and_graph_carry_provenance():
    assert has_provenance(G.graph)
    assert all(has_provenance(d) for _, d in G.nodes(data=True))
    assert all(has_provenance(d) for _, _, d in G.edges(data=True))

def test_outputs_carry_provenance_and_banner():
    r = detour_report(W, ["bridge_1"])
    assert has_provenance(r) and r["banner"] == BANNER
    s = W.summary()
    assert has_provenance(s) and s["banner"] == BANNER

def test_cannot_build_objects_without_provenance():
    with pytest.raises(TypeError):
        m.Zone("z", "n", "c", 1.0, 1.0)
    with pytest.raises(TypeError):
        m.ResourcePool("d", "u", 1)

def test_non_simulated_tag_rejected():
    with pytest.raises(ValueError):
        Provenance(seed=1, generator="g", basis="b", tag="REAL")
    with pytest.raises(TypeError):
        Provenance(seed=True, generator="g", basis="b")

def test_provenance_is_immutable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        W.resources.provenance.seed = 7

def test_same_seed_same_world_and_seed_propagates():
    assert build_world(42) == build_world(42)
    w7 = build_world(7)
    assert all(o.provenance.seed == 7 for o in w7.all_objects())
    assert w7 != W

# ---- legacy preserved -----------------------------------------------------
def test_legacy_modules_unchanged():
    base = pathlib.Path(rg.__file__).parent
    # geography.py re-pinned deliberately twice.
    # Stage 1b: only the andheri_subway node moved, from 19.1195,72.8468 to 19.1242,72.8473
    #   (OSM way 1122281531), and its note was extended. Original pin: cad959a0574e56bf22b0cc29d42d78d2.
    # Stage 1c: (1) depot_bmc (Chakala, unsourced) -> depot_marol_fire_brigade (OSM relation 21105810;
    #   role/fleet simulated), the two Chakala depot edges replaced by one 0.19 km Marol Naka edge
    #   derived from OSM roads, and hosp_cooper_annex re-attached to chakala at the same 0.5 km;
    #   (2) sahar + airport_t2 merged into one node, the 0.4 km hand-typed edge removed;
    #   (3) the docstring's "real and checked" overclaim corrected.
    #   Stage 1b pin: 98c091bb3803b08aa6bdf981c6a9742c.
    # Stage 1d (hybrid rebuild + shortlist): all junction-to-junction lengths replaced by OSM route lengths;
    #   hosp_sevenhills and hosp_cooper_annex replaced by the 14 shortlist hospitals (simulated capacity 20),
    #   each on one OSM-length link to its nearest skeleton junction. Stage 1c pin: 874cc6c0f80c88ad930ba35b03274191.
    expect = {"geography.py": "640384387326c9b15bdf44d6db571fc9",
              "roadgraph.py": "e0fe2d6a09922a183dbafa81451b8b8a"}
    for f, h in expect.items():
        assert hashlib.md5((base / f).read_bytes()).hexdigest() == h, f
