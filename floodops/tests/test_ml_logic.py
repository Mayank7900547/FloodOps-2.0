"""ML Predictions logic / data / panel-binding pass. FLOODOPS_ML_HTML = the built page (ledger + apply_ml_logic.py).
Written from the audit findings, not derived from the code under test:
  * the stored link-risk scores really are saturated (>= 0.9998) and the data explains why (zone water levels far above the 0.3 m block level);
  * confirmed-failed links never appear in the current predicted-risk ranking; the historical forecast record is preserved untouched;
  * saturated scores are never printed as "100.00%" / "100.0%";
  * the stress-test panel is attributed to the robustness evaluation, not to ML, and does not overlap its footnote;
  * the Approved Reference Demo has its own Play / Pause / Reset clock, gates its events, ends on the unchanged T+100 checkpoint,
    and never touches the Live event position."""
import json, os, re, time
import pytest
H = os.environ.get("FLOODOPS_ML_HTML")
pytestmark = pytest.mark.skipif(not H or not os.path.exists(H or ""), reason="set FLOODOPS_ML_HTML")
pw = pytest.importorskip("playwright.sync_api")
HTML = open(H, encoding="utf-8").read() if H and os.path.exists(H) else ""
D = json.loads(re.findall(r'<script id="data" type="application/json">(.*?)</script>', HTML, re.S)[-1]) if HTML else {}

@pytest.fixture(scope="module")
def page():
    with pw.sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1672, "height": 941}); pg.errs = []
        pg.on("pageerror", lambda e: pg.errs.append(str(e)))
        pg.on("console", lambda m: pg.errs.append(m.text) if m.type == "error" and "ERR_" not in m.text and "api/" not in m.text else None)
        pg.goto("file://" + os.path.abspath(H)); time.sleep(1.5)
        pg.evaluate("localStorage.clear(); UI.story='prepared'; pbInit(); render()"); time.sleep(.3)
        yield pg; b.close()

def live(pg, k):
    pg.evaluate(f"mlRefStop();UI.story='prepared';UI.tab='ml';ML.data='live';pbInit();pbGo({k});render()"); time.sleep(.3)

def ref(pg, j=None):
    pg.evaluate(f"mlRefStop();UI.tab='ml';ML.data='ref';ML.rj={'null' if j is None else j};render()"); time.sleep(.3)

OBS = r"""(()=>{const nt=s=>s.replace(/\s+/g,' ').trim(), q=s=>[...document.querySelectorAll(s)];
 const nr=q('.mlnr table.nrt tr').slice(1).map(r=>[...r.children].map(c=>nt(c.innerText)));
 return {nr, nrfn:nt((document.querySelector('.mlnr .fn')||{innerText:''}).innerText), nrtitle:(document.querySelector('.mlnr .fn')||{title:''}).title,
  kpi:q('.mlkpis .kt').map(e=>nt(e.innerText)), kp:q('.mlkp li').map(e=>nt(e.innerText)),
  tl:q('.mltlv li').map(e=>({t:nt(e.querySelector('.tt').innerText),x:nt(e.querySelector('.tx').innerText),done:e.classList.contains('tl-done'),cur:e.classList.contains('tl-cur')})),
  stTitle:nt((document.querySelector('.mlstp h3')||{innerText:''}).innerText), stText:nt((document.querySelector('.mlstp')||{innerText:''}).innerText),
  zt:q('.mlzt tr').map(r=>[...r.children].map(c=>nt(c.innerText))), page:nt(document.querySelector('.mlwrap').innerText)}})()"""
def obs(pg): return pg.evaluate(OBS)

FAILED = {0: [], 1: [], 5: [], 6: ["Bridge 1"], 12: ["Bridge 1"], 13: ["Bridge 1"], 14: ["Bridge 1"], 15: ["Bridge 1", "Bridge 2"], 16: ["Bridge 1", "Bridge 2"], 18: ["Bridge 1", "Bridge 2"]}

# ---------------------------------------------------------------- data facts behind the audit
def test_stored_link_scores_are_saturated_and_the_data_explains_why():
    snaps = D["stories"]["prepared"]["snapshots"]
    lr = next(s["ml"]["link_risk"] for s in snaps if s["ml"].get("link_risk"))
    risks = [l["risk"] for l in lr["links"]]
    assert len(risks) == 16 and min(risks) >= 0.9998                       # the audit finding (model output, not a display fault)
    zones = {l["zone_id"] for l in lr["links"]}
    assert len(zones) <= 6 and len(zones) < len(risks)                     # one score per ZONE, shared by its links
    by_zone = {}
    for l in lr["links"]: by_zone.setdefault(l["zone_id"], set()).add(l["risk"])
    assert all(len(v) == 1 for v in by_zone.values())
    story = D["stories"]["prepared"]; dd = D["drainage"]["data"][f"{story['forecast_rain_mm_hr']}|all|{story['drainage']}"]
    for z in zones: assert dd["zones"][z]["level"] >= 3 * lr["threshold_m"]   # simulated water level is at least 3x the 0.3 m blocking level

def test_historical_forecast_record_is_not_modified_by_the_ml_pass(page):
    live(page, 18)
    n = page.evaluate("pbSnap().ml.link_risk.links.length"); ids = page.evaluate("pbSnap().ml.link_risk.links.map(l=>l.link_id)")
    assert n == 16 and "bridge_1" in ids and "bridge_2" in ids            # failed links are still in the stored forecast
    assert page.evaluate("pbSnap().state.predicted.link_failure_risk.bridge_1") >= 0.9998

# ---------------------------------------------------------------- Live: risk panel
@pytest.mark.parametrize("k", [12, 13, 14, 15, 16, 18])
def test_failed_links_are_not_in_the_current_ranking(page, k):
    live(page, k); o = obs(page); failed = FAILED[k]
    ranked = [r for r in o["nr"] if not r[-1].startswith("Failed")]
    for r in o["nr"]:
        if r[-1].startswith("Failed"): assert r[3] == "\u2013" and r[2] == "\u2013"   # no score is shown for a confirmed failure
    assert [r[0] for r in o["nr"] if r[-1].startswith("Failed")] == failed        # failures listed first, as history
    assert not any(r[0] in failed for r in ranked)
    assert all(r[3].startswith("> 99.99%") or re.match(r"\d+\.\d\d%$", r[3]) for r in ranked)
    nxt = [x for x in o["kpi"] if "Highest-Risk" in x][0]; assert not any(f in nxt.split("Link", 1)[1].split("(")[0] for f in failed)

@pytest.mark.parametrize("k", [12, 15, 18])
def test_saturated_scores_are_never_printed_as_100(page, k):
    live(page, k); o = obs(page); txt = json.dumps(o["nr"]) + o["nrfn"] + json.dumps(o["kpi"]) + json.dumps(o["kp"])
    assert "100.00%" not in txt and "100.0%" not in txt and "100%" not in o["page"].replace("100%", "", 0).split("Prediction Timeline")[0].replace("Flood Hazard","")
    assert "Saturated" in o["nrfn"] and "0.3 m" in o["nrfn"]

def test_stale_forecast_is_marked_only_after_the_second_confirmation(page):
    for k, stale in [(12, False), (13, False), (14, False), (15, True), (18, True)]:
        live(page, k); o = obs(page); assert ("stale" in o["nrfn"].lower()) == stale, k
        assert ("not an input" in o["nrtitle"] or "not a model input" in o["nrfn"]) == stale, k

def test_before_the_forecast_there_is_no_risk_table(page):
    for k in (0, 5, 6, 11):
        live(page, k); o = obs(page); assert o["nr"] == [] and "No road-risk forecast" in o["page"]

def test_risk_table_rows_are_ordered_consistently_with_the_kpi_rule(page):
    live(page, 12); o = obs(page); first = [r for r in o["nr"] if not r[-1].startswith("Failed")][0][0]
    assert first == "Bridge 2"                                              # KPI names Bridge 2; the table leads with the same link

# ---------------------------------------------------------------- Live: other panels
def test_zone_table_has_no_truncated_names_and_reference_style_headers(page):
    live(page, 18); o = obs(page); head = o["zt"][0]
    assert "Response (min)" in " ".join(head) and "Hazard (H)" in " ".join(head)
    names = [r[1] for r in o["zt"][1:7]]; assert "Andheri Subway" in names and not any("\u2026" in n or n.endswith("...") for n in names)
    assert page.evaluate("[...document.querySelectorAll('.mlzt td:nth-child(2)')].every(e=>e.scrollWidth<=e.clientWidth+1)")
    assert o["zt"][-1][0] == "Total"

@pytest.mark.parametrize("k", [14, 16, 18])
def test_stress_panel_is_attributed_to_the_evaluation_not_ml_and_does_not_overlap(page, k):
    live(page, k); o = obs(page)
    assert o["stTitle"] == "Plan Stress-Test Evaluation" and "(ML)" not in o["stText"] and "not an ML inference" in o["stText"]
    st = [r for r in o["tl"] if "Stress-test both plans" in r["x"]][0]; assert st["x"].startswith("Stress test:") and st["done"]
    gap = page.evaluate("(()=>{const t=document.querySelector('.mlstp table.mst'),f=document.querySelector('.mlstp .fn');return f.getBoundingClientRect().top-t.getBoundingClientRect().bottom})()")
    assert gap >= -0.5

def test_stress_numbers_do_not_appear_before_the_stress_event(page):
    for k in (0, 6, 12, 13):
        live(page, k); o = obs(page); assert "Baseline coverage" not in o["stText"] and "runs at the stress-test event" in o["stText"]
    live(page, 14); assert "Baseline coverage" in obs(page)["stText"]

def test_ml_priority_and_resource_values_do_not_move_on_a_failure_without_a_new_inference(page):
    """Impact (severity, demand, units needed) is refreshed once, at the first ML event; confirmations must not change it."""
    live(page, 5); a = page.evaluate("mlModel(pbSnap()).rows.map(r=>[r.id,r.H,r.o.demand,r.units,r.o.people_at_risk])")
    for k in (6, 12, 15, 18):
        live(page, k); b = page.evaluate("mlModel(pbSnap()).rows.map(r=>[r.id,r.H,r.o.demand,r.units,r.o.people_at_risk])"); assert a == b, k

# ---------------------------------------------------------------- Reference Demo: independence and player
def test_reference_default_is_the_unchanged_checkpoint_and_has_a_player(page):
    ref(page); o = obs(page)
    assert page.evaluate("[...document.querySelectorAll('.mlstep .mlplay')].map(b=>b.innerText.trim())") == ["Replay", "Reset"]
    assert [r[0] for r in o["nr"]] == ["Bridge 1 Link", "Bridge 2 Link", "Bridge 3 Link", "Link A (Z1\u2013Z2)", "Link B (Z4\u2013Z6)", "Link C (Z3\u2013Z5)"]
    assert [r[3] for r in o["nr"]] == ["Failed (T+30)", "At Risk", "Monitor", "High", "Moderate", "Low"]
    assert [r[2] for r in o["nr"]] == ["\u2013", "88.6%", "62.4%", "0.6214", "0.4378", "0.2961"]
    assert "Coverage 91.9% 87.1%" in o["stText"] and "T+100" in o["stTitle"]
    assert [r[7] for r in o["zt"][1:7]] == ["91 (Critical)", "76 (High)", "34 (Low)", "52 (Moderate)", "48 (Moderate)", "41 (Low)"]       # locked reference scores
    assert o["zt"][-1][4:6] == ["48", "30"]                                                                                                 # locked 48 ambulances / 30 fire brigades

@pytest.mark.parametrize("j,f1,risk,st", [(0, False, False, False), (5, False, False, False), (6, True, False, False), (14, True, False, False), (15, True, True, False), (16, True, True, False), (17, True, True, True)])
def test_reference_events_gate_what_the_timeline_can_justify(page, j, f1, risk, st):
    ref(page, j); o = obs(page)
    rows = {r[0]: r for r in o["nr"]}
    assert ("Bridge 1 Link" in rows) == f1 and ("Bridge 2 Link" in rows) == risk
    assert ("Coverage" in o["stText"] and "Part 1" in o["stText"] and "91.9%" in o["stText"]) == st
    assert o["kpi"][1].startswith("1 ") == f1 and ("88.6%" in o["kpi"][2]) == risk
    cur = [r for r in o["tl"] if r["cur"]]; assert len(cur) == 1
    assert sum(r["done"] for r in o["tl"]) == j + 1                                                          # exactly the events up to the clock are Completed
    assert not any(r["done"] and r["t"] == "T+155" for r in o["tl"])                                          # nothing past the T+100 checkpoint is ever shown as done

def test_reference_player_runs_on_its_own_clock_and_never_touches_live(page):
    live(page, 7); before = page.evaluate("[UI.pb,UI.step,UI.playing,JSON.stringify(UI.operator)]")
    ref(page, None); page.evaluate("PBS.speed=4; mlRefToggle()"); time.sleep(.25)
    assert page.evaluate("ML.rplaying") is True and page.evaluate("ML.rj") == 0
    time.sleep(1.5); assert page.evaluate("ML.rj") > 0                                                       # it advances by itself
    mid = page.evaluate("[UI.pb,UI.step,UI.playing]"); assert mid == before[:3]                              # Live position/playing flag untouched while the reference plays
    page.evaluate("mlRefToggle()"); stopped = page.evaluate("ML.rj"); time.sleep(.8); assert page.evaluate("ML.rj") == stopped and not page.evaluate("ML.rplaying")
    page.evaluate("PBS.speed=1; mlRefReset()"); assert page.evaluate("ML.rj") == 0 and obs(page)["nr"] == []
    assert page.evaluate("[UI.pb,UI.step,UI.playing,JSON.stringify(UI.operator)]") == before

def test_reference_play_reaches_the_checkpoint_and_stops(page):
    ref(page, 15); page.evaluate("PBS.speed=4; mlRefToggle()"); time.sleep(2.5)
    assert page.evaluate("ML.rplaying") is False and page.evaluate("ML.rj") == page.evaluate("mlRefN()-1") == 17
    o = obs(page); assert "91.9%" in o["stText"] and len(o["nr"]) == 6
    page.evaluate("PBS.speed=1")

def test_switching_modes_stops_the_other_players_and_keeps_live_state(page):
    live(page, 9); k0 = page.evaluate("UI.pb"); live_text = obs(page)["page"]
    ref(page, 3); page.evaluate("PBS.speed=4; mlRefToggle()"); time.sleep(.2)
    page.evaluate("[...document.querySelectorAll('.mlmode button')][0].click()"); time.sleep(.3)           # back to Live Engine
    assert page.evaluate("ML.data") == "live" and page.evaluate("ML.rplaying") is False and page.evaluate("UI.pb") == k0
    assert obs(page)["page"] == live_text
    page.evaluate("PBS.speed=1")

def test_reference_data_is_independent_of_the_live_event_position(page):
    ref(page, None); a = obs(page)["page"]
    for k in (0, 9, 18):
        page.evaluate(f"UI.story='prepared';ML.data='live';pbInit();pbGo({k})"); ref(page, None); assert obs(page)["page"] == a, k

def test_no_console_errors(page):
    assert page.errs == []
