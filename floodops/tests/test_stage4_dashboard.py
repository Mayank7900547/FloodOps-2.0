"""Dashboard build and local what-if app (SYNTHETIC; prototype). The page is a presentation of engine output: these tests check that the
embedded data IS the engine output, that nothing external is loaded as code, that the simulated-data labels are present, and that the
local server returns exactly what the engine computes."""
import json
import pathlib
import re
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_dashboard as BD      # noqa: E402
import serve_dashboard as SD      # noqa: E402
from floodops.stage4 import story, whatif as WI     # noqa: E402


@pytest.fixture(scope="module")
def data():
    return story.build_dashboard_data()


@pytest.fixture(scope="module")
def html(data):
    return BD.build(data)


def embedded(html):
    m = re.findall(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)
    return json.loads(m[-1])        # last block: the dashboard's own data (the drainage page embedded as text carries an earlier copy)


def test_embedded_data_is_the_engine_output(data, html):
    assert embedded(html) == json.loads(json.dumps(data))


def test_no_marker_left_and_no_external_script(html):
    for m in ("/*__DATA__*/", "/*__LEAFLET_CSS__*/", "/*__LEAFLET_JS__*/"):
        assert m not in html
    assert re.findall(r"<script[^>]+src=", html) == []
    assert "url(images/" not in html


def test_only_the_font_stylesheet_is_external_link(html):
    hrefs = re.findall(r'<link[^>]+href="([^"]+)"', html)
    assert all(h.startswith("https://fonts.g") for h in hrefs)


def test_simulation_labels_present(html, data):
    assert "Simulated scenario" in html and "All data is simulated" in html
    assert data["label"] == "SYNTHETIC" and any("SYNTHETIC" in n for n in data["notes"])
    assert "OpenStreetMap contributors" in html


def test_embed_is_script_safe():
    out = BD.embed_json({"a": "</script><b>", "b": "x y z"})
    assert "</" not in out and " " not in out and " " not in out
    assert json.loads(out) == {"a": "</script><b>", "b": "x y z"}


def test_basemap_is_real_osm_geometry_inside_the_study_area(data):
    bm = data["basemap"]
    assert "OpenStreetMap" in bm["attribution"]
    assert set(bm["roads"]) == {"major", "secondary", "tertiary", "minor"}
    assert all(len(v) > 0 for v in bm["roads"].values())
    nodes = data["map"]["nodes"].values()
    la = [n["lat"] for n in nodes]
    lo = [n["lon"] for n in nodes]
    pts = [p for v in bm["roads"].values() for line in v for p in line]
    assert all(len(line) >= 2 for v in bm["roads"].values() for line in v)
    # the extract covers the study area (the nodes fall inside it)
    assert min(p[0] for p in pts) <= min(la) and max(p[0] for p in pts) >= max(la)
    assert min(p[1] for p in pts) <= min(lo) and max(p[1] for p in pts) >= max(lo)


def test_story_has_five_steps_for_each_scenario(data):
    assert set(data["stories"]) == {"none", "combine", "part2", "prepared"}
    for k in data["stories"]:
        assert [s["key"] for s in data["stories"][k]["snapshots"]] == ["forecast", "first_failure", "ml_warning", "second_failure", "validate_approve"]


# ------------------------------------------------------------------------------------------------ the local app
SC = {"label": "t", "units_available": 50, "time_limit_min": 20,
      "zones": [dict(name="A", people=46, units_needed=20, minutes=15, note=""), dict(name="B", people=37, units_needed=30, minutes=18, note="")]}


def test_run_whatif_equals_the_engine():
    out = SD.run_whatif({"scenario": SC})
    assert out["result"] == WI.solve_whatif(WI.from_dict(SC)).as_dict() and out["change"] is None


def test_run_whatif_change_against_before():
    after = json.loads(json.dumps(SC))
    after["zones"][1]["units_needed"] = 40
    out = SD.run_whatif({"scenario": after, "before": SC})
    assert out["change"] == WI.what_changed(WI.solve_whatif(WI.from_dict(SC)), WI.solve_whatif(WI.from_dict(after)))


@pytest.mark.parametrize("bad", [None, [], {}, {"scenario": []}, {"scenario": SC, "before": 3}])
def test_run_whatif_rejects_bad_requests(bad):
    with pytest.raises(WI.ScenarioError):
        SD.run_whatif(bad)


@pytest.fixture()
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), SD.make_handler(b"<html>page</html>"))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def post(url, body):
    req = urllib.request.Request(url, data=body if isinstance(body, bytes) else json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_server_serves_page_health_and_whatif(server):
    assert urllib.request.urlopen(server + "/").read() == b"<html>page</html>"
    assert json.loads(urllib.request.urlopen(server + "/api/health").read()) == {"ok": True}
    code, out = post(server + "/api/whatif", {"scenario": SC})
    assert code == 200 and out["result"] == WI.solve_whatif(WI.from_dict(SC)).as_dict()


def test_server_answers_400_on_bad_input(server):
    bad = json.loads(json.dumps(SC))
    bad["zones"][0]["people"] = -5
    assert post(server + "/api/whatif", {"scenario": bad})[0] == 400
    assert post(server + "/api/whatif", b"not json")[0] == 400
    assert post(server + "/api/whatif", b"x" * (SD.MAX_BODY + 1))[0] == 400


def test_server_binds_to_localhost_only():
    src = (ROOT / "scripts" / "serve_dashboard.py").read_text()
    assert '("127.0.0.1", port)' in src and "0.0.0.0" not in src


def test_unknown_paths_are_404(server):
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(server + "/nope")
    assert e.value.code == 404


# ------------------------------------------------------------------------------------------------ resource allocation
def test_data_carries_six_labelled_presets_run_by_the_real_engine(data):
    from floodops.stage4 import fleetplan as FP
    a = data["allocation"]
    assert a["label"].startswith("HYPOTHETICAL") and len(a["presets"]) == 6 and len(a["zones"]) == 6
    for p in a["presets"]:
        assert p["result"] == FP.solve(FP.from_dict(p["scenario"])) and [z["name"] for z in p["scenario"]["zones"]] == [z["name"] for z in a["zones"]]


def test_allocation_data_carries_sources_and_briefing_text_and_no_lives_saved_wording(data):
    a = data["allocation"]
    assert a["preset_source"].startswith("SYNTHETIC SCENARIO INPUT") and a["manual_source"].startswith("MANUALLY SUPPLIED SCENARIO")
    assert all(p["situation"] and "context" in p for p in a["presets"])
    text = json.dumps([a["rule"], [p["result"]["explanation"] for p in a["presets"]]]).lower()
    assert "lives saved" not in text and "people reached" in text


def test_server_allocate_endpoint(server):
    from floodops.stage4 import fleetplan as FP
    sc = {"label": "t", "fleets": {"ambulances": 5, "fire_brigades": 7}, "time_limit_min": 20,
          "zones": [{"name": "A", "people": 4, "needs": {"ambulances": 2}, "minutes": 10}, {"name": "B", "people": 9, "needs": {"fire_brigades": 8}, "minutes": 12}]}
    code, out = post(server + "/api/allocate", {"scenario": sc})
    assert code == 200 and out["result"] == FP.solve(FP.from_dict(sc)) and out["change"] is None
    code, out = post(server + "/api/allocate", {"scenario": sc, "before": dict(sc, fleets={"ambulances": 1, "fire_brigades": 7})})
    assert code == 200 and out["change"]["gained"] == ["A"]
    bad = json.loads(json.dumps(sc)); bad["zones"][0]["people"] = -1
    assert post(server + "/api/allocate", {"scenario": bad})[0] == 400
    assert post(server + "/api/allocate", {"scenario": 3})[0] == 400
    assert post(server + "/api/allocate", b"x" * (SD.MAX_BODY + 1))[0] == 400

