"""
Andheri East study-area geography.

IMPORTANT — data provenance (read this before trusting any number here):

  * Node PLACE NAMES refer to real places in Andheri East, Mumbai, at
    approximately their real positions. They are NOT all audited: the audit
    (see data/manifest.json and README) found the SevenHills pin ~914 m off,
    the "Cooper annex" name wrong, and the two shelters unsourced. Only the
    andheri_subway node (OSM way 1122281531) and the depot location (Marol fire
    brigade, OSM relation 21105810) are anchored to OSM objects here.

  * The ROAD GRAPH (which junctions connect to which, via which named road)
    is built by hand from well-known arterials (Western Express Highway,
    Andheri-Kurla Road, Marol Maroshi Road, Sahar Road, J.B. Nagar Road,
    Chakala Road) and is a simplified skeleton, not a full digitized street
    network.

  * The DRAINAGE NETWORK (nallah segments, capacities, blockage %) and the
    two flagged chokepoints ("Bridge 1" / "Bridge 2") are SYNTHETIC. BMC does
    not publish drain-asset-level GIS data, and this sandbox has no network
    path to pull a live OpenStreetMap/Overpass extract (only package
    registries are reachable; nothing else, including BMC's own portals, is
    reachable from code here). The drainage layer is illustrative, in the
    same spirit as the hackathon deck's own "illustrative prototype values —
    not measured real-world results" scenario slides.

  * FLOOD / ML LABELS used to train the prediction model come from this
    project's own hydraulic-proxy simulator (see simulator.py), not from
    real BMC flood records.

Treat this module as "real place, modeled network" — good enough for a
demo that is honestly anchored to Andheri East, not a certified hydraulic
model.
"""

from __future__ import annotations
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Nodes: junctions, facilities, depot. Coordinates are approximate real-world
# positions (decimal degrees, WGS84).
# ---------------------------------------------------------------------------

NODES = {
    # --- the flood-prone chokepoint the whole deck is anchored on ---
    "andheri_subway": dict(
        name="Andheri Subway", lat=19.1242, lon=72.8473, kind="chokepoint",
        note="Rail underpass linking Andheri West and Andheri East; the "
             "real-world flood hotspot (25-30x/monsoon per BMC) this project "
             "is built around. Position moved (Stage 1b) from the station-area "
             "point 19.1195,72.8468 to the midpoint of OSM way 1122281531 "
             "(unnamed in OSM; maxheight=2.3; passes under 7 railway ways). "
             "Geometry-confirmed; the name 'Andheri Subway' is an inference.",
    ),
    "andheri_station_e": dict(
        name="Andheri Station (East)", lat=19.1171, lon=72.8466, kind="junction",
    ),
    "gundavali": dict(
        name="Gundavali Junction", lat=19.1198, lon=72.8580, kind="junction",
    ),
    "chakala": dict(
        name="Chakala (W.E. Highway x Andheri-Kurla Rd)", lat=19.1115, lon=72.8609,
        kind="junction",
    ),
    "midc_marol": dict(
        name="Andheri East MIDC / Marol Industrial Area", lat=19.1183, lon=72.8634,
        kind="junction",
    ),
    "seepz": dict(
        name="SEEPZ", lat=19.1197, lon=72.8697, kind="junction",
    ),
    "jb_nagar": dict(
        name="J.B. Nagar", lat=19.1066, lon=72.8687, kind="junction",
    ),
    "marol_naka": dict(
        name="Marol Naka", lat=19.1091, lon=72.8778, kind="junction",
    ),
    "kondivita": dict(
        name="Kondivita", lat=19.1115, lon=72.8740, kind="junction",
    ),
    "sahar": dict(
        name="Sahar / Airport T2 approach", lat=19.0996, lon=72.8656,
        kind="junction",
        note="Merged node (owner decision 2026-12-05): the former 'sahar' and "
             "'airport_t2' junctions are ~67 m apart on OSM roads (real route "
             "~0.06 km), so they are one junction. The hand-typed 0.4 km "
             "'Airport Approach Road' edge is removed. Position is the former "
             "'sahar' position.",
    ),
    "saki_naka": dict(
        name="Saki Naka", lat=19.1021, lon=72.8877, kind="junction",
    ),
    "marol_pipeline": dict(
        name="Marol Pipeline Road", lat=19.1140, lon=72.8820, kind="junction",
    ),

    # --- critical facilities (resources / demand endpoints) ---
    "hosp_sunita": dict(
        name='Sunita Hospital, Mumbai', lat=19.1292206, lon=72.8601158, kind="hospital",
        capacity=20, osm_id='n7063077062', tier=1,
        note="LOCATION from OSM (n7063077062); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "hosp_hajari": dict(
        name='Hajari Hospital', lat=19.129543, lon=72.853012, kind="hospital",
        capacity=20, osm_id='n7663961489', tier=1,
        note="LOCATION from OSM (n7663961489); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "hosp_shakuntala": dict(
        name='Shakuntala Memorial Surgical Childerns and General Hospital', lat=19.1277787, lon=72.8625767, kind="hospital",
        capacity=20, osm_id='n7064716703', tier=1,
        note="LOCATION from OSM (n7064716703); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "hosp_sugun": dict(
        name='Sugun Hospital Multispeciality Diagnostic, Icu', lat=19.1171996, lon=72.8827469, kind="hospital",
        capacity=20, osm_id='n7051825616', tier=1,
        note="LOCATION from OSM (n7051825616); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "hosp_mukund": dict(
        name='Mukund Hospital', lat=19.111503, lon=72.8723931, kind="hospital",
        capacity=20, osm_id='n4216741290', tier=1,
        note="LOCATION from OSM (n4216741290); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "hosp_jivan_vikas": dict(
        name='Jevan Vikas Hospital', lat=19.1106501, lon=72.8483274, kind="hospital",
        capacity=20, osm_id='n1347550460', tier=1,
        note="LOCATION from OSM (n1347550460); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "hosp_medicare": dict(
        name='Medicare Hospital', lat=19.108448, lon=72.877743, kind="hospital",
        capacity=20, osm_id='n7663961402', tier=1,
        note="LOCATION from OSM (n7663961402); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "hosp_kiran_care": dict(
        name='Kiran Care and Cure Hospital', lat=19.10681, lon=72.8655446, kind="hospital",
        capacity=20, osm_id='n7051176229', tier=1,
        note="LOCATION from OSM (n7051176229); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "hosp_paramount": dict(
        name='Paramount General Hospital and ICU', lat=19.1038328, lon=72.8869003, kind="hospital",
        capacity=20, osm_id='n14208365745', tier=1,
        note="LOCATION from OSM (n14208365745); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "hosp_jp": dict(
        name='J.P Hospital, Mumbai', lat=19.1012531, lon=72.8853004, kind="hospital",
        capacity=20, osm_id='n7052525501', tier=1,
        note="LOCATION from OSM (n7052525501); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "hosp_central": dict(
        name='Central Hospital & Child Care Centre', lat=19.1002971, lon=72.8829976, kind="hospital",
        capacity=20, osm_id='n7663961482', tier=1,
        note="LOCATION from OSM (n7663961482); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "hosp_tiwari": dict(
        name='Tiwari Hospital', lat=19.09722, lon=72.888041, kind="hospital",
        capacity=20, osm_id='n4326473789', tier=1,
        note="LOCATION from OSM (n4326473789); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "hosp_goel": dict(
        name='Goel Hospital', lat=19.1100591, lon=72.8642115, kind="hospital",
        capacity=20, osm_id='n7086532370', tier=2,
        note="LOCATION from OSM (n7086532370); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "hosp_criticare": dict(
        name='CritiCare Hospital', lat=19.1180803, lon=72.8505516, kind="hospital",
        capacity=20, osm_id='n7663961404', tier=2,
        note="LOCATION from OSM (n7663961404); identity from OSM plus a second source "
             "(see data/manifest.json facility_shortlist). ROLE as a checkpoint and the "
             "CAPACITY (placeholder 20, the legacy optimizer's hospital default) are SIMULATED.",
    ),
    "shelter_jb_nagar": dict(
        name="J.B. Nagar Municipal Shelter", lat=19.1060, lon=72.8700,
        kind="shelter", capacity=150,
    ),
    "shelter_marol": dict(
        name="Marol Municipal School Shelter", lat=19.1118, lon=72.8795,
        kind="shelter", capacity=120,
    ),
    "depot_marol_fire_brigade": dict(
        name="Marol Fire Brigade (simulated response depot)",
        lat=19.1096, lon=72.8779, kind="depot", resources=10,
        note="LOCATION is source-backed: OSM relation 21105810 (fire_station, "
             "centre 19.10956/72.87788). ROLE as a response depot, the FLEET "
             "and the 10 units are SIMULATED, chosen by us; no source says this "
             "station stages flood response this way. Replaces the former "
             "'BMC Disaster Response Depot, Chakala' point, which had no source.",
    ),
}

# ---------------------------------------------------------------------------
# Edges: (node_a, node_b, road_name, length_km, lanes, is_chokepoint)
# is_chokepoint marks the two single-point-of-failure links the FloodOps
# narrative revolves around: Bridge 1 (Andheri Subway) and Bridge 2 (a second,
# independent chokepoint on the alternate route toward Marol / SEEPZ).
# ---------------------------------------------------------------------------

EDGES = [
    # Hybrid rebuild: junction-to-junction lengths are real OSM route lengths
    # (scripts/derive_edge_lengths.py; checked roads extract, straight segment
    # lengths, undirected, drivable classes, service roads excluded, endpoints
    # snapped to the nearest OSM road node). Hospital links: real OSM route to
    # the nearest skeleton junction. Shelter links stay hand-typed (the shelters
    # are unverified placeholders). Lanes are unchanged (hand-typed).
    ("andheri_station_e", "andheri_subway", "Station Road", 1.13, 2, None),
    ("andheri_subway", "gundavali", "W.E. Highway service road", 1.85, 2, "bridge_1"),
    ("gundavali", "chakala", "W.E. Highway", 1.37, 4, None),
    ("gundavali", "seepz", "Andheri-Kurla Road", 2.18, 3, None),
    ("chakala", "midc_marol", "MIDC Central Road", 1.17, 2, None),
    ("midc_marol", "seepz", "Marol Maroshi Road", 0.86, 2, None),
    ("seepz", "kondivita", "Marol Maroshi Road", 1.73, 2, None),
    ("kondivita", "jb_nagar", "J.B. Nagar Road", 1.21, 2, None),
    ("kondivita", "marol_naka", "Andheri-Kurla Road", 0.69, 3, "bridge_2"),
    ("jb_nagar", "sahar", "Sahar Road", 1.04, 2, None),
    ("marol_naka", "marol_pipeline", "Marol Pipeline Road", 1.04, 2, None),
    ("depot_marol_fire_brigade", "marol_naka", "Maroshi Village Road", 0.19, 2, None),
    ("marol_pipeline", "shelter_marol", "Marol Pipeline Road", 0.4, 2, None),
    ("marol_naka", "saki_naka", "Andheri-Kurla Road", 1.46, 3, "bridge_3"),
    ("jb_nagar", "shelter_jb_nagar", "J.B. Nagar Road", 0.3, 2, None),
    ("gundavali", "jb_nagar", "Gundavali Link Road", 2.63, 2, None),
    ("andheri_subway", "hosp_sunita", "OSM route to nearest skeleton junction", 1.83, 2, None),
    ("andheri_subway", "hosp_hajari", "OSM route to nearest skeleton junction", 1.12, 2, None),
    ("midc_marol", "hosp_shakuntala", "OSM route to nearest skeleton junction", 1.4, 2, None),
    ("marol_pipeline", "hosp_sugun", "OSM route to nearest skeleton junction", 0.57, 2, None),
    ("kondivita", "hosp_mukund", "OSM route to nearest skeleton junction", 0.53, 2, None),
    ("andheri_station_e", "hosp_jivan_vikas", "OSM route to nearest skeleton junction", 0.91, 2, None),
    ("marol_naka", "hosp_medicare", "OSM route to nearest skeleton junction", 0.09, 2, None),
    ("jb_nagar", "hosp_kiran_care", "OSM route to nearest skeleton junction", 0.4, 2, None),
    ("saki_naka", "hosp_paramount", "OSM route to nearest skeleton junction", 0.35, 2, None),
    ("saki_naka", "hosp_jp", "OSM route to nearest skeleton junction", 0.76, 2, None),
    ("saki_naka", "hosp_central", "OSM route to nearest skeleton junction", 0.98, 2, None),
    ("saki_naka", "hosp_tiwari", "OSM route to nearest skeleton junction", 0.53, 2, None),
    ("jb_nagar", "hosp_goel", "OSM route to nearest skeleton junction", 1.0, 2, None),
    ("andheri_station_e", "hosp_criticare", "OSM route to nearest skeleton junction", 0.63, 2, None),
]

DEPOT = "depot_marol_fire_brigade"
HOSPITALS = [n for n, d in NODES.items() if d["kind"] == "hospital"]
SHELTERS = [n for n, d in NODES.items() if d["kind"] == "shelter"]

# ---------------------------------------------------------------------------
# Catchments / flood zones for the drainage + prediction layer. Each
# catchment is centered near a cluster of real junctions above, so the
# flood-impact map lines up with the real road layout even though the
# drainage topology itself is synthetic.
# ---------------------------------------------------------------------------

CATCHMENTS = {
    "zone_subway": dict(
        name="Andheri Subway / Gundavali", center_node="andheri_subway",
        population_density=1.0, elevation_m=4.5,
    ),
    "zone_chakala": dict(
        name="Chakala / MIDC", center_node="chakala",
        population_density=0.6, elevation_m=6.0,
    ),
    "zone_seepz": dict(
        name="SEEPZ / Kondivita", center_node="seepz",
        population_density=0.5, elevation_m=7.5,
    ),
    "zone_marol": dict(
        name="Marol Naka / Marol Pipeline", center_node="marol_naka",
        population_density=0.9, elevation_m=5.0,
    ),
    "zone_jb_nagar": dict(
        name="J.B. Nagar / Sahar", center_node="jb_nagar",
        population_density=0.8, elevation_m=5.5,
    ),
    "zone_saki_naka": dict(
        name="Saki Naka", center_node="saki_naka",
        population_density=0.7, elevation_m=6.5,
    ),
}

# ---------------------------------------------------------------------------
# Synthetic drainage network: one drain segment per catchment, each with a
# baseline capacity (L/s) and a blockage fraction. This is intentionally
# simple (one node per catchment) -- the intervention simulator operates on
# this layer; see simulator.py.
# ---------------------------------------------------------------------------

DRAIN_SEGMENTS = {
    "zone_subway":   dict(capacity_l_s=220, blockage=0.40, has_secondary=False),
    "zone_chakala":  dict(capacity_l_s=260, blockage=0.15, has_secondary=False),
    "zone_seepz":    dict(capacity_l_s=300, blockage=0.10, has_secondary=True),
    "zone_marol":    dict(capacity_l_s=200, blockage=0.30, has_secondary=False),
    "zone_jb_nagar": dict(capacity_l_s=240, blockage=0.20, has_secondary=False),
    "zone_saki_naka":dict(capacity_l_s=260, blockage=0.15, has_secondary=False),
}
