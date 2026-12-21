"""Shared scenario service: one scenario id, one clock, one history; stale and fabricated writes are rejected."""
import json, sys, threading, urllib.error, urllib.request
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import scenario_server as SS

HTML = '<html><script id="data" type="application/json">' + json.dumps({"stories": {
    "prepared": {"snapshots": [{"bridge": {"timeline": [{"time": "10:15"}, {"time": "10:27"}, {"time": "10:43"}], "step_clock": ["10:20", "10:34"]}}]},
    "none": {"snapshots": [{"bridge": {"timeline": [{"time": "10:15"}], "step_clock": ["10:20"]}}]}}}) + '</script></html>'


@pytest.fixture
def srv(tmp_path):
    h = tmp_path / "d.html"; h.write_text(HTML, encoding="utf-8"); st = tmp_path / "s.json"
    s, store = SS.serve(str(h), 0, str(st)); port = s.server_address[1]
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}", store, h, st
    s.shutdown(); s.server_close()


def call(url, path, body=None):
    req = urllib.request.Request(url + path, data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r: return r.status, json.load(r)
    except urllib.error.HTTPError as e: return e.code, json.load(e)


def post(url, st, **kw):
    b = dict(story=st["story"], pb=st["pb"], clock=st["clock"], operator=st["operator"], client="t", base_version=st["version"]); b.update(kw)
    return call(url, "/api/scenario/state", b)


def test_initial_state_and_position_roundtrip(srv):
    url, *_ = srv; _, s0 = call(url, "/api/scenario/state")
    assert s0["pb"] == -1 and s0["clock"] is None and s0["story"] == "prepared" and len(s0["scenario_id"]) == 12
    code, s1 = post(url, s0, pb=2, clock="10:27"); assert code == 200 and s1["version"] == s0["version"] + 1 and s1["scenario_id"] == s0["scenario_id"]
    assert call(url, "/api/scenario/state")[1]["clock"] == "10:27"


def test_stale_fabricated_and_inconsistent_writes_rejected(srv):
    url, *_ = srv; _, s0 = call(url, "/api/scenario/state"); post(url, s0, pb=1, clock="10:15")
    assert post(url, s0, pb=2, clock="10:27")[0] == 409                       # stale base_version
    _, s1 = call(url, "/api/scenario/state")
    assert post(url, s1, pb=2, clock="11:59")[0] == 400                       # a time that is not a canonical event time
    assert post(url, s1, pb=-1, clock="10:15")[0] == 400                      # not started but has a clock
    assert post(url, s1, pb=2, clock=None)[0] == 400                          # started but no clock
    assert post(url, s1, story="nope")[0] == 400
    assert post(url, s1, operator=[{"story": "prepared"}])[0] == 400          # record without a kind
    assert post(url, s1, story="none", pb=0, clock="10:27")[0] == 400         # 10:27 is not a time of story "none"


def test_history_is_append_only_and_typed(srv):
    url, *_ = srv; _, s = call(url, "/api/scenario/state")
    _, s = post(url, s, pb=0, clock="10:15"); _, s = post(url, s, story="none", pb=0, clock="10:15")
    _, s = post(url, s, operator=[{"story": "none", "kind": "deployed", "plan": "Plan B Part 1"}], pb=0, clock="10:15", story="none")
    h = call(url, "/api/scenario/history")[1]
    assert [x["kind"] for x in h] == ["position", "story", "operator"] and [x["seq"] for x in h] == [1, 2, 3]
    assert post(url, s, pb=0, clock="10:15", story="none")[1]["version"] == s["version"]   # an unchanged write adds nothing
    assert len(call(url, "/api/scenario/history")[1]) == 3


def test_state_survives_restart_and_reset_starts_a_new_scenario(srv, tmp_path):
    url, store, html, st = srv; _, s = call(url, "/api/scenario/state"); _, s = post(url, s, pb=1, clock="10:15")
    again = SS.Store(str(html), str(st)); assert again.get()["pb"] == 1 and again.get()["scenario_id"] == s["scenario_id"]
    code, r = call(url, "/api/scenario/reset", {}); assert r["scenario_id"] != s["scenario_id"] and r["pb"] == -1 and r["version"] > s["version"]


def test_serves_dashboard_and_does_not_claim_health(srv):
    url, *_ = srv
    assert b"application/json" in urllib.request.urlopen(url + "/").read()
    assert call(url, "/api/health")[0] == 404                                  # the optional live-allocation probe stays in static mode
