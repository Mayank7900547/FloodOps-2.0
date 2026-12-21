"""Final audit + ML map upgrade, applied on FloodOps_Dashboard_20_final_timeline.html (every step asserts its anchor).
    python apply_final_audit.py --in FloodOps_Dashboard_20_final_timeline.html --out FloodOps_Dashboard_20_final_audit.html
Changes: ML map reuses the Bridge map foundation (hospitals + names, depot, junction nodes, translucent zones over the bundled/online road basemap,
failure/risk callouts); Reference Demo network statuses use one 0.50 display threshold; "Highest-Risk Remaining Link" and "Elevated Priority Zones";
bridge labels from the shared event labels; live stress-test panel gated on the stress-test event; Low band shown as 30-44; notes panel scrolls."""
import argparse, json, re
ap = argparse.ArgumentParser(); ap.add_argument("--in", dest="inp", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
src = open(a.inp, encoding="utf-8").read()
m = re.search(r'(<script id="data" type="application/json">)(.*?)(</script>)', src, re.S); assert m
D = json.loads(m.group(2)); R = D["ml_reference_demo"]
# --- reference demo data: one display threshold (>= 0.50 = At Risk), consistent percent format; values themselves untouched
net = {r[0]: r for r in R["network"]}
assert net["Bridge 3 Link"][2] == "62.4%" and net["Link A (Z1\u2013Z2)"][2] == "0.6214"
R["network"] = [["Bridge 1 Link", "Bridge", None, "Failed (T+30)", "bad"], ["Bridge 2 Link", "Bridge", "88.6%", "At Risk", "warn"], ["Bridge 3 Link", "Bridge", "62.4%", "At Risk", "warn"],
                ["Link A (Z1\u2013Z2)", "Major Road", "62.14%", "At Risk", "warn"], ["Link B (Z4\u2013Z6)", "Major Road", "43.78%", "Moderate", "mod"], ["Link C (Z3\u2013Z5)", "Arterial", "29.61%", "Low", "ok"]]
D["ml_reference_demo"] = R
src = src[:m.start(2)] + json.dumps(D, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/") + src[m.end(2):]
sc = list(re.finditer(r"<script>(.*?)</script>", src, re.S)); app = sc[-1].group(1)
def rep(old, new, n=1):
    global app; assert app.count(old) == n, (old[:80], app.count(old)); app = app.replace(old, new)
# shared bridge label helper (same labels as Bridge Scenario: EVN)
rep("function mlNextFailure(roads, s) {", 'const bnm = id => { const f = story().failure_links; return id === f.first ? EVN.first : id === f.second ? EVN.second : lname(id); };\nfunction mlNextFailure(roads, s) {')
rep('failed.map(lname).join(", ")', 'failed.map(bnm).join(", ")')
rep('"Next Failure Risk (predicted)", nxt ? lname(nxt.id)', '"Highest-Risk Remaining Link (predicted)", nxt ? bnm(nxt.id)')
rep('"High/Moderate Priority Zones", `${cnt("Critical")}', '"Elevated Priority Zones", `${cnt("Critical")}')
rep('h("b", {}, "Next failure: "), nxt ? `${lname(nxt.id)} at', 'h("b", {}, "Highest-risk remaining link: "), nxt ? `${bnm(nxt.id)} at')
rep('h("td", { title: lname(r.id) }, lname(r.id))', 'h("td", { title: bnm(r.id) }, bnm(r.id))')
rep('"Next Failure Risk", `(${K.next_failure_link}', '"Highest-Risk Remaining Link", `(${K.next_failure_link}')
rep('"High/Moderate Priority Zones", `(${hiMod.map', '"Elevated Priority Zones", `(${hiMod.map')
rep('h("b", {}, "Next Failure: "), KP.next', 'h("b", {}, "Highest-Risk Remaining Link: "), KP.next')
# priority band wording: Low = 30-44 (scores under 30 are also Low)
rep('Low: "< 45" };', 'Low: "30\\u201344" };')
rep('"Calculated index, 0 to 100. Not a trained ML output."', '"Calculated index, 0 to 100 (under 30 is also Low). Not a trained ML output."')
rep('"Calculated index (reference values). Not a trained ML output."', '"Calculated index (reference values; under 30 is also Low). Not a trained ML output."')
# live stress-test panel: gated on the stress-test event of the shared clock (not on the last step)
rep("const ck = B.step_clock;\n", 'const ck = B.step_clock, stIdx = pbEvents().findIndex(e => e.id === "st"), pbiG = (UI.pbStory === UI.story && UI.pb != null) ? UI.pb : syncLastOfStep(UI.step), stOk = stIdx < 0 ? fin : pbiG >= stIdx;\n')
rep('fin && cands.length === 2 ? `${cands[0].label}: stress coverage', 'stOk && cands.length === 2 ? `${cands[0].label}: stress coverage')
rep(': fin ? "No candidate pair to compare in this scenario." : "Runs once the second failure is confirmed (step 4)."', ': stOk ? "No candidate pair to compare in this scenario." : "Runs at the stress-test event (after the two Plan B alternatives are prepared)."')
rep("const pl = cands.length === 2 && fin;", "const pl = cands.length === 2 && stOk;")
rep('!fin ? "Plan stress-testing runs after the second failure is confirmed (last step)."', '!stOk ? "Plan stress-testing runs at the stress-test event; nothing is shown before it has happened."')
# ---- map upgrade: same foundation as the Bridge map
rep("fillOpacity: .85, color: on ? \"#0A55A8\" : \"#4F8FE6\"", "fillOpacity: .40, color: on ? \"#0A55A8\" : \"#4F8FE6\"")
old = 'const dep = L.marker(LL(M.depot), { icon: L.divIcon({ className: "zm", iconSize: [0, 0], html: \'<div class="dep"><b>D</b></div>\' }), keyboard: false, zIndexOffset: 500 }).bindTooltip("Response depot").addTo(ov);'
new = '''for (const n of Object.values(NODE)) if (n.kind === "junction" || n.kind === "chokepoint") L.circleMarker([n.lat, n.lon], { radius: 3, color: "#fff", weight: 1.2, fillColor: "#6F86A3", fillOpacity: 1 }).bindTooltip(n.name).addTo(ov);
    if (ML.data !== "ref") { const ev = pbEvents(), tOf = id => (ev.find(e => e.id === id) || {}).t || "";
      failed.forEach((id, i) => { if (/^bridge/.test(id)) mlCallout(ov, id, "bad", bnm(id) + " FAILED", `(${tOf(id === story().failure_links.first ? "ad1" : "ad3")})`); });
      const nx = mlNextFailure(mlRoadRows(s), s); if (nx && ML.roads && /^bridge/.test(nx.id)) mlCallout(ov, nx.id, "warn", `${bnm(nx.id)} RISK: ${(nx.risk * 100).toFixed(1)}%`, "(predicted, not confirmed)"); }
    GIS.hm = []; for (const [id, n] of Object.entries(NODE)) if (n.kind === "hospital") { const mk = L.marker([n.lat, n.lon], { icon: hospIcon(n.name, null), keyboard: false, zIndexOffset: 300 }).bindTooltip(`Hospital: ${n.name}`).bindPopup(`<b>${n.name}</b><br>Hospital (OpenStreetMap record)`).addTo(ov); GIS.hm.push({ id, n, mk }); }
    GIS.dm = L.marker(LL(M.depot), { icon: depIcon("b"), keyboard: false, zIndexOffset: 500 }).bindTooltip("Marol Fire Brigade \\u2014 Simulated Response Depot").addTo(ov);'''
rep(old, new)
rep("    GIS.hm = []; GIS.dm = null;\n  } };\n}\nfunction mlLegend()", "    placeLabels();\n  } };\n}\nfunction mlLegend()")
rep('GIS.div.querySelectorAll(".zlab"), ...GIS.div.querySelectorAll(".bcall")', 'GIS.div.querySelectorAll(".zlab, .zb, .mlcall"), ...GIS.div.querySelectorAll(".bcall")')
rep("function mlRefCallouts(ov) {\n  const mk = (id, cls, a, b) => { const l = LINK[id]; if (!l) return; const p = LL(l.a), q = LL(l.b);\n    L.marker([(p[0] + q[0]) / 2, (p[1] + q[1]) / 2], { icon: L.divIcon({ className: \"zm\", iconSize: [0, 0], html: `<div class=\"mlcall ${cls}\"><b>${a}</b><span>${b}</span></div>` }), keyboard: false, interactive: false, zIndexOffset: 650 }).addTo(ov); };",
    "function mlCallout(ov, id, cls, a, b) { const l = LINK[id]; if (!l) return; const p = LL(l.a), q = LL(l.b);\n  L.marker([(p[0] + q[0]) / 2, (p[1] + q[1]) / 2], { icon: L.divIcon({ className: \"zm\", iconSize: [0, 0], html: `<div class=\"mlcall ${cls}\"><b>${a}</b><span>${b}</span></div>` }), keyboard: false, interactive: false, zIndexOffset: 650 }).addTo(ov); }\nfunction mlRefCallouts(ov) {\n  const mk = (id, cls, a, b) => mlCallout(ov, id, cls, a, b);")
rep('"Synthetic detour")];', '"Synthetic detour"), h("div", {}, h("i", { class: "ic ic-h" }), "Hospital"), h("div", {}, h("i", { class: "ic ic-d" }), "Response depot")];')

# ---- second pass (visual fixes found when comparing against the Bridge map and the reference)
app_ = app
rep('return id === f.first ? EVN.first : id === f.second ? EVN.second : lname(id); };\nfunction mlNextFailure', 'return id === f.first ? EVN.first : id === f.second ? EVN.second : lname(id).replace(/^./, c => c.toUpperCase()); };\nfunction mlNextFailure')
rep('function mlCallout(ov, id, cls, a, b) { const l = LINK[id]; if (!l) return; const p = LL(l.a), q = LL(l.b);\n  L.marker([(p[0] + q[0]) / 2, (p[1] + q[1]) / 2], { icon: L.divIcon({ className: "zm", iconSize: [0, 0], html: `<div class="mlcall ${cls}"><b>${a}</b><span>${b}</span></div>` })',
    'function mlCallout(ov, id, cls, a, b) { const l = LINK[id]; if (!l) return; const p = LL(l.a), q = LL(l.b), g = allocGeom(), dn = (p[0] + q[0]) / 2 > g.b.n - (g.b.n - g.b.s) * .26;   // links near the top edge get the callout below, so it is never clipped\n  L.marker([(p[0] + q[0]) / 2, (p[1] + q[1]) / 2], { icon: L.divIcon({ className: "zm", iconSize: [0, 0], html: `<div class="mlcall ${cls}${dn ? " dn" : ""}"><b>${a}</b>${b ? `<span>${b}</span>` : ""}</div>` })')
rep('mlCallout(ov, id, "bad", bnm(id) + " FAILED", `(${tOf(id === story().failure_links.first ? "ad1" : "ad3")})`)', 'mlCallout(ov, id, "bad", `${bnm(id)} FAILED ${tOf(id === story().failure_links.first ? "ad1" : "ad3")}`, "")')
rep('`${bnm(nx.id)} RISK: ${(nx.risk * 100).toFixed(1)}%`, "(predicted, not confirmed)"', '`${bnm(nx.id)} RISK ${(nx.risk * 100).toFixed(0)}%`, "predicted"')
rep('"Highest-Risk Remaining Link (predicted)", nxt ? bnm(nxt.id)', '"Highest-Risk Remaining Link", nxt ? bnm(nxt.id) + " (predicted)"')
rep('"All data is synthetic, generated by the simulator. Nothing here is a real incident record."', '"All data is synthetic, generated by the simulator, not real incident records."')
rep('"Resource need is a forecast of generic response units (demand index divided by unit capacity). The ML models do not split ambulances and fire brigades."', '"Resource need is a forecast of generic response units; the models do not split ambulances and fire brigades."')
rep('"People at risk is approximate: census-based zone population estimate (prabhag assignment, medium-low confidence) times ML severity (an assumption, not a headcount)."', '"People at risk is approximate: census-based zone population (prabhag, medium-low confidence) times ML severity, not a headcount."')
rep('"P weights are equal: no calibration data exists. " + (corr ? `Strongest factor overlap: ${MLF.find(f => f[0] === corr.a)[1]} / ${MLF.find(f => f[0] === corr.b)[1]} (r = ${corr.c.toFixed(2)}).` : "")', '"P weights are equal; no calibration data exists. " + (corr ? `Strongest overlap: ${MLF.find(f => f[0] === corr.a)[1]} / ${MLF.find(f => f[0] === corr.b)[1]} (r = ${corr.c.toFixed(2)}).` : "")')
rep('"Stress-tests predict resilience; they are not validation. Outputs never close roads or deploy units."', '"Stress-tests predict resilience, not validation. Outputs never close roads or deploy units."')
rep('${cands.find(p => p.chosen).label} is the plan in force.`', '${fin ? (deployRec() ? cands.find(p => p.chosen).label + " is deployed." : cands.find(p => p.chosen).label + " is recommended by Optimization; awaiting operator approval.") : "Neither alternative is approved or deployed; the active plan stays in force."}`')
# Road risk toggle in the Reference Demo map controls (the same four layers as Live)
rep('onclick: () => { ML.mode = k; render(); } }, l)));\n  const fs =', 'onclick: () => { ML.mode = k; render(); } }, l)), h("button", { type: "button", class: "ro", "aria-pressed": String(ML.roads), title: "Colour roads by predicted flood-block risk", onclick: () => { ML.roads = !ML.roads; render(); } }, "Road risk"));\n  const fs =')

# callouts sit up-and-right of their link (as on the Bridge map) and tell labelAt() to keep zone labels clear of them
rep('custom(ov, o) {\n    GIS.legendEl.replaceChildren(); const CE = allocGeom().cells, risk = id => lfr[id];', 'custom(ov, o) {\n    GIS.legendEl.replaceChildren(); GIS.cobs = []; const CE = allocGeom().cells, risk = id => lfr[id];')
rep('  L.marker([(p[0] + q[0]) / 2, (p[1] + q[1]) / 2], { icon: L.divIcon({ className: "zm", iconSize: [0, 0], html: `<div class="mlcall ${cls}${dn', '  (GIS.cobs = GIS.cobs || []).push([((p[1] + q[1]) / 2) * KX, (p[0] + q[0]) / 2, dn ? -16 : 14]);\n  L.marker([(p[0] + q[0]) / 2, (p[1] + q[1]) / 2], { icon: L.divIcon({ className: "zm", iconSize: [0, 0], html: `<div class="mlcall ${cls}${dn')

rep('`${bnm(id)} FAILED ${tOf(id === story().failure_links.first ? "ad1" : "ad3")}`, ""', '`${bnm(id)} FAILED`, ""')
rep('.toFixed(0)}%`, "predicted");', '.toFixed(0)}%`, "predicted", true);')
rep('function mlCallout(ov, id, cls, a, b) {', 'function mlCallout(ov, id, cls, a, b, below) {')
rep('dn = (p[0] + q[0]) / 2 > g.b.n - (g.b.n - g.b.s) * .26;', 'dn = below || (p[0] + q[0]) / 2 > g.b.n - (g.b.n - g.b.s) * .26;')
src = src[:sc[-1].start(1)] + app + src[sc[-1].end(1):]
css = """
/* final audit: notes panel scrolls instead of clipping; locality line on zone labels */
.mlkn .knl{overflow-y:auto;overflow-x:hidden;min-height:0;max-height:100%;padding-right:3px}
.mlkn .pad{display:flex;flex-direction:column;min-height:0}
.mlcall.dn{transform:translate(8px,35%)}
.mlcall.warn{border:1.5px solid #E3A21A}.mlcall.bad{border:1.5px solid #D43F3A}
"""
assert ".mlcall{position:absolute;transform:translate(-50%,-125%)" in src
src = src.replace(".mlcall{position:absolute;transform:translate(-50%,-125%)", ".mlcall{position:absolute;transform:translate(8px,-130%)")
st = list(re.finditer(r"<style>(.*?)</style>", src, re.S)); b = st[1]; assert "final audit: notes panel" not in b.group(1)
src = src[:b.end(1)] + css + src[b.end(1):]
open(a.out, "w", encoding="utf-8").write(src); print("written", a.out)
