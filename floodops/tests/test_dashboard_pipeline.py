"""Dashboard pipeline checks: prabhag population reconciliation, Approved Reference Demo integrity, and (when a built page is
available via FLOODOPS_FINAL_HTML) invariants of the final single-file dashboard."""
import csv, json, os, re, sys
from pathlib import Path
import pytest
DASH = Path(__file__).resolve().parents[1] / "dashboard"
sys.path.insert(0, str(DASH))
import population_layer as PL

BANDS = [(85, "Critical"), (70, "High"), (45, "Moderate"), (-1, "Low")]
def classify(p):
    return next(n for lo, n in BANDS if p >= lo)


def test_prabhag_assignments_reconcile():
    est, rev = PL.load(DASH / "zone_population_estimates.json", DASH / "prabhag_assignment_review.csv")
    nos = [int(r["prabhag_no"]) for r in rev]
    assert len(nos) == 22 and len(set(nos)) == 22                      # each prabhag exactly once: no double counting
    zones = set(est["population"])
    assert {r["assigned_zone"] for r in rev} <= zones and len(zones) == 6
    assert sum(est["population"].values()) == 1303007
    by = {}
    for r in rev:
        by[r["assigned_zone"]] = by.get(r["assigned_zone"], 0) + int(r["projected_2026"])
    assert set(by) == zones
    for z in zones:                                                    # per-prabhag rounding only: documented, at most 1 person per zone
        assert abs(by[z] - est["population"][z]) <= 1, z
    assert abs(sum(by.values()) - 1303007) <= 3


def test_people_at_risk_rule_is_severity_share_of_population_not_total():
    assert PL.people_at_risk(422799, 1.0) == 422799
    assert PL.people_at_risk(236416, 0.3143) == 74306
    assert PL.people_at_risk(1000, 1.7) == 1000 and PL.people_at_risk(1000, -0.2) == 0 and PL.people_at_risk(1000, None) is None


def test_reference_demo_values_and_bands():
    ref = json.load(open(DASH / "ml_reference_demo.json", encoding="utf-8"))
    z = {x["idx"]: x for x in ref["zones"]}
    assert [z[k]["amb"] for k in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6")] == [12, 10, 5, 8, 7, 6] and sum(x["amb"] for x in z.values()) == 48
    assert [z[k]["fire"] for k in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6")] == [8, 7, 3, 5, 4, 3] and sum(x["fire"] for x in z.values()) == 30
    assert {k: (v["P"], v["cat"]) for k, v in z.items()} == {"Z1": (91, "Critical"), "Z2": (76, "High"), "Z3": (34, "Low"), "Z4": (52, "Moderate"), "Z5": (48, "Moderate"), "Z6": (41, "Low")}
    assert all(classify(v["P"]) == v["cat"] for v in z.values())       # bands: Critical >=85, High 70-84, Moderate 45-69, Low <45
    assert ref["fleet_available"] == {"ambulances": 40, "fire_brigades": 60}   # available fleet is separate from estimated demand
    assert "Not Live Engine Output" in ref["label"]


FINAL = os.environ.get("FLOODOPS_FINAL_HTML")


@pytest.mark.skipif(not FINAL or not os.path.exists(FINAL or ""), reason="set FLOODOPS_FINAL_HTML to a built dashboard")
def test_final_dashboard_invariants():
    s = open(FINAL, encoding="utf-8").read()
    D = json.loads(re.findall(r'<script id="data" type="application/json">(.*?)</script>', s, re.S)[-1])
    ref = json.load(open(DASH / "ml_reference_demo.json", encoding="utf-8"))
    assert D["ml_reference_demo"] == ref                                # reference snapshot embedded unchanged and separate
    for name, st in D["stories"].items():
        assert st["failure_links"] == {"first": "bridge_1", "second": "bridge_2"}, name
        order = [e["payload"]["link_id"] for sn in st["snapshots"] for e in sn["history_new"] if e["kind"] == "LinkFailed"]
        assert order == ["bridge_1", "bridge_2"], (name, order)
        for sn in st["snapshots"]:
            zs = sn["optimizer"]["zones"]
            assert sum(x["population"] for x in zs) == 1303007
            par = {x["zone_id"]: x["people_at_risk"] for x in zs}
            assert sum(par.values()) < 1303007                           # at risk is never the total population
            for p in (sn.get("bridge") or {}).get("plans", []):
                assert p["people_reached"] == sum(par[i] for i in p["served_zones"])
                assert p["people_reached"] + p["people_unreached"] == sum(par.values())
    assert "ward population split by" not in s                          # old density-split wording is gone
    assert "function renderMLLive" in s and "function renderMLRef" in s
    for fn in ("mlNextFailure", "mlTimelineList", "syncBoot", "unmetAlert", "evClock"):
        assert f"function {fn}" in s or f"const {fn}" in s, fn
