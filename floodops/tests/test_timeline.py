"""ML Predictions > Prediction Timeline & Engine Events: chronology and completeness (both modes). FLOODOPS_FINAL_HTML = built page."""
import json, os, re, time
from pathlib import Path
import pytest
FINAL = os.environ.get("FLOODOPS_FINAL_HTML")
pytestmark = pytest.mark.skipif(not FINAL or not os.path.exists(FINAL or ""), reason="set FLOODOPS_FINAL_HTML")
DASH = Path(__file__).resolve().parents[1] / "dashboard"
tn = lambda t: int(re.match(r"T\+(\d+)", t).group(1))

def test_reference_timeline_is_complete_ordered_and_distinguishes_roles():
    D = json.loads(re.findall(r'<script id="data" type="application/json">(.*?)</script>', open(FINAL, encoding="utf-8").read(), re.S)[-1])
    R = D["ml_reference_demo"]; assert R == json.load(open(DASH / "ml_reference_demo.json", encoding="utf-8"))
    tl = R["timeline"]; assert len(tl) == 27 and [tn(r[0]) for r in tl] == sorted(tn(r[0]) for r in tl)
    stamps = {r[0] for r in tl}; assert stamps == {"T+00", "T+05", "T+08", "T+10", "T+15", "T+17", "T+30", "T+35", "T+40", "T+40\u201342", "T+42", "T+90", "T+95", "T+100", "T+155", "T+158", "T+160", "T+161", "T+162"}   # nothing invented
    idx = lambda t, eng, frag: next(i for i, r in enumerate(tl) if r[0] == t and r[1] == eng and frag in r[2])
    # after each confirmed failure: confirm -> publish -> ML reassess -> routing -> optimization
    for t, nxt in (("T+30", "Reassess Plan A"), ("T+155", "Recheck")):
        assert idx(t, "Adaptation", "Confirm") < idx(t, "Adaptation", "Publish") < idx(t, "ML", "Reassess") < idx(t, "Routing", "Recalculate")
    assert idx("T+30", "Routing", "Recalculate") < idx("T+35", "Optimization", "Reassess Plan A") < idx("T+35", "Optimization", "Generate Adapted")
    assert idx("T+35", "Optimization", "Generate Adapted") < idx("T+40", "Validation", "Adapted") < idx("T+40\u201342", "Operator", "Approve") < idx("T+42", "Implementation", "Deploy")
    assert idx("T+155", "Routing", "Recalculate") < idx("T+158", "Optimization", "Recheck") < idx("T+158", "Optimization", "Recommend") < idx("T+160", "Validation", "exact") < idx("T+161", "Operator", "Approve") < idx("T+162", "Implementation", "Deploy")
    assert idx("T+10", "Operator", "Approve") < idx("T+17", "Implementation", "Deploy")
    assert idx("T+30", "Adaptation", "Bridge 1") < idx("T+90", "ML", "Bridge 2") < idx("T+155", "Adaptation", "Bridge 2")             # Bridge 1 confirmed first; Bridge 2 predicted, then confirmed
    assert not any(r[1] == "ML" and "Confirm" in r[2] for r in tl) and not any(r[1] != "Adaptation" and r[2].startswith("Confirm") for r in tl)   # ML predicts, Adaptation confirms
    assert [r[1] for r in tl if "Deploy" in r[2]] == ["Implementation"] * 3 and all(r[1] == "Operator" for r in tl if r[2].startswith("Approve"))

pw = pytest.importorskip("playwright.sync_api")
@pytest.fixture(scope="module")
def page():
    with pw.sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1672, "height": 941}); pg.errs = []
        pg.on("pageerror", lambda e: pg.errs.append(str(e)))
        pg.goto("file://" + os.path.abspath(FINAL)); time.sleep(1.5); yield pg; b.close()
def go(pg, js): pg.evaluate(js); time.sleep(.5)
def rows(pg): return pg.evaluate("[...document.querySelectorAll('.mltlv li')].map(l=>({t:l.children[1].textContent,tx:l.children[2].textContent,done:l.classList.contains('tl-done'),cur:l.classList.contains('tl-cur'),pill:l.children[3].textContent}))")

def test_reference_checkpoint_t100_completed_through_t100_pending_after(page):
    go(page, "UI.tab='ml';ML.data='ref';render()"); r = rows(page)
    assert len(r) == 27
    for x in r: assert x["done"] == (int(re.match(r"T\+(\d+)", x["t"]).group(1)) <= 100), x
    assert sum(x["done"] for x in r) == 18 and [x["t"] for x in r if x["cur"]] == ["T+100"]
    assert all(x["pill"] == "Pending" for x in r if not x["done"])
    assert page.evaluate("(()=>{const u=document.querySelector('.mltlv');return u.scrollHeight>u.clientHeight && !!u.closest('.mltl')})()")      # scrolls inside the approved panel
    assert page.evaluate("(()=>{const c=document.querySelector('.tl-cur'),u=document.querySelector('.mltlv'),a=c.getBoundingClientRect(),b=u.getBoundingClientRect();return a.top>=b.top&&a.bottom<=b.bottom})()")   # opens on the current row
    go(page, "ML.data='live';render()")

def test_live_timeline_derived_transitions_follow_their_event(page):
    go(page, "UI.tab='ml';ML.data='live';UI.story='prepared';UI.pbStory='prepared';UI.pb=-1;render();pbGo(-1)")   # as left by the Bridge tab (pbInit)
    prev = None
    for p in range(-1, 17):
        go(page, f"pbGo({p})"); r = rows(page); flags = [x["done"] for x in r]
        assert flags == sorted(flags, reverse=True), (p, "completed rows must be a prefix")   # nothing future shows Completed
        if prev is not None: assert sum(flags) >= prev
        prev = sum(flags)
    r = rows(page); n = len(r); assert n >= 25
    txt = [x["tx"] for x in r]; I = lambda frag, start=0: next(i for i in range(start, n) if frag in txt[i])
    a = I("Confirm Bridge 1 failure"); assert "Publish closure" in txt[a + 1] and "Reassess priorities" in txt[a + 2] and "Recalculate accessibility" in txt[a + 3]
    b = I("Generate Adapted Plan A"); assert a < I("Reassess Plan A on new network") < b < I("Check Adapted Plan A") < I("Operator: Approve Adapted Plan A") < I("Implementation: Deploy Adapted Plan A")
    assert I("Road risk forecast") < I("Confirm Bridge 2 failure") and I("Confirm Bridge 2 failure") < I("Recheck Part 1 & 2") < I("Check the exact selected plan") < I("Operator: Approve or override") < I("Implementation: Deploy selected plan")
    # stepping: right after Bridge 1 is confirmed its three transitions are done and the Adapted Plan A generation is not
    k = page.evaluate("pbIdx('ad1')"); go(page, f"pbGo({k})"); r = rows(page); t = [x["tx"] for x in r]
    assert all(r[i]["done"] for i in range(t.index(next(x for x in t if "Confirm Bridge 1" in x)), t.index(next(x for x in t if "Recalculate" in x)) + 1))
    assert not r[t.index(next(x for x in t if "Generate Adapted Plan A" in x))]["done"]
    # Bridge 2 is a forecast until Adaptation confirms it
    k = page.evaluate("pbIdx('ml2')"); go(page, f"pbGo({k})"); r = rows(page)
    assert next(x for x in r if "Road risk forecast" in x["tx"])["done"] and not next(x for x in r if "Confirm Bridge 2" in x["tx"])["done"]
    assert page.evaluate("snap().state.confirmed.failed_links") == ["bridge_1"]
    go(page, f"pbGo({page.evaluate('pbN()-1')})")
    assert page.errs == [], page.errs
