"""Build the final single-file FloodOps dashboard from the Bridge-1-first dashboard HTML.

Steps (each asserts its anchor, so a changed base file fails loudly instead of producing a silently wrong page):
  1. embed the prabhag-based population layer (people at risk / reached recomputed from zone severity and served-zone sets);
  2. embed the separate Approved Reference Demo dataset under its own key (D.ml_reference_demo);
  3. patch the app script: priority bands, canonical event clocks, unmet-critical-demand alert, two-mode ML tab;
  4. append the ML mode CSS.
Usage: python build_final_dashboard.py --base FloodOps_Dashboard_20_bridge1_first.html --out FloodOps_Dashboard_final.html
"""
import argparse, json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import population_layer as PL
ap = argparse.ArgumentParser(); ap.add_argument("--base", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
rd = lambda n: open(os.path.join(HERE, n), encoding="utf-8").read()
src = open(a.base, encoding="utf-8").read()

# 1+2: data blob
m = re.search(r'(<script id="data" type="application/json">)(.*?)(</script>)', src, re.S); assert m, "data script not found"
D = json.loads(m.group(2))
assert all(st["failure_links"] == {"first": "bridge_1", "second": "bridge_2"} for st in D["stories"].values()), "base must be the Bridge-1-first build"
est, rev = PL.load(os.path.join(HERE, "zone_population_estimates.json"), os.path.join(HERE, "prabhag_assignment_review.csv"))
PL.apply(D, est, rev)
ref = json.loads(rd("ml_reference_demo.json")); z = ref["zones"]
assert sum(x["amb"] for x in z) == 48 and sum(x["fire"] for x in z) == 30 and sum(x["people"] for x in z) == ref["expected_totals"]["people"]
D["ml_reference_demo"] = ref
D["notes"] = [n for n in D["notes"]]
blob = json.dumps(D, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
src = src[:m.start(2)] + blob + src[m.end(2):]

# 3: app script
sc = list(re.finditer(r"<script>(.*?)</script>", src, re.S)); app = sc[-1].group(1); assert "function renderML" in app
def sub(old, new, n=1):
    global app
    assert app.count(old) == n, (app.count(old), old[:90]); app = app.replace(old, new)
sub('const PCAT = [[75, "Critical", "#D43F3A"], [55, "High", "#E4802A"], [35, "Moderate", "#E3A21A"], [-1, "Low", "#3E9B7A"]];',
    'const PCAT = [[85, "Critical", "#D43F3A"], [70, "High", "#E4802A"], [45, "Moderate", "#E3A21A"], [-1, "Low", "#3E9B7A"]];   // bands: Critical >= 85, High 70-84, Moderate 45-69, Low < 45 (30-44 in the approved reference)')
sub('${c[0] < 0 ? "< 35" : "\\u2265 " + c[0]}', '${PBAND[c[1]]}')
sub('hiMod = m.rows.filter(r => r.P >= 35).length', 'hiMod = m.rows.filter(r => r.P >= 45).length')
sub('"People at risk = population x ML severity (assumption). ETA: routing engine, not ML."', '"People at risk = prabhag zone population x ML severity (assumption). ETA: routing engine, not ML."')
sub('"People at risk is approximate: ward population split by a density index, times ML severity (an assumption, not a headcount)."', '"People at risk is approximate: census-based zone population estimate (prabhag assignment, medium-low confidence) times ML severity (an assumption, not a headcount)."')
sub('"People figures are an approximation: ward population split by density index, times ML severity (an assumption, not a measured exposure)."', '"People figures are an approximation: census-based zone population (prabhag estimate) times ML severity (an assumption, not a measured exposure)."')
sub('People Reached = approximate people in served zones (ward population split by density index, times ML severity: an assumption, not measured exposure).', 'People Reached = approximate people in served zones (census-based prabhag zone population, times ML severity: an assumption, not measured exposure).')
# canonical event clocks: KPI cards and validation entries read the timeline entry of the event itself
sub('c1 ? `Confirmed (${clockOf(1)})`', 'c1 ? `Confirmed (${evClock("Adaptation", 1)})`')
sub('c2 ? `Confirmed (${clockOf(3)})` : UI.step >= 2 ? `Predicted (${clockOf(2)}), ML`', 'c2 ? `Confirmed (${evClock("Adaptation", 3)})` : UI.step >= 2 ? `Predicted (${evClock("ML", 2)}), ML`')
sub('add(clockOf(f), "Validation", "Checks the exact selected plan"', 'add(evClock("Validation", f), "Validation", "Checks the exact selected plan"')
sub('add(clockOf(f), "Operator", "Decision pending: approve or override"', 'add(evClock("Implementation", f), "Operator", "Decision pending: approve or override"')
assert app.count('add(clockOf(4), "Validation"') == 2; app = app.replace('add(clockOf(4), "Validation"', 'add(evClock("Validation", 4), "Validation"')
assert app.count('add(dep.sim || clockOf(4), "Operator"') == 2; app = app.replace('add(dep.sim || clockOf(4), "Operator"', 'add(dep.sim || evClock("Implementation", 4), "Operator"')
assert app.count('add(clockOf(4), "Operator"') == 2; app = app.replace('add(clockOf(4), "Operator"', 'add(evClock("Implementation", 4), "Operator"')
# next-failure KPI: explicit eligibility and tie-break (see mlNextFailure)
sub('const nxt = roads.filter(r => !r.failed && r.risk != null).sort((a, b) => b.risk - a.risk)[0];', 'const nxt = mlNextFailure(roads, s);')
sub('nxt ? lname(nxt.id) : "road forecast arrives at step 3"', 'nxt ? lname(nxt.id) : roads.some(r => r.risk != null) ? "no unfailed link at or above the risk threshold" : "road forecast arrives at step 3"')
# live timeline: shared reference-style component; stress-test event takes its step and time from the canonical event list (as the Bridge tab does)
i0 = app.index("function renderML() {"); k0 = app.index('  const tl = mlPanel("Prediction Timeline & Engine Events", "mltl", h("table", { class: "mlt" }', i0)
k1 = app.index('"Pending")))))));\n', k0) + len('"Pending")))))));\n')
app = app[:k0] + '  const lastDone = evs.reduce((q, e, i) => e.done ? i : q, -1), whoLbl = { Calc: "Calculation", Stress: "ML" };\n  const tl = mlPanel("Prediction Timeline & Engine Events", "mltl", mlTimelineList(evs.map((e, i) => ({ t: e.t, who: whoLbl[e.who] || e.who, txt: e.op, tip: e.tip, done: e.done, cur: i === lastDone, word: e.who === "Adaptation" ? "Confirmed" : "Completed" }))));\n' + app[k1:]
sub('[3, ck[3], B.plans.length ? "Plan B Part 1 and 2 stress-tested" : "Prepared plan activated; no stress data", "Stress"]];\n  return E.map(([i, t, op, who]) => ({ i, t, op, who, done: step >= i }));',
    '(() => { const q = B.plans.length ? pbEvents().find(e => e.id === "st") : null; return q ? [q.step, q.t, "Plan B Part 1 and 2 stress-tested", "Stress"] : [3, ck[3], "Prepared plan activated; no stress data", "Stress"]; })()];\n  E.sort((x, y) => x[1] < y[1] ? -1 : x[1] > y[1] ? 1 : 0);\n  return E.map(([i, t, op, who]) => ({ i, t, op, who, done: step >= i }));')
sub('const evs = mlEvents(s, m, B);', 'const evs = mlEventRows();')
# reference palette (red / yellow / green hazard scale) for both modes, smoothed zone outlines, thinner roads
sub('const HZ_FILL = { SAFE: "#EAF4FD", LOW: "#C6E0F6", MODERATE: "#8DC0EC", HIGH: "#4F93DA", CRITICAL: "#2A55B5" };', 'const HZ_FILL = { SAFE: "#E4F2D8", LOW: "#CDE9B9", MODERATE: "#FBEDB0", HIGH: "#F8C7B0", CRITICAL: "#F2A1A1" };')
sub('for (const z of zones) { const on = ML.sel === z.id; L.polygon(CE[z.id], { pane: "zonepane", fillColor: z.fill, fillOpacity: z.fillOpacity, color: on ? "#0A55A8" : "#2D86E8", weight: on ? 4 : 2, dashArray: on ? null : "6 5" })',
    'for (const z of zones) { const on = ML.sel === z.id; L.polygon(smoothRing(CE[z.id]), { pane: "zonepane", fillColor: z.fill, fillOpacity: .85, color: on ? "#0A55A8" : "#4F8FE6", weight: on ? 3 : 1.6, dashArray: on ? null : "5 4" })')
sub('weight: isF ? 4 : 3, dashArray: isF', 'weight: isF ? 4 : 2, dashArray: isF')
# ML tab: two modes
sub("\nfunction renderML() {", "\nfunction renderMLLive() {")
sub('h("div", { class: "mlstep" }, h("button", { class: "ibtn", type: "button", "aria-label": "Previous step"', 'mlModeSwitch(), h("div", { class: "mlstep" }, h("button", { class: "ibtn", type: "button", "aria-label": "Previous step"')
n = app.count('return [h("div", { class: "mlwrap" }, head, kpi,'); assert n == 1, n
app = app.replace('return [h("div", { class: "mlwrap" }, head, kpi,', 'return [h("div", { class: "mlwrap" }, head, unmetAlert(), kpi,')
sub('brTitle(), brKpis(ctx, rows),', 'brTitle(), unmetAlert(), brKpis(ctx, rows),')
# map: reference mode
sub('fresh = newlyFailed(s);\n  const zones', 'fresh = ML.data === "ref" ? [] : newlyFailed(s);\n  const zones')
sub('const fill = ML.mode === "hazard" ? HZ_FILL[r.hz] || "#EEF3F8" : ML.mode === "priority" ? PR_FILL[r.cat] : rsFill(r.units);', 'const fill = ML.mode === "hazard" ? HZ_FILL[r.hz] || "#EEF3F8" : ML.mode === "priority" ? PR_FILL[r.cat] : r.ref ? refRsFill(r) : rsFill(r.units);')
sub('${r.units} units needed` };', '${r.ref ? r.amb + " ambulances, " + r.fire + " fire brigades (estimated, illustrative)" : r.units + " units needed"}` };')
sub('${ML.mode === "resource" ? `<span>U: ${r.units}</span>` : ""}', '${ML.mode === "resource" ? (r.ref ? `<span>A ${r.amb} / F ${r.fire}</span>` : `<span>U: ${r.units}</span>`) : ""}')
sub("    const dep = L.marker(LL(M.depot), { icon: L.divIcon({ className: \"zm\", iconSize: [0, 0], html: '<div class=\"dep\"><b>D</b></div>' })", "    if (ML.data === \"ref\") mlRefCallouts(ov);\n    const dep = L.marker(LL(M.depot), { icon: L.divIcon({ className: \"zm\", iconSize: [0, 0], html: '<div class=\"dep\"><b>D</b></div>' })")
sub("function mlLegend() {", "function mlLegend() {\n  if (ML.data === \"ref\") return mlRefLegend();")
sub("function render() {\n  if (UI.tab", rd("ml_modes.js") + "\nfunction render() {\n  if (UI.tab")
# shared scenario state: one playback position for every tab, optional server-held scenario
sub('function go(i) { UI.step = Math.max(0, Math.min(snaps().length - 1, i)); render(); }', 'function go(i) { UI.step = Math.max(0, Math.min(snaps().length - 1, i)); UI.pbStory = UI.story; UI.pb = syncLastOfStep(UI.step); render(); }   // the playback position moves with the step, so every tab shows the same point')
sub('  afterRender();\n}\ndocument.getElementById("notes")', '  afterRender();\n  syncPush();\n}\ndocument.getElementById("notes")')
sub("function render() {\n  if (UI.tab", rd("scenario_sync.js") + "\nfunction render() {\n  if (UI.tab")
app = app.rstrip() + "\nsyncBoot();\n"
# 4: css + splice
styles = list(re.finditer(r"<style>(.*?)</style>", src, re.S)); assert len(styles) >= 2
css = styles[1].group(1) + "\n" + rd("ml_modes.css")
s = src; k = sc[-1]
s = s[:k.start(1)] + app + s[k.end(1):]
styles = list(re.finditer(r"<style>(.*?)</style>", s, re.S)); b = styles[1]
s = s[:b.start(1)] + css + s[b.end(1):]
open(a.out, "w", encoding="utf-8").write(s); print("written", a.out, len(s), "bytes")
