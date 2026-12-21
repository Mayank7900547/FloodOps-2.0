"""Rendering regression tests for the Resource Allocation map. They open the built dashboard in headless Chromium (Playwright) and
check the behaviours the map must keep. Skipped when Playwright or its browser is not installed. Map tiles are served from a local
stand-in (or refused) so the online/offline logic is tested without the network; this says nothing about the real tile provider."""
import pathlib
import subprocess
import sys

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
ROOT = pathlib.Path(__file__).resolve().parents[1]
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8ffff3f0005fe02fea7d6c9ac0000000049454e44ae426082")


@pytest.fixture(scope="module")
def html(tmp_path_factory):
    out = tmp_path_factory.mktemp("dash") / "dash.html"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build_dashboard.py"), str(out)], check=True, cwd=ROOT,
                   env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src")}, capture_output=True)
    return out


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:  # browser not installed
            pytest.skip(f"no Chromium: {e}")
        yield b
        b.close()


def open_alloc(browser, html, tiles="refuse"):
    pg = browser.new_page(viewport={"width": 1672, "height": 940})
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    if tiles == "serve":
        pg.route("**/tile.openstreetmap.org/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    else:
        pg.route("**/tile.openstreetmap.org/**", lambda r: r.abort())
    pg.route("**/*arcgisonline.com/**", lambda r: r.abort())
    pg.route("**/fonts.googleapis.com/**", lambda r: r.abort())
    pg.goto(html.as_uri())
    pg.click('#nav button:has-text("Resource Allocation")')
    pg.wait_for_timeout(900)
    pg.errs = errs
    return pg


GEOM = """() => { const root = GIS.div.getBoundingClientRect(), R = e => { const r = e.getBoundingClientRect(); return {l:r.left-root.left,t:r.top-root.top,r:r.right-root.left,b:r.bottom-root.top}; };
  return { root: {w: root.width, h: root.height}, zl: [...GIS.div.querySelectorAll('.zlab')].map(e => ({r: R(e), txt: e.innerText.replace(/\s+/g,' ')})),
    names: [...GIS.div.querySelectorAll('.hosp span')].map(e => ({r: R(e), txt: e.textContent})), icons: [...GIS.div.querySelectorAll('.hosp i')].map(R),
    dep: {i: R(GIS.div.querySelector('.depb i')), s: R(GIS.div.querySelector('.depb span')), txt: GIS.div.querySelector('.depb span').textContent},
    ctl: [...GIS.div.querySelectorAll('.leaflet-control')].map(R).filter(r => r.r > r.l && r.b > r.t) }; }"""


def hit(a, b, p=0):
    return a["l"] < b["r"] + p and b["l"] < a["r"] + p and a["t"] < b["b"] + p and b["t"] < a["b"] + p


def test_initial_extent_all_six_zones_and_no_errors(browser, html):
    pg = open_alloc(browser, html)
    g = pg.evaluate(GEOM)
    assert len(g["zl"]) == 6 and not pg.errs
    for z in g["zl"]:                       # every label fully inside the initial view, readable size
        assert z["r"]["l"] >= 0 and z["r"]["t"] >= 0 and z["r"]["r"] <= g["root"]["w"] and z["r"]["b"] <= g["root"]["h"], z
    fs = pg.evaluate("() => getComputedStyle(GIS.div.querySelector('.zlab b')).fontSize")
    assert float(fs[:-2]) >= 18
    b = pg.evaluate("() => { const v = GIS.map.getBounds(), g = allocGeom().b; return [v.getSouth()-g.s, v.getWest()-g.w, g.n-v.getNorth(), g.e-v.getEast()]; }")
    assert all(abs(x) < 1e-3 for x in b)    # the view is the six-zone study area, not the whole node set
    pg.close()


def test_labels_do_not_collide_or_clip(browser, html):
    pg = open_alloc(browser, html)
    g = pg.evaluate(GEOM)
    assert 1 <= len(g["names"]) <= 4          # a small subset at the initial zoom
    blockers = [z["r"] for z in g["zl"]] + g["ctl"] + [g["dep"]["i"], g["dep"]["s"]]
    for n in g["names"]:
        r = n["r"]
        assert r["l"] >= 0 and r["t"] >= 0 and r["r"] <= g["root"]["w"] and r["b"] <= g["root"]["h"], n
        assert not any(hit(r, b) for b in blockers), n
    for i, a in enumerate(g["names"]):
        assert not any(hit(a["r"], b["r"]) for b in g["names"][i + 1:])
    s = g["dep"]["s"]
    assert not any(hit(s, z["r"]) for z in g["zl"]) and not any(hit(s, c) for c in g["ctl"])
    pg.close()


def test_label_choice_ignores_scenario_demand(browser, html):
    pg = open_alloc(browser, html)
    first = pg.evaluate("() => GIS.hm.filter(x => x.mk.getElement().querySelector('span')).map(x => x.id).sort()")
    pg.click('.ptile:has-text("S5")'); pg.wait_for_timeout(300)
    assert pg.evaluate("() => GIS.hm.filter(x => x.mk.getElement().querySelector('span')).map(x => x.id).sort()") == first
    pg.close()


def test_all_14_hospitals_and_depot_are_discoverable(browser, html):
    pg = open_alloc(browser, html)
    d = pg.evaluate("() => ({ n: GIS.hm.length, names: GIS.hm.map(x => x.n.name), tips: GIS.hm.map(x => x.mk.getTooltip().getContent()), pop: GIS.hm.every(x => x.mk.getPopup()),"
                    " dep: GIS.dm.getTooltip().getContent(), text: document.body.innerText })")
    assert d["n"] == 14 and d["pop"]
    assert all(t == f"Hospital: {n}" for t, n in zip(d["tips"], d["names"]))
    assert not any("sevenhills" in n.lower() or "srl" in n.lower() for n in d["names"])
    assert d["dep"] == "Marol Fire Brigade — Simulated Response Depot"
    assert "AE-01" not in d["text"]
    assert pg.evaluate(GEOM)["dep"]["txt"] == "Response Depot"
    pg.close()


def test_risk_classes_drive_polygons_and_legend(browser, html):
    pg = open_alloc(browser, html)
    cls = pg.evaluate("() => [100, 40, 39.5, 39, 20, 19, 10, 9, 0].map(v => riskClass(v).key)")
    assert cls == ["vh", "vh", "h", "h", "h", "m", "m", "l", "l"]
    for key in ("S1", "S2", "S3", "S4", "S5", "S6"):
        pg.click(f'.ptile:has-text("{key}")'); pg.wait_for_timeout(250)
        r = pg.evaluate("""() => { const sc = AL.scenario; const polys = []; GIS.ov.eachLayer(l => { if (l instanceof L.Polygon && !(l instanceof L.Rectangle)) polys.push(l.options.fillColor.toLowerCase()); });
          const labels = [...GIS.div.querySelectorAll('.zlab')].map(e => +e.querySelector('span').textContent.replace(/,/g,'')); 
          const want = sc.zones.map(z => riskClass(+z.people).color.toLowerCase()).sort(), got = [...polys].sort();
          const leg = [...document.querySelectorAll('.mapside .gis-legend .dot')].slice(0, 4).map(e => e.style.background);
          return { want, got, labels: labels.sort((a, b) => a - b), people: sc.zones.map(z => +z.people).sort((a, b) => a - b), n: leg.length }; }""")
        assert r["want"] == r["got"] and r["labels"] == r["people"] and r["n"] == 4, (key, r)
    pg.close()


def test_colour_modes_change_polygons_and_legend(browser, html):
    pg = open_alloc(browser, html)
    snap = "() => ({ fills: (() => { const o = []; GIS.ov.eachLayer(l => { if (l instanceof L.Polygon) o.push(l.options.fillColor); }); return o.join(); })(), legend: document.querySelector('.mapside .gis-legend b:not(.lgh)').textContent, pressed: [...document.querySelectorAll('input[name=mapcolour]')].map(b => b.checked).join() })"
    a = pg.evaluate(snap)
    pg.click('.mcopt:has-text("Served")'); pg.wait_for_timeout(250)
    b = pg.evaluate(snap)
    assert a["fills"] != b["fills"] and a["legend"] != b["legend"] and a["pressed"] == "true,false" and b["pressed"] == "false,true"
    pg.click('.mcopt:has-text("People at Risk")'); pg.wait_for_timeout(250)
    assert pg.evaluate(snap) == a
    pg.close()


def test_manual_edit_updates_the_draft_map(browser, html):
    pg = open_alloc(browser, html)
    pg.locator("table.wi tr").nth(1).locator("input").first.fill("55")
    pg.wait_for_timeout(300)
    r = pg.evaluate("() => ({ stale: AL.stale, lab: GIS.div.querySelector('.zlab span').textContent })")
    pg.locator("table.wi tr").nth(1).locator("input").first.dispatch_event("change")
    pg.wait_for_timeout(300)
    r = pg.evaluate("() => { const z = [...GIS.div.querySelectorAll('.zlab')].find(e => e.querySelector('b').textContent === 'Z1'); return { stale: AL.stale, v: z.querySelector('span').textContent, fills: (() => { const o = []; GIS.ov.eachLayer(l => { if (l instanceof L.Polygon) o.push(l.options.fillColor.toLowerCase()); }); return o; })() }; }")
    assert r["stale"] and r["v"] == "55" and RISK_VH in r["fills"]
    pg.close()


RISK_VH = "#f27f7f"


def test_map_table_highlighting(browser, html):
    pg = open_alloc(browser, html)
    pg.locator("table.wi tr").nth(3).click(position={"x": 5, "y": 5}); pg.wait_for_timeout(250)
    sel = pg.evaluate("() => { const w = []; GIS.ov.eachLayer(l => { if (l instanceof L.Polygon) w.push(l.options.weight); }); return { sel: AL.sel, w: w.sort() }; }")
    assert sel["sel"] and sel["w"][-1] == 4 and sel["w"].count(4) == 1
    pg.evaluate("() => selZone(AL.sel)"); pg.wait_for_timeout(250)          # same zone again clears the selection
    assert pg.evaluate("() => AL.sel") is None
    pg.locator(".zlab").nth(0).click(force=True); pg.wait_for_timeout(250)    # map label click selects, and the table row follows
    assert pg.evaluate("() => AL.sel") and pg.locator("table.wi tr.sel").count() >= 1
    pg.close()


def test_tab_switch_and_return_does_not_crop(browser, html):
    pg = open_alloc(browser, html)
    before = pg.evaluate("() => ({ s: GIS.map.getSize(), z: GIS.map.getZoom(), c: GIS.map.getCenter() })")
    pg.click('#nav button:has-text("Overview")'); pg.wait_for_timeout(400)
    pg.click('#nav button:has-text("Resource Allocation")'); pg.wait_for_timeout(900)
    after = pg.evaluate("() => ({ s: GIS.map.getSize(), z: GIS.map.getZoom(), c: GIS.map.getCenter(), inview: [...GIS.div.querySelectorAll('.zlab')].every(e => { const r = e.getBoundingClientRect(), m = GIS.div.getBoundingClientRect(); return r.left >= m.left && r.right <= m.right && r.top >= m.top && r.bottom <= m.bottom; }) })")
    assert after["s"] == before["s"] and abs(after["z"] - before["z"]) < 1e-6 and after["inview"]
    assert abs(after["c"]["lat"] - before["c"]["lat"]) < 1e-6 and not pg.errs
    pg.close()


def test_layer_order_and_scale(browser, html):
    pg = open_alloc(browser, html)
    z = pg.evaluate("() => { const p = n => +getComputedStyle(GIS.map.getPane(n)).zIndex; return { base: p('basepane'), tile: p('tilePane'), zone: p('zonepane'), marker: p('markerPane'), tip: p('tooltipPane'), fill: ALLOC_FILL }; }")
    assert z["base"] < z["zone"] < z["marker"] and z["tile"] < z["zone"] and z["fill"] < 0.6
    sc = pg.evaluate("() => GIS.scale.getPosition()")
    assert sc == "bottomleft"
    pg.close()


def test_no_bridge_symbols_or_routes_on_allocation_map(browser, html):
    pg = open_alloc(browser, html)
    r = pg.evaluate("() => { let lines = 0; GIS.ov.eachLayer(l => { if (l instanceof L.Polyline && !(l instanceof L.Polygon)) lines++; }); return { lines, x: document.querySelectorAll('.xm, .pm, .route, .flash').length }; }")
    assert r == {"lines": 0, "x": 0}
    pg.close()


def test_default_basemap_is_bundled_roads_and_needs_no_api_key(browser, html):
    # CARTO's free raster tiles now return an "API KEY REQUIRED" watermark, so no key-gated
    # provider is used. The default is the bundled OSM roads: no network, no watermark, no notice.
    assert "cartocdn" not in html.read_text(encoding="utf-8")
    pg = open_alloc(browser, html, tiles="serve")
    r = pg.evaluate("() => ({ street: GIS.map.hasLayer(GIS.street), off: GIS.map.hasLayer(GIS.offline), note: GIS.noteEl.textContent })")
    assert r == {"street": False, "off": True, "note": ""}
    pg.close()


def test_optional_online_layer_switching_and_failure_fallback(browser, html):
    pg = open_alloc(browser, html, tiles="serve")           # the user may opt in to online OSM tiles
    pg.evaluate("() => { const i = [...document.querySelectorAll('.leaflet-control-layers-base input')][0]; i.click(); }")
    pg.wait_for_timeout(300)
    r = pg.evaluate("() => ({ street: GIS.map.hasLayer(GIS.street), off: GIS.map.hasLayer(GIS.offline), note: GIS.noteEl.textContent })")
    assert r == {"street": True, "off": False, "note": ""}   # no double drawing of roads
    assert "OpenStreetMap" in pg.evaluate("() => document.querySelector('.leaflet-control-attribution').textContent")
    pg.close()
    pg = open_alloc(browser, html, tiles="refuse")          # online tiles refused: falls back with a notice
    pg.evaluate("() => { const i = [...document.querySelectorAll('.leaflet-control-layers-base input')][0]; i.click(); }")
    pg.wait_for_timeout(900)
    r = pg.evaluate("() => ({ street: GIS.map.hasLayer(GIS.street), off: GIS.map.hasLayer(GIS.offline), note: GIS.noteEl.textContent })")
    assert not r["street"] and r["off"] and "could not be loaded" in r["note"]
    pg.close()


def test_rationale_popover_closes_and_whole_module_fits_a_small_laptop_viewport(browser, html):
    pg = browser.new_page(viewport={"width": 1536, "height": 664})
    pg.goto(html.as_uri())
    pg.click('#nav button:has-text("Resource Allocation")')
    pg.wait_for_timeout(900)
    assert pg.evaluate("() => [document.documentElement.scrollHeight, document.documentElement.scrollWidth]") == [664, 1536]
    assert pg.locator("#al-result .ot").is_visible() and pg.locator(".acgrid .gr").is_visible()
    pg.click('summary:has-text("Full rationale")')
    assert pg.locator("details.recv[open]").count() == 1
    pg.click(".popx >> visible=true")
    assert pg.locator("details.recv[open]").count() == 0
    pg.click('summary:has-text("Full rationale")')
    pg.keyboard.press("Escape")
    assert pg.locator("details.recv[open]").count() == 0
    pg.close()


PEOPLE = {"S1": 110, "S2": 106, "S3": 434, "S4": 305, "S5": 478, "S6": 570}


def test_whole_dashboard_fits_1672x940_and_map_to_legend_proportions(browser, html):
    pg = open_alloc(browser, html)
    m = pg.evaluate("() => ({ sh: document.documentElement.scrollHeight, sw: document.documentElement.scrollWidth, map: GIS.div.getBoundingClientRect().width, leg: document.querySelector('.mapside').getBoundingClientRect().width,"
                    " kl: [...document.querySelectorAll('.kt .kl')].map(e => e.getBoundingClientRect().height < 18), cards: document.querySelectorAll('.acbot > .card').length })")
    assert m["sh"] <= 940 and m["sw"] <= 1672 and all(m["kl"]) and m["cards"] == 3
    assert 2.5 <= m["map"] / m["leg"] <= 4.0     # the reference shows the map about 3.6x the legend; this layout is about 2.9x
    pg.close()


def test_every_preset_uses_spec_inputs_and_every_panel_agrees_with_the_result(browser, html):
    pg = open_alloc(browser, html)
    assert pg.evaluate("() => AL.key") == "S2"
    for key, ppl in PEOPLE.items():
        pg.click(f'.ptile:has-text("{key}")'); pg.wait_for_timeout(250)
        r = pg.evaluate("""() => { const R = AL.result, ch = R.chosen, k = [...document.querySelectorAll('.kt .kv')].map(e => e.textContent.replace(/,/g, ''));
          const tot = document.querySelector('.ot tr.tot').innerText.replace(/\s+/g, ' '), led = R.ledger.map(L => L.allocated + L.remaining === L.available);
          const bars = [...document.querySelectorAll('.scat text')].map(e => e.textContent);
          return { risk: +k[0], reached: +k[1], unreached: +k[2], used: k.slice(5), chart: bars.includes(String(Math.max(...R.zones.map(z => z.people)))), tot, ch: [ch.people_saved, ch.vehicles.ambulances, ch.vehicles.fire_brigades], led, stale: AL.stale,
            plan: document.querySelector('.plancard').innerText.replace(/\s+/g, ' '), pool: [...document.querySelectorAll('.poolcard .pcell em')].map(e => +e.textContent) }; }""")
        assert r["risk"] == ppl and r["reached"] == r["ch"][0] and r["risk"] == r["reached"] + r["unreached"] and not r["stale"]
        assert r["used"][0].startswith(f"{r['ch'][1]} /") and r["used"][1].startswith(f"{r['ch'][2]} /")
        assert f"{r['ch'][0]:,}" in r["tot"] or str(r["ch"][0]) in r["tot"]
        assert all(r["led"]) and r["chart"] and str(r["ch"][0]) in r["plan"].replace(",", "")
        assert r["pool"][2:4] == [r["ch"][1], r["ch"][2]]       # the pool's Allocated cells show the same vehicles
    pg.close()


def test_reset_restores_the_selected_preset_and_scenarios_do_not_carry_over(browser, html):
    pg = open_alloc(browser, html)
    pg.click('.ptile:has-text("S3")'); pg.wait_for_timeout(250)
    a = pg.evaluate("() => JSON.stringify(AL.result.chosen)")
    pg.locator("table.wi tr").nth(1).locator("input").first.fill("77"); pg.wait_for_timeout(200)
    assert pg.evaluate("() => AL.stale")
    pg.click('button:has-text("Reset")'); pg.wait_for_timeout(250)
    assert pg.evaluate("() => JSON.stringify(AL.result.chosen)") == a and not pg.evaluate("() => AL.stale")
    pg.click('.ptile:has-text("S2")'); pg.wait_for_timeout(250)
    assert pg.evaluate("() => AL.result.ledger.map(L => L.available)") == [40, 60]
    pg.close()


def test_bridge_tab_says_people_reached_not_lives_saved(html):
    assert "lives saved" not in html.read_text(encoding="utf-8").lower()


def test_adaptation_and_validation_is_one_sidebar_item(browser, html):
    pg = open_alloc(browser, html)
    labels = pg.evaluate("() => [...document.querySelectorAll('#nav button')].map(b => b.textContent.trim())")
    assert any("Adaptation" in x and "Validation" in x for x in labels) and not any(x in ("Plan Validation", "Adaptation Log") for x in labels)
    pg.close()
