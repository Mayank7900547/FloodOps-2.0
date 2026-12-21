"""Replace the dashboard's people layer (zone population, people at risk, people reached/unreached) with the census-based zone estimates,
and embed the prabhag-assignment ranges.  Works on the parsed embedded dashboard data `D` (a dict).  Idempotent: every value is recomputed
from zone severity and the served-zone sets, never scaled from the previous value.

  people_at_risk(zone)   = round(population x clamp(severity, 0, 1))                    (same rule as stage4/people.py)
  people_reached(plan)   = sum of people_at_risk of the plan's served zones               (never from the demand index)
  people_unreached(plan) = sum of people_at_risk of all other zones
Ranges: each prabhag may belong to its assigned zone or to any 2nd-nearest zone within 25% of the nearest distance (see prabhag_assignment_review.csv);
the range for any set of zones is the exact minimum and maximum of the people figure over those choices (computed in the page; data embedded here).
"""
import csv, json

def clamp(x): return min(1.0, max(0.0, float(x)))

def people_at_risk(pop, sev): return None if sev is None else int(round(pop * clamp(sev)))

def verify_old_rules(D, old_pop):
    """Recompute the ORIGINAL numbers from the legacy populations; raises if the rules above do not reproduce the engine's own values."""
    n = 0
    for st in D["stories"].values():
        for sn in st["snapshots"]:
            zs = sn["optimizer"]["zones"]
            for z in zs:
                assert z["population"] == old_pop[z["zone_id"]], (z["zone_id"], z["population"])
                assert z["people_at_risk"] == people_at_risk(z["population"], z.get("severity")), (z["zone_id"], z["people_at_risk"], z["population"], z.get("severity")); n += 1
            for p in (sn.get("bridge") or {}).get("plans", []):
                par = {z["zone_id"]: z["people_at_risk"] for z in zs}
                assert p["people_reached"] == sum(par[i] for i in p["served_zones"]), (p["label"], p["people_reached"])
                assert p["people_unreached"] == sum(par.values()) - p["people_reached"], p["label"]
    return n

def apply(D, est, review_rows):
    pop = {k: int(v) for k, v in est["population"].items()}
    changed = 0
    for st in D["stories"].values():
        for sn in st["snapshots"]:
            zs = sn["optimizer"]["zones"]
            for z in zs:
                z["population"] = pop[z["zone_id"]]; z["people_at_risk"] = people_at_risk(z["population"], z.get("severity")); changed += 1
            par = {z["zone_id"]: z["people_at_risk"] for z in zs}
            b = sn.get("bridge") or {}
            for p in b.get("plans", []):
                p["people_reached"] = sum(par[i] for i in p["served_zones"]); p["people_unreached"] = sum(par.values()) - p["people_reached"]
            if "people" in b:
                b["people"] = dict(label=est["label"], source=est["source"], confidence=est["confidence"], ward_population=None, estimate=True)
    D["people_est"] = dict(label=est["label"], source=est["source"], confidence=est["confidence"], zone_population=pop,
                           zone_population_low=est.get("population_low"), zone_population_high=est.get("population_high"),
                           prabhags=[dict(no=int(r["prabhag_no"]), ward=r["ward"], pop=int(r["projected_2026"]), own=r["assigned_zone"],
                                          opts=[r["assigned_zone"]] + [x.strip() for x in r["could_also_belong_to"].split(";") if x.strip()]) for r in review_rows],
                           range_meaning="Only the prabhag-to-zone assignment: how far a figure moves if the ambiguous prabhags are assigned to their second-nearest zone. Excludes census projection, severity-as-share-affected and boundary error.")
    return changed

def load(est_path, review_path):
    return json.load(open(est_path, encoding="utf-8")), list(csv.DictReader(open(review_path, encoding="utf-8")))
