"""Browser tests of the Bridge Scenario page: stage progression, plan synchronisation, operator override with revalidation, gated
deployment, audit trail and reset. Skipped when Playwright / Chromium is not installed."""
import pathlib
import subprocess
import sys

import pytest

pw = pytest.importorskip("playwright.sync_api")
ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    html = tmp_path_factory.mktemp("dash") / "dash.html"
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build_dashboard.py"), str(html)], check=True, cwd=ROOT, env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/usr/local/bin"})
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:                                   # browser binary missing
            pytest.skip(f"no Chromium: {e}")
        pg = b.new_page(viewport={"width": 1672, "height": 940})
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        pg.goto(html.as_uri())
        pg.evaluate("localStorage.clear()")
        yield pg
        b.close()


def text(pg):
    return pg.inner_text("#page")


def fresh(pg, step=4):
    pg.evaluate(f"UI.tab='bridge'; UI.bridgeSeen=true; UI.story='prepared'; UI.operator=[]; UI.part=null; UI.opNote=''; UI.step={step}; render()")
    pg.wait_for_timeout(300)


def kpis(pg):
    return pg.inner_text(".kpis")


def test_a_b_plan_a_then_superseded(page):
    fresh(page, 0)
    assert "Plan A in force (scripted approval)" in text(page) and page.eval_on_selector("#deploybtn", "b => b.disabled")
    fresh(page, 1)
    t = text(page)
    assert "Superseded" in t and "Adapted Plan A" in t and kpis(page).count("FAILED") == 1


def test_c_bridge2_is_a_prediction_and_plan_b_is_inactive(page):
    fresh(page, 2)
    t = text(page)
    assert "PREDICTED" in t and "not a failure" in t and "Contingency" in t
    assert kpis(page).count("FAILED") == 1                                           # only Bridge 1 is confirmed
    assert page.eval_on_selector("#deploybtn", "b => b.disabled")


def test_d_after_bridge2_failure_a_plan_is_recommended_not_deployed(page):
    fresh(page, 3)
    t = text(page)
    assert "recommended" in t and "not deployed" in t.lower() and page.eval_on_selector("#deploybtn", "b => b.disabled")
    fresh(page, 4)
    t = text(page)
    assert kpis(page).count("FAILED") == 2 and "Awaiting Operator Approval" in t
    assert page.eval_on_selector("#deploybtn", "b => !b.disabled")


def test_e_override_revalidates_and_requires_rationale(page):
    fresh(page)
    page.locator("input[name=opmode]").nth(1).check()
    page.wait_for_timeout(300)
    assert page.evaluate("UI.operator.some(o => o.kind === 'revalidated' && o.plan === 'Plan B Part 1' && o.override)")
    assert page.eval_on_selector("#deploybtn", "b => b.disabled")                      # no rationale yet
    page.fill("#opnote", "operator preference")
    assert page.eval_on_selector("#deploybtn", "b => !b.disabled")
    page.click("#deploybtn")
    page.wait_for_timeout(300)
    d = page.evaluate("UI.operator.find(o => o.kind === 'deployed')")
    assert d["plan"] == "Plan B Part 1" and d["override"] is True and d["recommended"] == "Plan B Part 2" and d["note"] == "operator preference"
    assert "Plan B Part 1 deployed (simulated)" in text(page)


def test_failed_validation_blocks_deployment(page):
    fresh(page)
    page.evaluate("B5().plans.find(p => p.chosen).validation[0].passed = false; render()")
    page.wait_for_timeout(200)
    assert page.eval_on_selector("#deploybtn", "b => b.disabled")
    page.evaluate("B5().plans.find(p => p.chosen).validation[0].passed = true")


def test_f_selected_plan_is_the_same_everywhere_and_reset_clears_state(page):
    fresh(page)
    for i, label in ((1, "Plan B Part 1"), (0, "Plan B Part 2")):
        page.locator("input[name=opmode]").nth(i).check()
        page.wait_for_timeout(250)
        assert f"({label})" in text(page) and f"Showing {label}" in text(page)
        assert label in page.inner_text(".ratc")
    page.click("#deploybtn")
    page.wait_for_timeout(300)
    assert "deployed (simulated)" in text(page) and page.eval_on_selector("#deploybtn", "b => b.disabled")
    page.get_by_role("button", name="Reset", exact=True).click()
    page.wait_for_timeout(300)
    assert page.evaluate("UI.step") == 0 and page.evaluate("UI.operator.length") == 0
    fresh(page)
    assert page.query_selector("#deploybtn") is not None and "Awaiting Operator Approval" in text(page)
    assert not page.errors


def test_playback_controls(page):
    fresh(page, 0)
    page.get_by_label("Next event").click(); page.wait_for_timeout(150)
    assert page.evaluate("UI.step") == 1
    page.get_by_label("Previous event").click(); page.wait_for_timeout(150)
    assert page.evaluate("UI.step") == 0
    page.locator(".pbr").fill("3"); page.wait_for_timeout(150)
    page.locator(".tl3 li", has_text="Adaptation: Bridge 1").first.click(); page.wait_for_timeout(150)         # click-an-event seeks to that event's step
    assert 0 < page.evaluate("UI.step") < 3
    page.get_by_label("Restart").click(); page.wait_for_timeout(150)
    assert page.evaluate("UI.step") == 0
    page.locator(".pbr").fill("3"); page.wait_for_timeout(200)
    assert page.evaluate("UI.step") == 3 and page.eval_on_selector("#deploybtn", "b => b.disabled")
    page.select_option(".pbs", "4"); assert page.evaluate("UI.speed") == 4
    page.select_option(".pbs", "1")
    page.get_by_label("Play", exact=True).click(); page.wait_for_timeout(200)
    assert page.evaluate("UI.playing") is True
    page.get_by_label("Pause", exact=True).click(); page.wait_for_timeout(150)
    assert page.evaluate("UI.playing") is False
    assert not page.evaluate("UI.operator.some(o => o.kind === 'deployed')")     # playback never deploys
    assert not page.errors


@pytest.mark.parametrize("w,h", [(1672, 940), (1536, 664)])
def test_bridge_fits_the_window_without_page_scroll(page, w, h):
    fresh(page)
    page.set_viewport_size({"width": w, "height": h})
    page.wait_for_timeout(400)
    assert page.evaluate("document.documentElement.scrollHeight") <= h + 1
    page.set_viewport_size({"width": 1672, "height": 940})


def test_bridge_map_is_uncluttered_and_has_six_zone_fills(page):
    fresh(page, 4)
    page.wait_for_timeout(600)
    # only the two confirmed closures are drawn as network lines (no schematic network), plus the selected plan's routes
    info = page.evaluate("""() => ({fills: new Set([...document.querySelectorAll('.leaflet-zonepane-pane path')].map(p => p.getAttribute('fill'))).size,
        closed: document.querySelectorAll('.xm').length, hosp: document.querySelectorAll('.bmap .hosp').length,
        grey: [...document.querySelectorAll('.bmap .leaflet-overlay-pane path')].filter(p => p.getAttribute('stroke') === '#45607E').length})""")
    assert info["fills"] == 6 and info["closed"] == 2 and info["grey"] == 0 and info["hosp"] >= 1
    fresh(page, 2)
    page.wait_for_timeout(500)
    assert page.evaluate("document.querySelectorAll('.xm').length") == 1                # Bridge 2 is only a prediction at step 3


def test_stress_chart_shows_base_plus_four_closures(page):
    fresh(page, 4)
    assert page.inner_text(".strc").count("Close R") == 4 and "Base" in page.inner_text(".strc")
    assert page.locator(".strc table.kr tr").count() == 5                               # header + the four reference rows


def test_operator_choice_stays_visible_before_and_after_deployment(page):
    fresh(page, 1)
    assert page.locator("input[name=opmode]").count() == 2 and page.eval_on_selector("input[name=opmode]", "r => r.disabled")   # shown, locked
    fresh(page)
    page.click("#deploybtn")
    page.wait_for_timeout(300)
    assert page.locator("input[name=opmode]").count() == 2 and page.locator("#opnote").count() == 1                          # still shown after deploy
    assert page.eval_on_selector("input[name=opmode]", "r => r.disabled") and "Plan Deployed" in page.inner_text("#deploybtn")
