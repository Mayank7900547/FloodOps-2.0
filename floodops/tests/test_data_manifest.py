"""Data manifest, licence and subway-anchor checks (Stage 1b: real-data ledger).

These tests check that recorded sources exist, match their checksums, carry a licence, and
that nothing is labelled "used" without evidence. They do NOT make any source "used".
"""
import hashlib, json, math, pathlib
import pytest
from floodops import geography as geo

ROOT = pathlib.Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "data" / "manifest.json").read_text())
SUBWAY_WAY = 1122281531


def _roads():
    d = json.loads((ROOT / "data/raw/osm_roads_andheri_east.json").read_text())
    nodes = {e["id"]: (e["lat"], e["lon"]) for e in d["elements"] if e["type"] == "node"}
    ways = {e["id"]: e for e in d["elements"] if e["type"] == "way"}
    return nodes, ways


def test_manifest_schema_and_status_rules():
    assert MANIFEST["default_licence"] == "ODbL-1.0"
    assert "OpenStreetMap" in MANIFEST["attribution"]
    allowed = set(MANIFEST["status_values"])
    ids = [s["id"] for s in MANIFEST["sources"]]
    assert len(ids) == len(set(ids))
    for s in MANIFEST["sources"]:
        assert s["status"] in allowed, s["id"]
        assert s["licence"] and s["attribution"], s["id"]
        if s["status"] == "used":                      # nothing may claim this without tests
            assert s.get("used_by_tests"), s["id"]
    # today no source is "used": the road graph and engines do not read the OSM files yet
    assert not [s["id"] for s in MANIFEST["sources"] if s["status"] == "used"]


def test_every_committed_source_matches_its_checksum():
    for s in MANIFEST["sources"]:
        if not s.get("file"):
            continue
        b = (ROOT / s["file"]).read_bytes()
        assert hashlib.sha256(b).hexdigest() == s["sha256"], s["id"]
        assert len(b) == s["bytes"], s["id"]
        assert len(json.loads(b)["elements"]) == s["element_count"], s["id"]
        if s["kind"] == "osm_overpass_extract":
            assert s["licence"] == "ODbL-1.0"
            assert s["retrieved_utc"].startswith("2026-12-05")


def test_claims_reference_known_sources():
    ids = {s["id"] for s in MANIFEST["sources"]}
    for c in MANIFEST["claims"]:
        assert set(c["evidence"]) <= ids, c["id"]
    by = {c["id"]: c for c in MANIFEST["claims"]}
    # name is an inference, not a fact: the ledger must keep saying so
    assert by["subway_way"]["status"] == "geometry_confirmed_name_inferred"
    assert "SIMULATED" in by["depot_location"]["note"]


def test_licence_and_readme_notices():
    lic = (ROOT / "data" / "DATA_LICENSE.md").read_text()
    assert "© OpenStreetMap contributors" in lic and "ODbL" in lic
    readme = (ROOT / "README.md").read_text()
    assert "© OpenStreetMap contributors" in readme
    # claims disproved by the audit must not come back
    assert "real and checked" not in readme
    assert "routes depot resources" not in readme
    # the depot is real in LOCATION only; the README must keep saying the role/fleet are simulated
    assert "location real, role and fleet simulated" in readme
    assert "the depot, the two shelters" not in readme


def _dist_to_polyline_m(p, pts):
    lat0 = math.radians(p[0]); kx = 111320 * math.cos(lat0); ky = 110574
    def xy(q): return ((q[1] - p[1]) * kx, (q[0] - p[0]) * ky)
    best = 1e12
    for a, b in zip(pts, pts[1:]):
        (ax, ay), (bx, by) = xy(a), xy(b)
        dx, dy = bx - ax, by - ay
        t = 0 if dx == dy == 0 else max(0, min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(ax + t * dx, ay + t * dy))
    return best


def _cross(p1, p2, p3, p4):
    ccw = lambda a, b, c: (c[1] - a[1]) * (b[0] - a[0]) > (b[1] - a[1]) * (c[0] - a[0])
    return ccw(p1, p3, p4) != ccw(p2, p3, p4) and ccw(p1, p2, p3) != ccw(p1, p2, p4)


def test_subway_way_is_a_low_clearance_road_under_seven_bridged_railway_ways():
    nodes, ways = _roads()
    w = ways[SUBWAY_WAY]
    assert w["tags"]["highway"] == "secondary" and w["tags"]["maxheight"] == "2.3"
    pts = [nodes[n] for n in w["nodes"]]
    rail = [r for r in ways.values() if r["tags"].get("railway")]
    hit = set()
    for a, b in zip(pts, pts[1:]):
        for r in rail:
            rp = [nodes[n] for n in r["nodes"]]
            if any(_cross(a, b, x, y) for x, y in zip(rp, rp[1:])):
                hit.add(r["id"])
    assert len(hit) == 7
    assert all(ways[i]["tags"].get("bridge") == "yes" and ways[i]["tags"].get("layer") == "1" for i in hit)


def test_subway_node_sits_on_the_real_underpass_not_the_station():
    nodes, ways = _roads()
    pts = [nodes[n] for n in ways[SUBWAY_WAY]["nodes"]]
    n = geo.NODES["andheri_subway"]
    assert (n["lat"], n["lon"]) == (19.1242, 72.8473)
    assert _dist_to_polyline_m((n["lat"], n["lon"]), pts) < 15          # on the way
    old = (19.1195, 72.8468)                                              # previous pin
    assert _dist_to_polyline_m(old, pts) > 400                            # was ~520 m off


def test_subway_edge_lengths_are_now_osm_derived_not_hand_typed():
    # Stage 1b: the subway move changed no travel time because edge lengths were hand-set (0.9, 0.4).
    # Stage 1d (hybrid rebuild) replaced them with real OSM route lengths: 1.85 and 1.13 km.
    edges = {(a, b): L for a, b, _n, L, _l, _f in geo.EDGES}
    assert edges[("andheri_subway", "gundavali")] == 1.85
    assert edges[("andheri_station_e", "andheri_subway")] == 1.13


def test_facility_shortlist_matches_the_osm_file():
    sl = MANIFEST["facility_shortlist"]
    fac = {e["type"][0] + str(e["id"]): e
           for e in json.loads((ROOT / "data/raw/osm_facilities_andheri_east.json").read_text())["elements"]}
    assert len(sl["hospitals"]) == 14
    names = [h["name"] for h in sl["hospitals"]]
    assert not any(k in n.lower() for n in names for k in ("sevenhills", "esic", "sanjanwala", "saurabh"))
    for h in sl["hospitals"]:
        e = fac[h["osm_id"]]
        assert e["tags"]["name"] == h["name"]
        la = e.get("lat") or e["center"]["lat"]; lo = e.get("lon") or e["center"]["lon"]
        assert (la, lo) == (h["lat"], h["lon"])
        assert all(d in fac for d in h["duplicate_osm_ids"])
        assert h["capacity"] == "SIMULATED" and h["role"].startswith("SIMULATED")
    assert sl["status"] == "applied"                         # Stage 1d: hospitals are in geography.NODES
    assert {d["id"] for d in MANIFEST["modelling_decisions"]} >= {"merge_sahar_t2", "subway_zone_move"}


# ---- Stage 1c: depot move and Sahar/T2 merge ---------------------------------------------------

DEPOT_RELATION = 21105810


def test_depot_is_anchored_to_the_osm_fire_station_and_not_the_old_chakala_point():
    fac = json.loads((ROOT / "data/raw/osm_facilities_andheri_east.json").read_text())["elements"]
    rel = next(e for e in fac if e["type"] == "relation" and e["id"] == DEPOT_RELATION)
    assert rel["tags"]["amenity"] == "fire_station"
    d = geo.NODES[geo.DEPOT]
    assert geo.DEPOT == "depot_marol_fire_brigade" and "depot_bmc" not in geo.NODES
    assert _haversine_m((d["lat"], d["lon"]), (rel["center"]["lat"], rel["center"]["lon"])) < 60
    assert _haversine_m((d["lat"], d["lon"]), (19.1123, 72.8600)) > 1500       # old pin was ~2 km west
    # location is sourced; role/fleet are not, and the node must keep saying so
    assert "SIMULATED" in d["note"] and "21105810" in d["note"]
    assert d["resources"] == 10                                                 # simulated count, unchanged


def test_depot_edge_length_matches_the_osm_roads_extract():
    import importlib.util
    spec = importlib.util.spec_from_file_location("derive", ROOT / "scripts/derive_depot_edge.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    km, snap_a, snap_b, _names, _hw = mod.route_km((19.1095612, 72.877878), (19.1091, 72.8778))
    edge = {(a, b): L for a, b, _n, L, _l, _f in geo.EDGES}[(geo.DEPOT, "marol_naka")]
    assert abs(edge - km) <= 0.01 and snap_a < 100 and snap_b < 100
    # only the depot's own edge is derived; every other length is still hand-typed
    assert not [e for e in geo.EDGES if "depot_bmc" in e[:2]]


def test_unsupported_and_excluded_hospitals_are_gone_from_the_world():
    # Stage 1d: hosp_cooper_annex (name did not match its id; west of the tracks) and hosp_sevenhills
    # (not operating; coordinates 914 m off) were replaced by the 14-hospital shortlist.
    assert "hosp_cooper_annex" not in geo.NODES and "hosp_sevenhills" not in geo.NODES
    assert not [e for e in geo.EDGES if "cooper" in e[0] + e[1] or "sevenhills" in e[0] + e[1]]


def test_sahar_and_airport_t2_are_one_node():
    assert "airport_t2" not in geo.NODES
    assert geo.NODES["sahar"]["name"] == "Sahar / Airport T2 approach"
    assert not [e for e in geo.EDGES if "airport_t2" in e[:2]]
    # Stage 1c left 17 nodes / 18 edges. Stage 1d: -2 old hospitals, +14 shortlist hospitals; their edges likewise.
    assert len(geo.NODES) == 29 and len(geo.EDGES) == 30


def _haversine_m(a, b):
    p = math.pi / 180
    x = math.sin((b[0]-a[0])*p/2)**2 + math.cos(a[0]*p)*math.cos(b[0]*p)*math.sin((b[1]-a[1])*p/2)**2
    return 2 * 6371000 * math.asin(math.sqrt(x))


def test_ward_office_is_not_in_osm_so_the_pin_stays_single_source():
    d = json.loads((ROOT / "data/raw/osm_ward_office_check.json").read_text())
    pin = (19.12036, 72.85236)
    for e in d["elements"]:
        t = e.get("tags", {})
        la = e.get("lat") or e.get("center", {}).get("lat"); lo = e.get("lon") or e.get("center", {}).get("lon")
        if la is None or _haversine_m(pin, (la, lo)) > 600:
            continue
        # nothing within 600 m is a named civic office or town hall
        assert not t.get("name") or t.get("office") != "government", e["id"]
        assert t.get("amenity") != "townhall", e["id"]
    by = {c["id"]: c for c in MANIFEST["claims"]}
    assert by["ward_office_pin"]["status"] == "address_confirmed_pin_single_source"


def test_hospital_exclusions_and_second_sources_are_recorded():
    by_s = {s["id"]: s for s in MANIFEST["sources"]}
    by_c = {c["id"]: c for c in MANIFEST["claims"]}
    for sid in ("mcgm_private_nursing_homes_register", "mcgm_fire_brigade_rti_station_list",
                "medicaldialogues_sevenhills_2026", "fpj_esic_andheri_2026"):
        assert by_s[sid]["status"] == "checked" and by_s[sid]["known_limits"], sid   # checked, never 'used'
        assert by_s[sid]["file"] is None                                            # web pages, not stored files
    assert set(by_c["excluded_sevenhills_esic"]["evidence"]) == {"medicaldialogues_sevenhills_2026", "fpj_esic_andheri_2026"}
    assert "mcgm_private_nursing_homes_register" in MANIFEST["facility_shortlist"]["tier1_second_source_note"]


# ---- Stage 1d: hospital shortlist applied; hybrid road-length rebuild --------------------------

def test_every_shortlist_hospital_is_a_node_with_osm_location_and_simulated_capacity():
    sl = {h["key"]: h for h in MANIFEST["facility_shortlist"]["hospitals"]}
    nodes = {n: d for n, d in geo.NODES.items() if d["kind"] == "hospital"}
    assert set(nodes) == {"hosp_" + k for k in sl}
    for k, h in sl.items():
        n = nodes["hosp_" + k]
        assert (n["lat"], n["lon"]) == (h["lat"], h["lon"]) and n["osm_id"] == h["osm_id"]
        assert n["name"] == h["name"] and "SIMULATED" in n["note"]
    assert {n["capacity"] for n in nodes.values()} == {20}         # one placeholder tier, simulated
    degree = {}
    for a, b, *_ in geo.EDGES:
        degree[a] = degree.get(a, 0) + 1; degree[b] = degree.get(b, 0) + 1
    assert all(degree[n] == 1 for n in nodes)                      # each hospital hangs off one junction


def test_junction_edge_lengths_equal_the_osm_route_length():
    import importlib.util
    spec = importlib.util.spec_from_file_location("el", ROOT / "scripts/derive_edge_lengths.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    g, nodes = mod.build()
    checked = 0
    for a, b, _n, km, _l, _f in geo.EDGES:
        ka, kb = geo.NODES[a]["kind"], geo.NODES[b]["kind"]
        if "shelter" in (ka, kb) or "hospital" in (ka, kb) or "depot" in (ka, kb):
            continue                                              # placeholders / depot / hospital links checked elsewhere
        r = mod.route(g, nodes, geo.NODES[a], geo.NODES[b])[0]
        assert abs(r - km) <= 0.005, (a, b, r, km)
        checked += 1
    assert checked == 13


def test_shelter_links_remain_hand_typed_placeholders():
    edges = {(a, b): L for a, b, _n, L, _l, _f in geo.EDGES}
    assert edges[("jb_nagar", "shelter_jb_nagar")] == 0.3 and edges[("marol_pipeline", "shelter_marol")] == 0.4
