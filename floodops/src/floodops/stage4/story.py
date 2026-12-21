"""Stage 4: the SCRIPTED INCIDENT STORIES and the data the dashboard reads (SYNTHETIC; prototype).

WHAT IT IS. A scenario script that feeds the coordinator (`cycle.Cycle`) the sequence the project is about, and exports everything the
dashboard shows as one plain data structure. It contains no engine logic: every prediction, state, plan and number in the export comes
from the ML engines, the adaptation engine and the optimization engine running for real. The script only decides WHICH information
arrives WHEN (that is the scenario), exactly as a live feed would.

THE STORY (one run per drainage setting). 1 forecast + flood confirmed -> Plan A; 2 first failure confirmed -> Adapted Plan A;
3 the ML engine warns of link flood-block risk -> the optimizer prepares contingency plans (not active); 4 a second failure is
confirmed -> the optimizer activates the plan it prepared for exactly that failure set (or replans).

LABELS THE DASHBOARD MUST CARRY (also written into the export).
  * The two failed links are SCRIPTED INPUTS (the Family 2 pair), not ML predictions. The ML link risk is a flood-blocking estimate.
  * The planning network of this scenario excludes flood-caused closures (Family 2 design), so the optimizer plans on the confirmed
    failures only; the ML flood-block risk is the WARNING that triggers contingency preparation.
  * Everything is simulator-based. Demand is a simulated index, not people. No real-world accuracy is claimed.
"""
from __future__ import annotations

import copy
import json
import pathlib
from . import cycle as CY
from . import link_risk as LR
from . import operational_state as OS
from . import response as RS
from . import whatif as WI
from .. import geography as geo
from .. import simulator as sim
from ..impact_prediction import train_impact_models
from ..world import build_world
from ..world.residual import build_residual_state, link_zone_map
from . import bridge as BR
from . import fleetplan as FP
from . import people as PE
from . import closure as C

LABEL = "SYNTHETIC"
FIRST_FAILURE, SECOND_FAILURE = "bridge_2", "bridge_1"      # SCRIPTED INPUT: the Family 2 pair (not ML predictions)
FORECAST_RAIN_MM_HR, UNITS, SERVICE_TIME_MIN = 60, 10, 20    # the reference configuration used across Stage 4
DRAINAGE_SETTINGS = {"none": "none", "combine": "combine"}   # drainage setting -> the intervention applied in every zone
# story name -> (drainage, rain mm/hr, units, service time min). All three are ordinary runs of the real engines; "part2" is the one
# configuration found (by scanning, no threshold changed) where the agreed rule picks Part 2 over Part 1.
STORY_CONFIGS = {"none": ("none", FORECAST_RAIN_MM_HR, UNITS, SERVICE_TIME_MIN),
                 "combine": ("combine", FORECAST_RAIN_MM_HR, UNITS, SERVICE_TIME_MIN),
                 "part2": ("combine", 60, 4, 25),
                 # found by scanning (no threshold changed): ML flags the second bridge, Plan B Part 1 and Part 2 are prepared and stress-tested
                 # before the failure, and after the failure is confirmed the agreed rule picks Part 2 on a real trade-off.
                 "prepared": ("none", 90, 8, 25)}

NOTES = [
    "SYNTHETIC / SIMULATED: all data is simulated; the ML models are trained on simulator output, not real incidents.",
    "The two failed links are scripted scenario inputs (Family 2), not ML predictions.",
    "The ML 'risk' is the estimated chance a road is flood-blocked by the simulator's rule; it is not structural bridge failure.",
    "The planning network excludes flood-caused closures (Family 2 design): the optimizer plans on confirmed failures only.",
    "Demand is a simulated index, not people. Capacity per unit is fixed from the no-intervention reference.",
    "Decision support only: a human operator accepts or overrides every recommendation.",
]


def story_script(rain=FORECAST_RAIN_MM_HR):
    """The scripted steps: (key, title, plain-language story, what arrives). `arrives` is resolved by `run_story`."""
    return [
        ("forecast", "Forecast and confirmed flood",
         "The ML engine predicts which zones will be hit and how much response they need. The flood is confirmed. The optimizer reads "
         "the state, checks the roads and travel times itself, and makes Plan A, which it recommends before the water arrives."),
        ("first_failure", "First failure confirmed",
         "A bridge is confirmed failed. The adaptation engine records it and notifies. The optimizer decides for itself that Plan A is "
         "affected and repairs it (Adapted Plan A)."),
        ("ml_warning", "ML warns of more road risk",
         "The ML engine estimates which roads are likely to be flood-blocked. The optimizer considers each flagged road as a possible "
         "next failure and prepares a contingency plan where the current plan would break. Prepared plans are NOT active."),
        ("second_failure", "Second failure confirmed",
         "Another link is confirmed failed. The optimizer checks the plan it prepared for exactly this failure set against the real "
         "network and, if still valid, activates it; otherwise it replans (Plan B Part 1 or Part 2)."),
        ("validate_approve", "Validate and operator approval",
         "The plan in force is checked again by separate code against the confirmed failures. Then a human operator accepts it or overrides "
         "it. Nothing is implemented by the system itself: this is decision support only."),
    ]


def run_story(runner, link_models, drainage: str = "none", rain: float = FORECAST_RAIN_MM_HR, units: int = UNITS,
              service_time: float = SERVICE_TIME_MIN) -> dict:
    """Run the incident story with the real engines and return its snapshots. `runner` supplies the world, the ML impact models and
    the capacity convention (capacity per unit = D_ref / 10, fixed from the no-intervention reference)."""
    if drainage not in DRAINAGE_SETTINGS:
        raise ValueError(f"unknown drainage setting {drainage!r}")
    world = runner.world
    iv = {z.zone_id: DRAINAGE_SETTINGS[drainage] for z in world.zones}
    settings = RS.ResponseSettings(service_time, runner.d_ref / 10)
    cy = CY.Cycle(world, settings, runner.models, link_models)
    script = {k: (t, s) for k, t, s in story_script(rain)}
    ups, impact = cy.ml_impact(rain, iv)
    cy.step("forecast", *script["forecast"], ups + [OS.UnitsObserved(units), OS.RainfallObserved(rain)], [impact], "scenario script")
    cy.step("first_failure", *script["first_failure"], [OS.LinkFailed(FIRST_FAILURE)], [], "scenario script (confirmed event)")
    ups, risk = cy.ml_link_risk(rain, iv)
    cy.step("ml_warning", *script["ml_warning"], ups, [risk], "ML link-risk engine (SYNTHETIC)")
    last = cy.step("second_failure", *script["second_failure"], [OS.LinkFailed(SECOND_FAILURE)], [], "scenario script (confirmed event)")
    pop = PE.zone_population(world)
    for s in cy.snapshots:                                   # approximate people layer (see people.py); the demand index stays as it was
        for z in s["optimizer"]["zones"]:
            z["population"] = pop[z["zone_id"]]
            z["people_at_risk"] = PE.people_at_risk(pop[z["zone_id"]], z.get("severity"))
    # step 5 changes nothing in the state or the decision: it re-checks and shows the plan in force (a copy of step 4 plus the read-outs)
    fin = copy.deepcopy(last)
    fin.update(key="validate_approve", index=len(cy.snapshots), title=script["validate_approve"][0], story=script["validate_approve"][1],
               notified=[], history_new=[])
    val = BR.validate_active(last, world.resources.depot_node, service_time)
    fin["bridge"] = dict(validation=val, plans=BR.plan_cards(last, world.resources.depot_node, service_time),
                         step_validation=[BR.validate_active(sn, world.resources.depot_node, service_time) for sn in cy.snapshots], clock_note=BR.CLOCK_NOTE, step_clock=BR.STEP_CLOCK,
                         timeline=BR.timeline_events(cy.snapshots, FIRST_FAILURE, SECOND_FAILURE, len(val), sum(c["passed"] for c in val)),
                         people=dict(label=PE.LABEL, source=PE.SOURCE, ward_population=PE.WARD_POPULATION),
                         why=BR.why_facts(last), second_failure_risk=last["state"]["predicted"]["link_failure_risk"].get(SECOND_FAILURE),
                         first_failure_risk=last["state"]["predicted"]["link_failure_risk"].get(FIRST_FAILURE))
    cy.snapshots.append(fin)
    return dict(drainage=drainage, intervention=DRAINAGE_SETTINGS[drainage], forecast_rain_mm_hr=rain, units=units,
                service_time_min=service_time, capacity_per_unit=round(settings.capacity_per_unit, 4),
                failure_links=dict(first=FIRST_FAILURE, second=SECOND_FAILURE), snapshots=cy.snapshots)


# ------------------------------------------------------------------------------------------------ the map and the drainage grid
OSM_ROADS = pathlib.Path(__file__).resolve().parents[3] / "data" / "raw" / "osm_roads_andheri_east.json"
OSM_ATTRIBUTION = "Road geometry (c) OpenStreetMap contributors, ODbL (data/raw/osm_roads_andheri_east.json)"
_ROAD_CLASS = {"motorway": "major", "motorway_link": "major", "trunk": "major", "trunk_link": "major", "primary": "major",
               "primary_link": "major", "secondary": "secondary", "secondary_link": "secondary", "tertiary": "tertiary",
               "tertiary_link": "tertiary", "residential": "minor", "unclassified": "minor", "living_street": "minor"}


def basemap(path: pathlib.Path = OSM_ROADS) -> dict:
    """Real OpenStreetMap road geometry of the study area, grouped by class, as an OFFLINE basemap for the dashboard map. Drawing only:
    no engine reads it. Footways, steps, paths and service roads are left out to keep the page small."""
    d = json.loads(path.read_text())
    nodes = {e["id"]: (e["lat"], e["lon"]) for e in d["elements"] if e["type"] == "node"}
    out: dict = {c: [] for c in ("major", "secondary", "tertiary", "minor")}
    for w in d["elements"]:
        c = _ROAD_CLASS.get(w["type"] == "way" and w.get("tags", {}).get("highway"))
        if not c:
            continue
        pts = []
        for n in w["nodes"]:
            if n in nodes:
                p = [round(nodes[n][0], 5), round(nodes[n][1], 5)]
                if not pts or pts[-1] != p:
                    pts.append(p)
        if len(pts) > 1:
            out[c].append(pts)
    return dict(attribution=OSM_ATTRIBUTION, roads=out)

def map_data(world) -> dict:
    routing = {l.link_id for l in C.routing_links(world)}
    zmap = link_zone_map(world)
    links = [dict(id=l.link_id, a=l.a, b=l.b, kind=l.kind, road=l.road, km=l.length_km, routing=l.link_id in routing, zone=zmap[l.link_id])
             for l in world.links]
    used = {x for l in links for x in (l["a"], l["b"])} | {z.center_node for z in world.zones} | {world.resources.depot_node}
    nodes = {n: dict(name=geo.NODES[n]["name"], lat=geo.NODES[n]["lat"], lon=geo.NODES[n]["lon"], kind=geo.NODES[n]["kind"]) for n in used}
    return dict(nodes=nodes, links=links, depot=world.resources.depot_node,
                zones=[dict(zone_id=z.zone_id, name=z.name, node=z.center_node, elevation_m=z.elevation_m,
                            density_index=z.population_density) for z in world.zones])


RAIN_GRID = (20, 30, 40, 45, 50, 60, 70, 80, 90, 100)
DBLOCK_GRID = (0.15, 0.30, 0.50, 0.75)


def drainage_grid(world, service_time: float = SERVICE_TIME_MIN) -> dict:
    """The drainage simulator's output for every rainfall x intervention (the same intervention in every zone, or one zone treated),
    with the roads it closes and whether the depot still reaches the zones. Closures use the existing rule (`grid.speed_multiplier`)."""
    from . import grid as G
    from . import planning as P
    depot = world.resources.depot_node
    zones = [z.zone_id for z in world.zones]
    scopes = [("all", i, {z: i for z in zones}) for i in sim.INTERVENTIONS]
    scopes += [(z, i, {z: i}) for z in zones for i in sim.INTERVENTIONS[1:]]
    data = {}
    for r in RAIN_GRID:
        for scope, iv, ivmap in scopes:
            st = build_residual_state(world, r, ivmap)
            zs = {z.zone_id: dict(level=z.water_level_m, risk=z.risk, severity=z.severity, intervention=z.intervention,
                                  inflow=z.drainage.inflow_l_s, effective_capacity=z.drainage.effective_capacity_l_s,
                                  reduction_pct=z.drainage.flood_reduction_pct) for z in st.zones}
            depth = C.link_depths(world, st)
            per = {}
            for d in DBLOCK_GRID:
                mult = {l: G.speed_multiplier(depth[l], d, None) for l in depth}
                g = C.effective_graph(world, mult)
                cands = P.candidate_routes(world, g, depot, service_time)
                per[str(d)] = dict(closed=sorted(l for l, m in mult.items() if m == 0), depot_access=C.depot_has_access(world, g),
                                   zone_access={z: ("reachable" if isinstance(v, list) else v) for z, v in cands.items()})
            data[f"{r}|{scope}|{iv}"] = dict(zones=zs, d=per)
    return dict(label=LABEL, rain=list(RAIN_GRID), d_block=list(DBLOCK_GRID), interventions=list(sim.INTERVENTIONS),
                max_level_m=sim.MAX_WATER_LEVEL_M, reference_rain_mm_hr=sim.REFERENCE_RAINFALL_MM_HR, service_time_min=service_time,
                note="modelled water-level change from a hydraulic PROXY; not water movement between zones, not a calibrated model",
                data=data)


# ------------------------------------------------------------------------------------------------ the what-if gallery
def _zone(name, people, units, minutes, note=""):
    return WI.WhatIfZone(name, people, units, minutes, note)


def whatif_gallery() -> list:
    """Illustrative HYPOTHETICAL scenarios run through the real what-if engine (every input is entered, none is real)."""
    a = lambda b_units=30: (_zone("Zone A", 46, 20, 15, "ambulances"), _zone("Zone B", 37, b_units, 18, "fire brigades"))
    items = [
        ("Two zones, enough units", "Both zones fit in the pool, so both are served.",
         WI.WhatIfScenario(a(), 50, 20, "pool of 50")),
        ("Two zones, a tighter pool", "Only one zone fits. The optimizer saves the most people.",
         WI.WhatIfScenario(a(), 30, 20, "pool of 30")),
        ("Zone B needs 10 more units", "Same pool of 50, but Zone B now needs 40 units: both no longer fit.",
         WI.WhatIfScenario(a(40), 50, 20, "pool of 50, B needs 40")),
        ("Zone B is slower to reach", "Zone B's response time rises past the 20 minute limit, so it cannot be served at all.",
         WI.WhatIfScenario((_zone("Zone A", 46, 20, 15, "ambulances"), _zone("Zone B", 37, 30, 24, "fire brigades")), 50, 20,
                           "B 24 min")),
        ("Three zones, one pool", "Three zones compete for one pool; the optimizer picks the combination that saves the most people.",
         WI.WhatIfScenario(a() + (_zone("Zone C", 30, 25, 12, "rescue teams"),), 50, 20, "three zones")),
    ]
    out, base = [], None
    for title, blurb, scn in items:
        res = WI.solve_whatif(scn)
        if base is None:
            base = (title, res)
        out.append(dict(title=title, blurb=blurb, scenario=dict(label=scn.label, units_available=scn.units_available,
                        time_limit_min=scn.time_limit_min,
                        zones=[dict(name=z.name, people=z.people, units_needed=z.units_needed, minutes=z.minutes, note=z.note)
                               for z in scn.zones]), result=res.as_dict(),
                        compared_with=None if base[0] == title else base[0],
                        change=None if base[0] == title else WI.what_changed(base[1], res)))
    return out


# ------------------------------------------------------------------------------------------------ the resource-allocation presets
def allocation_data(world) -> dict:
    """The six hypothetical presets, run through the real allocation engine. Zone names come from the world; every number is entered."""
    names = [z.name for z in world.zones]
    presets = []
    for p in FP.PRESETS:
        s = FP.preset_scenario(p, names)
        presets.append(dict(key=p["key"], title=p["title"], blurb=p["blurb"], situation=p["situation"], context=p["context"], scenario=FP.as_dict(s), result=FP.solve(s)))
    return dict(label=FP.LABEL, rule=FP.RULE, preset_source=FP.PRESET_SOURCE, manual_source=FP.MANUAL_SOURCE, zones=[dict(zone_id=z.zone_id, name=z.name) for z in world.zones],
                fleets_default=dict(FP.FLEETS_DEFAULT), time_limit_min=20, max_zones=FP.MAX_ZONES, presets=presets)


# ------------------------------------------------------------------------------------------------ everything the dashboard reads
def build_dashboard_data(runner=None) -> dict:
    from .runner import Runner
    runner = runner or Runner()
    link_models = LR.train_link_risk_models()
    world = runner.world
    return dict(
        label=LABEL, notes=NOTES, map=map_data(world), basemap=basemap(),
        stories={name: run_story(runner, link_models, *cfg) for name, cfg in STORY_CONFIGS.items()},
        ml_metrics=dict(impact=runner.models.metrics, link_risk=link_models.metrics),
        risk_threshold=RS.RISK_THRESHOLD, drainage=drainage_grid(world), whatif_gallery=whatif_gallery(), allocation=allocation_data(world),
        gates_not_evaluated=list(RS.GATES_NOT_EVALUATED))
