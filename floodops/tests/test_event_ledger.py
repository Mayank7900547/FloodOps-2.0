"""Canonical event ledger, Prepared Plan B only. FLOODOPS_LEDGER_HTML = the built page.
The EXPECT table below is written by hand from the specification (section 4 and 5), not derived from the code under test.
Every event position is rendered in the browser and checked: timeline, confirmed vs predicted network, in-force plan, candidate plans,
zone assignments, people reached, validation, operator approval, deployment, and absence of data from later events."""
import json, os, re, time
import pytest
H = os.environ.get("FLOODOPS_LEDGER_HTML")
pytestmark = pytest.mark.skipif(not H or not os.path.exists(H or ""), reason="set FLOODOPS_LEDGER_HTML")
EVID = os.environ.get("FLOODOPS_EVIDENCE_DIR")
pw = pytest.importorskip("playwright.sync_api")
HTML = open(H, encoding="utf-8").read() if H and os.path.exists(H) else ""
D = json.loads(re.findall(r'<script id="data" type="application/json">(.*?)</script>', HTML, re.S)[-1]) if HTML else {}
PLANS = D["stories"]["prepared"]["snapshots"][-1]["bridge"]["plans"] if D else []

IDS = ["ml0", "ad0", "opt0", "val0", "ap0", "dep0", "ad1", "sup1", "opt1", "val1", "ap1", "dep1", "ml2", "opt2", "st", "ad3", "opt3", "val4", "op4"]
TIMES = ["10:15", "10:15", "10:20", "10:20", "10:20", "10:20", "10:27", "10:27", "10:34", "10:34", "10:34", "10:34", "10:38", "10:41", "10:41", "10:43", "10:44", "10:45", "10:47"]
A, AA, B1, B2 = "Plan A", "Adapted Plan A", "Plan B \u2013 Part 1", "Plan B \u2013 Part 2"
P = "Pending"

def E(k, flood, failed, b2tile, pr, chips, zones, valid, depl, btn_disabled, amb, active, risk, stress):
    return dict(k=k, flood=flood, failed=failed, b2=b2tile, pr=pr, chips=dict(zip([A, AA, B1, B2], chips)), zones=zones, valid=valid, depl=depl, btn=btn_disabled, amb=amb, active=active, risk=risk, stress=stress)
NO = "(no plan yet)"
GEN, INF = "4,22,799", "4,22,799"
EXPECT = [
    E(0, False, [], "IN SERVICE", NO, [P, P, P, P], None, None, None, True, 0, None, False, False),
    E(1, True, [], "IN SERVICE", NO, [P, P, P, P], None, None, None, True, 0, None, False, False),
    E(2, True, [], "IN SERVICE", "Plan generated", ["Generated", P, P, P], ["Z1"], "Not run", "Not deployed", True, 0, None, False, False),
    E(3, True, [], "IN SERVICE", "Plan generated", ["Validated", P, P, P], ["Z1"], "Passed", "Not deployed", True, 0, None, False, False),
    E(4, True, [], "IN SERVICE", "Plan generated", ["Approved", P, P, P], ["Z1"], "Passed", "Not deployed", True, 0, None, False, False),
    E(5, True, [], "IN SERVICE", "Plan in force", ["Deployed", P, P, P], ["Z1"], "Passed", "Deployed (scripted)", True, 0, A, False, False),
    E(6, True, ["bridge_1"], "IN SERVICE", "stale: reassessment pending", ["Deployed \u00b7 stale", P, P, P], [], "Stale", "Deployed (scripted), stale", True, 0, A, False, False),
    E(7, True, ["bridge_1"], "IN SERVICE", "stale: reassessment pending", ["Deployed \u00b7 stale", P, P, P], [], "Stale", "Deployed (scripted), stale", True, 0, A, False, False),
    E(8, True, ["bridge_1"], "IN SERVICE", "Plan generated", ["Deployed \u00b7 stale", "Generated", P, P], ["Z1"], "Not run", "Not deployed", True, 0, A, False, False),
    E(9, True, ["bridge_1"], "IN SERVICE", "Plan generated", ["Deployed \u00b7 stale", "Validated", P, P], ["Z1"], "Passed", "Not deployed", True, 0, A, False, False),
    E(10, True, ["bridge_1"], "IN SERVICE", "Plan generated", ["Deployed \u00b7 stale", "Approved", P, P], ["Z1"], "Passed", "Not deployed", True, 0, A, False, False),
    E(11, True, ["bridge_1"], "IN SERVICE", "Plan in force", ["Superseded", "Deployed", P, P], ["Z1"], "Passed", "Deployed (scripted)", True, 0, AA, False, False),
    E(12, True, ["bridge_1"], "AT RISK", "Plan in force", ["Superseded", "Deployed", P, P], ["Z1"], "Passed", "Deployed (scripted)", True, 1, AA, True, False),
    E(13, True, ["bridge_1"], "AT RISK", "Plan in force", ["Superseded", "Deployed", "Alternative", "Alternative"], ["Z1"], "Passed", "Deployed (scripted)", True, 1, AA, True, False),
    E(14, True, ["bridge_1"], "AT RISK", "Plan in force", ["Superseded", "Deployed", "Alternative", "Alternative"], ["Z1"], "Passed", "Deployed (scripted)", True, 1, AA, True, True),
    E(15, True, ["bridge_1", "bridge_2"], "FAILED", "stale: reassessment pending", ["Superseded", "Deployed \u00b7 stale", "Alternative", "Alternative"], [], "Stale", "Deployed (scripted), stale", True, 0, AA, True, True),
    E(16, True, ["bridge_1", "bridge_2"], "FAILED", "recommended, not deployed", ["Superseded", "Deployed \u00b7 stale", "Alternative", "Recommended"], ["Z4", "Z5"], "Not run", "Not deployed", True, 0, AA, True, True),
    E(17, True, ["bridge_1", "bridge_2"], "FAILED", "recommended, validated", ["Superseded", "Deployed \u00b7 stale", "Alternative", "Recommended"], ["Z4", "Z5"], "Passed", "Not deployed", False, 0, AA, True, True),
    E(18, True, ["bridge_1", "bridge_2"], "FAILED", "recommended, validated", ["Superseded", "Deployed \u00b7 stale", "Alternative", "Recommended"], ["Z4", "Z5"], "Passed", "Not deployed", False, 0, AA, True, True),
]
PEOPLE = {A: "4,22,799", AA: "4,22,799", B2: "1,00,876"}

@pytest.fixture(scope="module")
def page():
    with pw.sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1672, "height": 941}, device_scale_factor=2 if EVID else 1); pg.errs = []
        pg.on("pageerror", lambda e: pg.errs.append(str(e)))
        pg.on("console", lambda m: pg.errs.append(m.text) if m.type == "error" and "ERR_" not in m.text and "api/" not in m.text else None)
        pg.goto("file://" + os.path.abspath(H)); time.sleep(1.5)
        pg.evaluate("localStorage.clear(); UI.story='prepared'; UI.tab='bridge'; pbInit(); render()"); time.sleep(.3)
        yield pg; b.close()

def go(pg, tab, k):
    pg.evaluate(f"UI.story='prepared';UI.tab='{tab}';ML.data='live';pbInit();pbGo({k});render()"); time.sleep(.35)

OBS = r"""(()=>{const nt=s=>s.replace(/\s+/g,' ').trim(), q=s=>[...document.querySelectorAll(s)];
 const card=n=>{const c=q('.rc').find(e=>e.querySelector('.rch b')&&e.querySelector('.rch b').innerText.startsWith(n));return c?nt(c.innerText):''};
 const out=card('Final Outcome'), m=/Validation Status:\s*(.*?)\s*Deployment Status:\s*(.*)$/.exec(out)||[];
 const tiles=q('.brk .bk').map(e=>nt(e.innerText)), f=document.getElementById('brfit');
 return {tl:q('.brtl li').map(l=>(l.classList.contains('fut')?'.':'#')+(l.classList.contains('pbcur')?'*':'')).join(''),
  failedKpi:[tiles[1],tiles[2]], pr:tiles[6], chips:Object.fromEntries(q('.cmp2 tr').slice(1).map(r=>[nt(r.children[1].innerText),nt(r.children[7].innerText)])),
  zones:q('.zt tr').filter(r=>r.querySelector('i.sv.y')).map(r=>r.querySelector('.zi').innerText), zoneCard:card('Zone-Level'), valid:m[1]||null, depl:m[2]||null,
  btn:(document.querySelector('.brdeploy')||{}).disabled, bad:q('.gis .bcall.bad').length, amb:q('.gis .bcall.amb').length,
  all:f?f.textContent+' '+q('.brnotes').map(e=>e.textContent).join(' '):'', dec:nt((document.querySelector('.brdec')||{innerText:''}).innerText), life:(()=>{const L=pbSnap()._life;return L?{active:L.active,failed:L.failed,flood:L.flood,risk:L.risk,stressed:L.stressed,decided:L.decided,rec:L.recommended,plans:L.plans}:null})()}})()"""
MLOBS = r"""(()=>{const nt=s=>s.replace(/\s+/g,' ').trim(), q=s=>[...document.querySelectorAll(s)];
 const k=q('.mlkpis > *').map(e=>nt(e.innerText)); const pan=n=>{const c=q('.mlp').find(e=>e.querySelector('h3')&&e.querySelector('h3').innerText.startsWith(n));return c?nt(c.innerText):''};
 return {fail:k[1],next:k[2],risk:pan('Network Failure Risk'),stress:pan('Plan Stress-Test'),done:q('.mltlv li').filter(l=>l.classList.contains('tl-done')).length,total:q('.mltlv li').length,
  stale:q('.unmet.stale').length,alert:nt((document.querySelector('.unmet')||{innerText:''}).innerText),tl:q('.mltlv li').map(l=>nt(l.innerText)),
  zonefn:nt((document.querySelector('.mlzt .fn')||{innerText:''}).innerText)}})()"""

def test_ledger_is_one_ordered_authoritative_history(page):
    ev = page.evaluate("pbEvents().map(e=>({id:e.id,t:e.t,step:e.step,eng:e.eng,origin:e.origin,src:e.src,tsrc:e.tsrc,fx:e.fx}))")
    assert [e["id"] for e in ev] == IDS and [e["t"] for e in ev] == TIMES
    assert len({e["id"] for e in ev}) == len(ev)
    assert [e["step"] for e in ev] == sorted(e["step"] for e in ev), "steps never go backwards"
    pos = {e["id"]: i for i, e in enumerate(ev)}
    assert pos["ml0"] < pos["ad0"] < pos["opt0"], "Adaptation confirms the flood BEFORE Optimization generates Plan A"
    for n in ("0", "1"):
        assert pos["opt" + n] < pos["val" + n] < pos["ap" + n] < pos["dep" + n], "generate, validate, approve, deploy are four separate ordered events"
    assert pos["ad1"] < pos["opt1"] and pos["ml2"] < pos["opt2"] < pos["st"] < pos["ad3"] < pos["opt3"] < pos["val4"] < pos["op4"]
    assert all(e["origin"] in ("stored", "scripted", "derived", "ui") and e["src"] for e in ev)
    assert {e["id"] for e in ev if e["origin"] == "derived"} == {"sup1"} and {e["id"] for e in ev if e["origin"] == "ui"} == {"op4"}
    assert [e["id"] for e in ev if "link-risk engine" in e["src"]] == ["ml2"], "only the link-risk records name an engine as their source"
    assert all(e["origin"] == "scripted" for e in ev if e["id"] in ("ad0", "ad1", "ad3", "ap0", "ap1", "dep0", "dep1"))
    assert ev[1]["tsrc"].startswith("inherited"), "the flood confirmation has no stored timestamp and must say so"
    # no deploy effect anywhere in the ledger after the second failure: Plan B can only be deployed by a real operator action
    assert not any("dep" in e["fx"] for e in ev[pos["ad3"]:])

@pytest.mark.parametrize("x", EXPECT, ids=[f"k{e['k']}_{IDS[e['k']]}" for e in EXPECT])
def test_bridge_state_at_every_event_position(page, x):
    k = x["k"]; go(page, "bridge", k); o = page.evaluate(OBS); L = o["life"]
    cur = page.evaluate("[...document.querySelectorAll('.brtl li')].map(l=>l.classList.contains('pbcur'))")
    done = page.evaluate("[...document.querySelectorAll('.brtl li')].map(l=>!l.classList.contains('fut'))")
    assert cur == [i == k for i in range(len(IDS))] and done == [i <= k for i in range(len(IDS))]             # timeline status
    assert L["failed"] == x["failed"] and L["flood"] == x["flood"] and L["risk"] == x["risk"] and L["stressed"] == x["stress"]   # confirmed vs predicted state
    assert page.evaluate("pbSnap().state.confirmed.failed_links") == x["failed"]
    assert (o["bad"], o["amb"]) == (len(x["failed"]), x["amb"])                                                  # map: confirmed closures red, predicted-only amber
    assert ("FAILED" if "bridge_2" in x["failed"] else x["b2"]) in o["failedKpi"][1] and (("FAILED" in o["failedKpi"][0]) == ("bridge_1" in x["failed"]))
    assert L["active"] == x["active"]                                                                            # plan in force
    assert o["chips"] == x["chips"]                                                                              # candidate plans
    assert o["zones"] == (x["zones"] if x["zones"] is not None else [])                                          # zone assignments shown
    assert x["pr"] in o["pr"]                                                                                    # people reached
    has_number = bool(re.search(r"\d,\d\d,\d\d\d", o["pr"]))
    assert has_number == (not x["pr"].startswith(("stale", "(no plan"))), o["pr"]                                # a stale or absent plan reports no people-reached figure
    assert (o["valid"].startswith("Stale") if x["valid"] == "Stale" else o["valid"] == x["valid"]), o["valid"]    # validation status
    assert o["depl"] == x["depl"], o["depl"]                                                                     # deployment status
    assert o["btn"] == x["btn"]                                                                                  # operator can deploy only after validation of the recommended plan
    if k < 16: assert L["rec"] is None and not L["decided"]
    # approval lifecycle straight from the ledger
    pl = L["plans"]
    assert pl.get(A, {}).get("approved", False) == (k >= 4) and pl.get(A, {}).get("deployed", False) == (5 <= k <= 10)
    assert pl.get(AA, {}).get("approved", False) == (k >= 10) and pl.get(AA, {}).get("deployed", False) == (k >= 11)
    assert not pl.get("Plan B Part 1", {}).get("deployed") and not pl.get("Plan B Part 2", {}).get("deployed") and not pl.get("Plan B Part 2", {}).get("approved")
    assert pl.get("Plan B Part 2", {}).get("validated", False) == (k >= 17)
    if k == 16: assert PEOPLE[B2] in o["pr"]

def test_no_future_data_leaks_into_any_position(page):
    m1, m2 = [f"{p['metric_b'] * 100:.1f}%" for p in PLANS], [f"{p['worst_case'] * 100:.1f}%" for p in PLANS]
    stress_tokens = [t for t in (m1 + m2) if t not in ("0.0%",)]
    assert stress_tokens, "need stress numbers to scan for"
    for k in range(len(IDS)):
        go(page, "bridge", k); t = page.evaluate(OBS)["all"].replace("Accept Recommended Plan", "")  # static Operator-panel button label
        if k < 14: assert not any(s in t for s in stress_tokens), ("stress metric before the stress-test event", k)
        if k < 16: assert not any(s in t for s in ("\u2605", "Plan Recommended", "Recommended", "recommended, not deployed", "(recommended")), ("recommendation before the recheck event", k)
        if k < 15: assert "Bridge 2 (FAILED)" not in t and "Bridge 2 / FAILED" not in t, ("second failure before it is confirmed", k)
        if k < 12: assert "AT RISK" not in t and "PREDICTED" not in t, ("link-risk forecast before it is issued", k)
        if k < 13: assert "Contingency alternative" not in t, ("contingency plans before they are prepared", k)
    # the optimizer's engine decision text says "activated"; before the operator deploys it must never read as deployed
    for k in (16, 17, 18):
        go(page, "bridge", k); t = page.evaluate(OBS)["all"]
        assert "Plan B \u2013 Part 2 Deployed" not in t and "Plan B Part 2 deployed" not in t

def test_projection_is_a_fold_of_events_that_happened(page):
    for k in range(len(IDS)):
        go(page, "bridge", k)
        r = page.evaluate("(()=>{const s=pbSnap(),L=s._life;return {a:s.state.confirmed.failed_links,b:L.failed,risk:Object.keys(s.state.predicted.link_failure_risk||{}).length>0,lr:!!s.ml.link_risk,L:L.risk,flood:s.state.confirmed.rainfall_mm_hr!=null,F:L.flood}})()")
        assert r["a"] == r["b"] and r["risk"] == r["L"] == r["lr"] and r["flood"] == r["F"], (k, r)

def test_plan_b_is_never_deployed_without_operator_approval_and_one_alternative_only(page):
    go(page, "bridge", 18)
    assert page.evaluate("pbSnap()._life.active") == AA and page.evaluate("UI.operator.filter(o=>o.story==='prepared').length") == 0
    page.evaluate("document.querySelector('.brdeploy').click()"); time.sleep(.5)
    L = page.evaluate("(()=>{pbInit();pbGo(pbN()-1);render();return pbSnap()._life})()"); o = page.evaluate(OBS)
    assert L["active"] == "Plan B Part 2" and L["plans"]["Plan B Part 2"]["deployed"] and L["plans"]["Plan B Part 2"]["approved"]
    assert not L["plans"].get("Plan B Part 1", {}).get("deployed") and L["plans"][AA]["superseded"] and not L["plans"][AA]["deployed"]
    assert o["chips"][B2] == "Deployed" and o["chips"][B1] == "Alternative"
    assert o["depl"].startswith("Deployed (") and "Plan B \u2013 Part 2 Deployed" in page.evaluate("[...document.querySelectorAll('.obanner')].map(e=>e.innerText).join(' ')")
    # going back before the operator gate must not keep the deployment
    go(page, "bridge", 15); assert page.evaluate("pbSnap()._life.active") == AA
    page.evaluate("resetBridge()"); time.sleep(.3)
    go(page, "bridge", 18); assert page.evaluate("pbSnap()._life.active") == AA

def test_operator_override_deploys_exactly_the_selected_alternative(page):
    go(page, "bridge", 18)
    try:
        page.click("input[name=opmode] >> nth=1"); time.sleep(.3)           # real radio: Select Alternative Plan
        page.select_option("select[aria-label='Alternative plan']", "Plan B Part 1"); time.sleep(.3)
        page.fill("#opnote", "override for the test"); time.sleep(.2)
        assert page.evaluate("pbSnap()._life.active") == AA
        page.evaluate("document.querySelector('.brdeploy').click()"); time.sleep(.5)
        L = page.evaluate("(()=>{pbInit();pbGo(pbN()-1);render();return pbSnap()._life})()")
        assert L["active"] == "Plan B Part 1" and not L["plans"]["Plan B Part 2"]["deployed"]
    finally:
        page.evaluate("resetBridge()"); time.sleep(.3)

ZFN = {2: "generated, not deployed", 3: "validated, not deployed", 4: "approved, not deployed", 5: "in force", 6: "in force, stale: reassessment pending", 7: "in force, stale: reassessment pending",
       8: "generated, not deployed", 9: "validated, not deployed", 10: "approved, not deployed", 11: "in force", 12: "in force", 13: "in force", 14: "in force", 15: "in force, stale: reassessment pending",
       16: "recommended, not deployed", 17: "recommended, validated, awaiting approval", 18: "recommended, validated, awaiting approval"}
@pytest.mark.parametrize("k", range(len(IDS)), ids=[f"ml_k{k}" for k in range(len(IDS))])
def test_ml_tab_follows_the_same_event_position(page, k):
    x = EXPECT[k]; go(page, "ml", k)
    if k == 0: pass
    o = page.evaluate(MLOBS)
    assert o["fail"].startswith(f"{len(x['failed'])} Confirmed Network Failures"), o["fail"]
    if k >= 12: assert "Failed" in o["risk"] and "No road-risk forecast" not in o["risk"]
    else: assert "No road-risk forecast issued yet" in o["risk"]
    assert ("nothing is shown before it has happened" not in o["stress"]) == x["stress"], o["stress"][:120]
    flags = page.evaluate("[...document.querySelectorAll('.mltlv li')].map(l=>l.classList.contains('tl-done'))")
    assert flags == sorted(flags, reverse=True) and sum(flags) >= k + 1, "done rows are a prefix of the one shared timeline"
    assert (o["stale"] == 1) == (k in (6, 7, 15)), (k, o["alert"][:90])
    if "Plan B Part 2" in o["alert"]: assert "(recommended" in o["alert"]
    if k >= 2: assert f"ETAs are those of" in o["zonefn"] and ZFN[k] in o["zonefn"], (k, o["zonefn"])

def test_ml_timeline_row_origins(page):
    go(page, "ml", 18); rows = page.evaluate("[...document.querySelectorAll('.mltlv li')].map(l=>l.innerText.replace(/\\s+/g,' ').trim())")
    def w(txt): return [r for r in rows if txt in r][0]
    assert w("Confirm the flood").endswith("Confirmed") and w("Approve Plan A (scripted)").endswith("Scripted") and w("Deploy Plan A (simulated)").endswith("Scripted")
    assert w("Approve Adapted Plan A (scripted)").endswith("Scripted") and w("Priority index recalculated").endswith("Derived")
    assert w("Link risk: no forecast issued yet").endswith("Not rerun"), "no ML reassessment is stored after Bridge 1; it is not shown as an executed event"
    assert w("Road risk forecast").endswith("Completed") and w("Stress-test both plans").endswith("Completed")

def test_no_console_errors(page):
    assert page.errs == [], page.errs

def test_evidence_screenshots(page):
    if not EVID: pytest.skip("set FLOODOPS_EVIDENCE_DIR")
    os.makedirs(EVID, exist_ok=True); rows = []
    for k in range(len(IDS)):
        for tab in ("bridge", "ml"):
            go(page, tab, k); o = page.evaluate(OBS) if tab == "bridge" else page.evaluate(MLOBS)
            if tab == "bridge":
                rows.append(dict(k=k, id=IDS[k], time=TIMES[k], failed=o["life"]["failed"], in_force=o["life"]["active"], recommended=o["life"]["rec"], chips=o["chips"], people_reached=o["pr"], zones_served=o["zones"], validation=o["valid"], deployment=o["depl"], deploy_button_disabled=o["btn"]))
            if k in (0, 1, 2, 5, 6, 8, 11, 13, 14, 15, 16, 18): page.screenshot(path=os.path.join(EVID, f"{tab}_k{k:02d}_{IDS[k]}.png"))
    json.dump(rows, open(os.path.join(EVID, "event_by_event.json"), "w"), indent=1, ensure_ascii=False)
