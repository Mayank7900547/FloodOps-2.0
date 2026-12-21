"""Final cross-module audit + ML map upgrade. FLOODOPS_FINAL_HTML = built page (FloodOps_Dashboard_20_final_audit.html)."""
import json, os, re, time
import pytest
FINAL = os.environ.get("FLOODOPS_FINAL_HTML")
pytestmark = pytest.mark.skipif(not FINAL or not os.path.exists(FINAL or ""), reason="set FLOODOPS_FINAL_HTML")
HTML = open(FINAL, encoding="utf-8").read() if FINAL and os.path.exists(FINAL) else ""
D = json.loads(re.findall(r'<script id="data" type="application/json">(.*?)</script>', HTML, re.S)[-1]) if HTML else {}
R = D.get("ml_reference_demo", {})

def band(p): return "Critical" if p >= 85 else "High" if p >= 70 else "Moderate" if p >= 45 else "Low"
def test_reference_demo_values_and_bands_are_untouched_and_coherent():
    z = {x["idx"]: x for x in R["zones"]}
    assert [z[i]["amb"] for i in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6")] == [12, 10, 5, 8, 7, 6] and sum(x["amb"] for x in R["zones"]) == 48
    assert [z[i]["fire"] for i in ("Z1", "Z2", "Z3", "Z4", "Z5", "Z6")] == [8, 7, 3, 5, 4, 3] and sum(x["fire"] for x in R["zones"]) == 30
    assert [(x["idx"], x["P"], x["cat"]) for x in R["zones"]] == [("Z1", 91, "Critical"), ("Z2", 76, "High"), ("Z3", 34, "Low"), ("Z4", 52, "Moderate"), ("Z5", 48, "Moderate"), ("Z6", 41, "Low")]
    assert all(band(x["P"]) == x["cat"] for x in R["zones"])                       # one band table explains every approved classification (Z5 48 = Moderate)
    assert [x["H"] for x in R["zones"]] == [.82, .58, .21, .37, .33, .29]
    assert R["fleet_available"] == {"ambulances": 40, "fire_brigades": 60}

def test_reference_network_uses_one_display_threshold_and_bridge2_stays_unconfirmed():
    for name, typ, risk, status, cls in R["network"]:
        if risk is None: assert status.startswith("Failed"); continue
        v = float(risk.rstrip("%")) / 100
        assert (status == "At Risk") == (v >= .5), (name, risk, status)              # Bridge 3 62.4% and Link A 62.14% are At Risk, like Bridge 2
    assert R["map_risk"]["failed"] == ["bridge_1"] and "bridge_2" not in R["map_risk"]["failed"] and "bridge_2" in R["map_risk"]["risk"]
    assert D["stories"]["prepared"]["failure_links"] == {"first": "bridge_1", "second": "bridge_2"}

pw = pytest.importorskip("playwright.sync_api")
@pytest.fixture(scope="module")
def page():
    with pw.sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1672, "height": 941}); pg.errs = []
        pg.on("pageerror", lambda e: pg.errs.append(str(e)))
        pg.on("console", lambda m: pg.errs.append(m.text) if m.type == "error" and "ERR_" not in m.text and "api/" not in m.text else None)
        pg.goto("file://" + os.path.abspath(FINAL)); time.sleep(1.5); yield pg; b.close()
def js(pg, code): return pg.evaluate(code)
def show(pg, tab, k=None, data="live"):
    pg.evaluate(f"UI.tab='{tab}';ML.data='{data}';" + (f"pbInit();pbGo({k});" if k is not None else "") + "render()"); time.sleep(.45)
def text(pg, sel): return pg.evaluate(f"[...document.querySelectorAll('{sel}')].map(e=>e.innerText).join(' | ')")

def test_bridge_kpi_times_equal_event_history_times(page):
    show(page, "bridge", js(page, "pbEvents().length-1"))
    ev = js(page, "pbEvents().map(e=>({id:e.id,t:e.t}))"); t = {e["id"]: e["t"] for e in ev}
    kp = text(page, ".bk")
    assert f"Confirmed ({t['ad1']})" in kp and f"Confirmed ({t['ad3']})" in kp, kp

def test_population_and_people_reached_come_from_current_generated_scenario(page):
    show(page, "bridge", js(page, "pbEvents().length-1"))
    kp = text(page, ".bk"); s = D["stories"]["prepared"]["snapshots"][-1]
    risk = sum(z["people_at_risk"] for z in s["optimizer"]["zones"]); assert risk == 731820 and "7,31,820" in kp and "514,038" not in kp and "5,14,038" not in kp
    reached = [p for p in s["bridge"]["plans"] if p["label"] == "Plan B Part 2"][0]["people_reached"]; assert reached == 100876 and "1,00,876" in kp
    show(page, "ml", None, "live"); assert "7,31,820" in text(page, ".mlzt")

def test_live_ml_and_bridge_agree_on_confirmed_failures_at_every_event(page):
    N = js(page, "pbEvents().length")
    for k in range(N):
        show(page, "bridge", k); br = js(page, "snap().state.confirmed.failed_links.length")
        bridge_txt = text(page, ".bk")
        show(page, "ml", None, "live"); ml_txt = text(page, ".mlkpis .kt")
        assert js(page, "UI.pb") == k
        m = re.search(r"(\d+)\s*\n?\s*Confirmed Network", ml_txt); assert m and int(m.group(1)) == br, (k, ml_txt[:120])
        assert bridge_txt.count("FAILED") == br, (k, bridge_txt[:200])

def test_bridge2_is_predicted_not_failed_until_its_confirmation_event(page):
    ev = js(page, "pbEvents().map(e=>e.id)"); ml2, ad3 = ev.index("ml2"), ev.index("ad3")
    show(page, "ml", ml2, "live"); assert js(page, "snap().state.confirmed.failed_links") == ["bridge_1"]
    assert "Bridge 2" in text(page, ".mlkp") and "Predicted, not confirmed" in text(page, ".mlkp")
    show(page, "ml", ad3, "live"); assert set(js(page, "snap().state.confirmed.failed_links")) == {"bridge_1", "bridge_2"}

def test_navigation_preserves_the_shared_clock(page):
    show(page, "bridge", 9)
    for tab in ("ml", "alloc", "drain", "val", "overview", "bridge", "ml"): show(page, tab, None); assert js(page, "UI.pb") == 9, tab

def test_stress_test_panel_is_gated_on_the_stress_event(page):
    ev = js(page, "pbEvents().map(e=>e.id)"); st = ev.index("st")
    show(page, "ml", st - 1, "live"); assert "Plan B Part 1" not in text(page, ".mlstp") and "stress-test event" in text(page, ".mlstp")
    show(page, "ml", st, "live"); tx = text(page, ".mlstp"); assert "Part 1" in tx and "Part 2" in tx and "Stress mean" in tx
    assert "is deployed" not in text(page, ".mlkp") and "recommended by Optimization" not in text(page, ".mlkp")      # nothing is recommended or deployed at the stress-test event

def test_live_timeline_has_approval_before_every_deployment_and_nothing_future_completed(page):
    N = js(page, "pbEvents().length")
    show(page, "ml", N - 1, "live"); rows = js(page, "[...document.querySelectorAll('.mltlv li')].map(l=>({t:l.children[1].textContent,tx:l.children[2].textContent,done:l.classList.contains('tl-done')}))")
    for i, r in enumerate(rows):
        if r["tx"].startswith("Implementation: Deploy"): assert any(q["tx"].startswith("Operator: Approve") for q in rows[:i]), r
    show(page, "ml", js(page, "pbEvents().findIndex(e=>e.id==='ml2')"), "live"); rows = js(page, "[...document.querySelectorAll('.mltlv li')].map(l=>({tx:l.children[2].textContent,done:l.classList.contains('tl-done')}))")
    assert not any(r["done"] and "Confirm Bridge 2" in r["tx"] for r in rows)

def test_reference_demo_is_fixed_and_never_follows_the_live_clock(page):
    show(page, "ml", 0, "ref"); a = text(page, ".mlwrap"); show(page, "ml", js(page, "pbEvents().length-1"), "ref"); b = text(page, ".mlwrap")
    assert a == b and "Not Live Engine Output" in a and "T+100" in a and "Highest-Risk Remaining Link" in a and "Elevated Priority Zones" in a
    assert re.search(r"48\s*\n?\s*Estimated Ambulances", a) and re.search(r"30\s*\n?\s*Estimated Fire", a) and "7,31,820" not in a and "4,22,799" not in a

def test_ml_map_reuses_the_bridge_map_foundation_in_both_modes(page):
    for mode in ("live", "ref"):
        show(page, "ml", js(page, "pbEvents().length-1"), mode)
        n = page.evaluate("({hosp:document.querySelectorAll('.gis .hosp').length,dep:document.querySelectorAll('.gis .depb').length,zones:document.querySelectorAll('.gis .zlab').length,x:document.querySelectorAll('.gis .xm').length,call:document.querySelectorAll('.gis .bcall').length,roads:document.querySelectorAll('.gis canvas').length})")
        assert n["hosp"] == 14 and n["dep"] == 1 and n["zones"] == 6 and n["call"] >= 2 and page.evaluate("GIS.side === true") and n["roads"] >= 1, (mode, n)
        for lab in ("Flood Hazard", "Operational Priority", "Resource Need", "Road risk"):
            page.get_by_role("button", name=lab, exact=True).first.click(); time.sleep(.4); assert page.locator(".gis .zlab").count() == 6
    show(page, "ml", js(page, "pbEvents().findIndex(e=>e.id==='ml2')"), "live"); assert page.locator(".gis .bcall.bad").count() == 1 and page.locator(".gis .bcall.amb").count() == 1   # Bridge 1 failed, Bridge 2 predicted only

def test_no_console_errors(page): assert page.errs == []


def test_ml_play_button_drives_the_shared_event_clock(page):
    show(page, "ml", 0, "live")
    assert page.locator(".mlplay").count() == 2
    before = js(page, "UI.pb")
    page.get_by_role("button", name="Play the incident events").click(); time.sleep(3.2)
    moved = js(page, "UI.pb"); assert moved > before and js(page, "UI.playing") is True
    page.get_by_role("button", name="Pause playback").click(); time.sleep(.3); held = js(page, "UI.pb"); time.sleep(2.6)
    assert js(page, "UI.pb") == held and js(page, "UI.playing") is False
    assert page.inner_text(".mlev") == f"Event {held + 1}/{js(page, 'pbEvents().length')}"
    page.get_by_role("button", name="Reset to the start").click(); time.sleep(.3); assert js(page, "UI.pb") == -1
    show(page, "ml", 0, "ref"); assert page.locator(".mlplay").count() == 0       # Reference Demo is a fixed T+100 snapshot
