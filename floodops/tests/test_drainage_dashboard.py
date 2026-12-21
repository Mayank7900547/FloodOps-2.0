"""Stage 3/4 acceptance: the standalone dashboard shows exactly what the Python model produced, and every control works."""
import json, sys, threading, urllib.request
from pathlib import Path
import pytest
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
from floodops.drainage import model as M, payload as P
from build_drainage_dashboard import build_html
import serve_drainage as SV
CFG = M.load_config(); RES = M.run_all(CFG)
pw = pytest.importorskip("playwright.sync_api")

@pytest.fixture(scope="module")
def html_file(tmp_path_factory):
    p = tmp_path_factory.mktemp("d") / "drainage.html"; p.write_text(build_html(), encoding="utf-8"); return p
@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        b = p.chromium.launch(); yield b; b.close()
@pytest.fixture()
def page(browser, html_file):
    pg = browser.new_page(viewport={"width": 1672, "height": 941}); errs = []; pg.errors = errs
    pg.on("pageerror", lambda e: errs.append(str(e))); pg.goto("file://" + str(html_file)); pg.wait_for_timeout(700); yield pg; pg.close()
f2 = lambda v: f"{M.round_half_up(v, 2):.2f}"
def pick(pg, i): pg.click(f'.srow[data-i="{i}"]')
def run(pg, i): pick(pg, i); pg.click("#run"); pg.wait_for_function("!FloodOpsDrainage.state().busy", timeout=8000)
def table(pg): return pg.evaluate("[...document.querySelectorAll('#zbody tr')].map(r => [...r.children].map(c => c.innerText.trim().replace(/\\s+/g,' ')))")

def test_payload_is_the_model_output_and_has_geometry():
    pl = P.build_payload(); assert pl["results"] == RES and set(pl["geometry"]["zones"]) == set(M.ZONES)
    assert len(pl["geometry"]["critical"]) == 16 and pl["geometry"]["roads"]["primary"] and "zone_fraction_override" in json.dumps(CFG)
def test_page_loads_at_baseline_without_errors(page):
    assert page.errors == []; assert page.inner_text("#kv1") == "3.22 m" and page.inner_text("#kv2") == "40%" and page.inner_text("#kv3") == "No Drain B" and page.inner_text("#kv4") == "45 mm/hr" and page.inner_text("#kv5") == "High"
    assert "Mean Zone Water Level" in page.inner_text("#k1") and "unweighted mean" in page.inner_text("#k1")
    assert len(page.query_selector_all(".srow")) == 5 and page.query_selector(".srow.sel input").get_attribute("value") == "0"
@pytest.mark.parametrize("sid", range(5))
def test_run_updates_every_panel_from_the_model(page, sid):
    run(page, sid); r = RES[sid]; assert page.errors == []
    assert page.inner_text("#kv1") == f2(r["overall"]["selected_m"]) + " m" and page.inner_text("#impsel") == f"(Selected: {r['scenario']['name']})"
    rows = table(page)
    for row, z in zip(rows, r["zones"]):
        assert row[2] == f2(z["selected_m"]) and row[5].endswith({"open": "Open", "partial": "Partially Open", "blocked": "Blocked"}[z["road"]])
    assert rows[-1][2] == f2(r["overall"]["selected_m"])
    assert f"{r['roads']['open']} / 6" in page.inner_text("#imp") and f"{r['zones_improved']} / 6" in page.inner_text("#imp")
    assert page.eval_on_selector_all("#kt li span", "els => els.map(e => e.textContent)") == P.result_for(sid)["takeaways"] and f2(r["overall"]["selected_m"]) in page.inner_text("#kt")
    assert page.evaluate("FloodOpsDrainage.state().committed") == sid and r["provenance"]["flood_state_version"] in page.inner_text("#prov")
def test_choosing_a_scenario_runs_it(page):
    # current behaviour (integrated-dashboard build): picking a scenario runs it at once; there is no separate preview step
    pick(page, 3); page.wait_for_function("!FloodOpsDrainage.state().busy", timeout=8000)
    assert page.evaluate("FloodOpsDrainage.state().committed") == 3 and page.inner_text("#kv1") == f2(RES[3]["overall"]["selected_m"]) + " m"
    assert page.evaluate("getComputedStyle(document.getElementById('mcaption')).display") == "none"
def test_key_takeaways_fit_their_card_in_every_scenario(page):
    for sid in range(5):
        run(page, sid)
        r = page.evaluate("""() => { const c = document.getElementById('kcard').getBoundingClientRect(), k = document.getElementById('kt').getBoundingClientRect(), p = document.getElementById('prov').getBoundingClientRect();
                              return { inside: k.bottom <= c.bottom - 4, apart: p.bottom <= k.top + 1, provIn: p.top >= c.top && p.bottom <= c.bottom }; }""")
        assert r == {"inside": True, "apart": True, "provIn": True}, (sid, r)
def test_no_stacking_and_reset_restores_baseline(page):
    run(page, 4); run(page, 1); one = table(page); assert one[0][2] == f2(RES[1]["zones"][0]["selected_m"])
    page.click("#reset"); page.wait_for_function("!FloodOpsDrainage.state().busy", timeout=8000)
    assert page.inner_text("#kv1") == "3.22 m" and page.inner_text("#kv2") == "40%" and page.inner_text("#kv3") == "No Drain B" and page.inner_text("#kv5") == "High"
    assert all(r[2] == r[1] and r[4] == "0.0%" for r in table(page)) and "0 / 6" in page.inner_text("#imp")
    assert [e["type"] for e in page.evaluate("FloodOpsDrainage.events")] == ["run", "run", "reset"] and page.evaluate("FloodOpsDrainage.events")[-1]["scenario_id"] == 0
def test_drain_assets_change_with_the_scenario(page):
    run(page, 2); assert "Cleared" in page.inner_text("#map") and "Installed" in page.inner_text("#map") and page.inner_text("#kv2") == "0%" and page.inner_text("#kv3") == "Drain B Added"
    run(page, 3); assert "Relocated" in page.inner_text("#map") and "Former Drain A site" in page.inner_text("#map") and "Proposed" in page.inner_text("#map")
def test_map_colours_follow_the_modeled_levels(page):
    base = page.evaluate("FloodOpsDrainage.levels()"); run(page, 4); after = page.evaluate("FloodOpsDrainage.levels()")
    assert all(base[z] != after[z] for z in M.ZONES)                                   # every zone is recoloured from its own modeled level
def test_zone_table_and_map_are_linked(page):
    page.click('#zbody tr[data-z="Z3"]'); assert page.query_selector('.zlab[data-z="Z3"].sel') is not None and "sel" in page.get_attribute('#zbody tr[data-z="Z3"]', "class")
    page.click('.zlab[data-z="Z5"]'); assert "sel" in page.get_attribute('#zbody tr[data-z="Z5"]', "class") and "sel" not in page.get_attribute('#zbody tr[data-z="Z3"]', "class")
def test_map_controls_and_legend(page):
    z0 = page.evaluate("FloodOpsDrainage.map.getZoom()"); page.click("#zin"); page.wait_for_timeout(500); assert page.evaluate("FloodOpsDrainage.map.getZoom()") > z0
    page.click("#zhome"); page.wait_for_timeout(300); assert abs(page.evaluate("FloodOpsDrainage.map.getZoom()") - z0) < 1e-6   # zoomSnap is 0 in the widened view, so allow float noise
    page.click("#lgh"); assert page.evaluate("document.getElementById('legend').classList.contains('min')"); page.select_option("#basemap", "osm"); page.select_option("#basemap", "roads")
def test_chart_has_five_scenarios_and_matches_model(page):
    assert len(page.query_selector_all("#chart rect[data-i]")) == 10 or len(page.query_selector_all("#chart rect")) >= 5
    txt = page.inner_text("#chart") if False else page.evaluate("document.getElementById('chart').textContent")
    for r in RES: assert f2(r["overall"]["selected_m"]) + " m" in txt
def test_layout_matches_reference_regions(page):
    box = lambda s: page.eval_on_selector(s, "e => { const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map(Math.round) }")
    assert box("#mapcard")[:2] == [249, 180] and abs(box("#mapcard")[2] - 834) <= 1 and box("#ivcard")[:2] == [1098, 180] and box("#tcard")[:2] == [249, 533] and box("#kcard")[:2] == [1169, 784]
def test_scales_with_the_window(browser, html_file):
    pg = browser.new_page(viewport={"width": 1280, "height": 720}); pg.goto("file://" + str(html_file)); pg.wait_for_timeout(500)
    assert abs(pg.eval_on_selector("#stage", "e => e.getBoundingClientRect().width") - 1280) <= 2 and pg.evaluate("document.documentElement.scrollWidth") <= 1281; pg.close()

@pytest.fixture(scope="module")
def server(tmp_path_factory):
    srv = SV.ThreadingHTTPServer(("127.0.0.1", 0), SV.make_handler(build_html(), tmp_path_factory.mktemp("s") / "events.jsonl")); threading.Thread(target=srv.serve_forever, daemon=True).start(); yield srv; srv.shutdown()
def test_server_runs_the_python_model_for_each_scenario(server):
    base = f"http://127.0.0.1:{server.server_address[1]}"
    for sid in range(5):
        j = json.loads(urllib.request.urlopen(f"{base}/api/run?scenario={sid}").read()); assert j["result"] == RES[sid] and j["source"] == "live"
    with pytest.raises(Exception): urllib.request.urlopen(f"{base}/api/run?scenario=9")
def test_served_page_uses_the_live_model_and_logs_events(browser, server):
    pg = browser.new_page(viewport={"width": 1672, "height": 941}); errs = []; pg.on("pageerror", lambda e: errs.append(str(e))); pg.goto(f"http://127.0.0.1:{server.server_address[1]}/"); pg.wait_for_timeout(600)
    pg.click('.srow[data-i="4"]'); pg.click("#run"); pg.wait_for_function("!FloodOpsDrainage.state().busy", timeout=8000)
    assert "live Python model" in pg.inner_text("#prov") and errs == []; pg.close()
