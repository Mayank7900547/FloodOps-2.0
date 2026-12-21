"""ML Predictions logic / data / panel-binding pass (on top of the Prepared Plan B event ledger).

What it changes (every edit asserts a unique anchor; nothing else in the file is touched):
  Live Engine
    * Network Failure Risk: confirmed-failed links leave the ranked list (shown as confirmed history, "-" risk); the model's own forecast
      records are not altered. Saturated scores are shown as "> 99.99%" (the store rounds to 4 decimals) instead of "100.00%", ties are ordered
      by the zone's simulated water level (drainage simulator, shown in its own column), and the footnote states why the scores saturate and why
      a re-run would return the same numbers (confirmed closures are not an input of the link model).
    * Highest-Risk KPI / Key Predictions use the same honest score text.
    * Zone table: full short names (no "Andheri Su..." truncation); header names follow the reference panel.
    * Plan Stress-Test: retitled "Evaluation" (its source is the optimizer-side robustness evaluation, not an ML inference); timeline row is
      attributed to "Stress test", not "ML"; legend on top, tinted Part headers (reference look); the footnote no longer overlaps the table.
    * Model Information / Key Notes say what the link model can and cannot do.
  Approved Reference Demo
    * Play / Pause / Reset on the reference's OWN T+ clock (ML.rj). It never reads or writes UI.pb, never touches Live state, and the end
      state is the unchanged approved T+100 checkpoint (it is also the default state).
    * Events gate what the reference timeline can actually justify: Bridge 1 failure from T+30, road-risk table and Bridge 2 callout from T+90,
      stress-test from T+100. Zone values are the fixed checkpoint scores at every position (stated in Model Information).
    * Network table statuses/number format follow the reference screenshot (Monitor / High / Moderate / Low, 0.6214 style).
Usage: python apply_ml_logic.py --in <html> --out <html>"""
import argparse, re
ap = argparse.ArgumentParser(); ap.add_argument("--in", dest="i", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
s = open(a.i, encoding="utf-8").read()
N = 0
def sub1(old, new, label):
    global s, N
    assert s.count(old) == 1, f"anchor not unique/found: {label} ({s.count(old)})"
    s = s.replace(old, new); N += 1
def between(start, end, new, label):
    """replace the text from `start` through `end` (inclusive); both must be unique and in order"""
    global s, N
    assert s.count(start) == 1, f"start anchor: {label} ({s.count(start)})"
    i = s.index(start); j = s.index(end, i); assert s.count(end) >= 1 and j > i, f"end anchor: {label}"
    s = s[:i] + new + s[j + len(end):]; N += 1

# ------------------------------------------------------------------------------------------------ helpers
sub1('const hh = (mm) => mm;',
     '''const hh = (mm) => mm;
/* Link-risk scores are stored rounded to 4 decimals, so a stored 1.0 means "above 99.995%": say that instead of "100.00%". */
const riskTxt = r => r == null ? "\\u2013" : r >= 0.99995 ? "> 99.99%" : (r * 100).toFixed(2) + "%";
const riskTxtShort = r => r == null ? "n/a" : r >= 0.9995 ? "> 99.9%" : (r * 100).toFixed(1) + "%";''', "risk text helpers")

# ------------------------------------------------------------------------------------------------ Live: KPI + Key Predictions text
sub1('tile("pin", "--orange", nxt ? (nxt.risk * 100).toFixed(1) + "%" : "n/a",', 'tile("pin", "--orange", nxt ? riskTxtShort(nxt.risk) : "n/a",', "kpi risk text")
sub1('${bnm(nxt.id)} at ${(nxt.risk * 100).toFixed(1)}% predicted flood-block risk.', '${bnm(nxt.id)} at ${riskTxtShort(nxt.risk)} predicted flood-block risk.', "key prediction risk text")

# ------------------------------------------------------------------------------------------------ Live: zone table
sub1(r'["Zone", "Area / Locality", "People at risk", "Hazard (H)", "Demand", "Units", "ETA (min)", "Rank H\u2192P", "Priority (P)"]',
     r'["Zone", "Area / Locality", "People (Est.)", "Hazard (H)", "Demand", "Units", "Response (min)", "Rank H\u2192P", "Priority (P)"]', "zone headers")
sub1('h("td", {}, h("span", { class: "chip zid" }, r.idx)), h("td", {}, r.name), h("td", { class: "c nums" }, num0(r.o.people_at_risk)),',
     'h("td", {}, h("span", { class: "chip zid" }, r.idx)), h("td", { title: r.name }, r.short), h("td", { class: "c nums" }, num0(r.o.people_at_risk)),', "zone name cell")

# ------------------------------------------------------------------------------------------------ Live: Network Failure Risk panel
NR_NEW = r'''  const lnkL = ((s.ml.link_risk || {}).links) || [], zOf = id => (lnkL.find(l => l.link_id === id) || {}).zone_id, zIx = Object.fromEntries(m.rows.map(r => [r.id, r.idx]));
  const lvlOf = id => { const z = zOf(id); return dd && dd.zones[z] ? dd.zones[z].level : null; };
  const nrTop = Math.max(0, ...roads.filter(r => !r.failed && r.risk != null).map(r => r.risk)), nrPrep = new Set(((resp(s).prepared) || []).filter(p => p.decision === "prepared").map(p => p.trigger_link)), inBand = r => r.risk != null && r.risk >= nrTop - .005;
  const nrLive = roads.filter(r => !r.failed).sort((a, b) => (inBand(b) - inBand(a)) || (inBand(a) && inBand(b) ? ((b.type === "Bridge") - (a.type === "Bridge")) || (nrPrep.has(b.id) - nrPrep.has(a.id)) || ((lvlOf(b.id) || 0) - (lvlOf(a.id) || 0)) : 0) || ((b.risk || 0) - (a.risk || 0)) || (a.id < b.id ? -1 : 1)), nrGone = roads.filter(r => r.failed);
  const failT = id => { const f = story().failure_links, ev = id === f.first ? "ad1" : id === f.second ? "ad3" : ""; return CANON() && ev ? pbTime(ev) : ""; };
  const nrSat = nrLive.length > 0 && nrLive.every(r => r.risk != null && r.risk >= .99), lv = nrLive.map(r => lvlOf(r.id)).filter(x => x != null), thrM = s.ml.link_risk ? s.ml.link_risk.threshold_m : D.ml_metrics.link_risk.threshold_m;
  const nr = mlPanel("Network Failure Risk Prediction", "mlnr", s.ml.link_risk ? h("table", { class: "nrt" }, h("tr", {}, h("th", {}, "Network link"), h("th", {}, "Type"), h("th", { class: "c", title: "Simulated water level of the link's zone, in metres (drainage simulator, not ML)" }, "Water m"), h("th", { class: "c" }, "Pred. risk"), h("th", { class: "c" }, "Status")),
    [...nrGone, ...nrLive].slice(0, 5).map(r => r.failed
      ? h("tr", { class: "nrgone" }, h("td", { title: bnm(r.id) }, bnm(r.id)), h("td", { title: r.type }, r.type.replace(" (synthetic)", "")), h("td", { class: "c nums" }, "\u2013"),
        h("td", { class: "c nums", title: `The forecast issued ${s._risk ? s._risk.time : "earlier"} listed this link at ${riskTxt(r.risk)} although it had already failed. Kept as history, not ranked.` }, "\u2013"),
        h("td", { class: "c" }, h("span", { class: "chip bad" }, "Failed" + (failT(r.id) ? ` (${failT(r.id)})` : ""))))
      : h("tr", {}, h("td", { title: bnm(r.id) }, bnm(r.id)), h("td", { title: r.type }, r.type.replace(" (synthetic)", "")),
        h("td", { class: "c nums", title: `Zone ${zIx[zOf(r.id)] || ""}: simulated water level (drainage simulator, not an ML output)` }, lvlOf(r.id) == null ? "\u2013" : lvlOf(r.id).toFixed(2)),
        h("td", { class: "c nums", title: `Stored model score ${r.risk}` }, riskTxt(r.risk)),
        h("td", { class: "c" }, h("span", { class: "chip " + riskCls(r.risk, thr) }, riskLbl(r.risk, thr)))))) : h("p", { class: "sub pend" }, "No road-risk forecast issued yet. The scenario data records the first link-risk forecast at the ML warning event, after the first confirmed failure."),
    h("p", { class: "fn", title: (s._risk ? `Forecast issued ${s._risk.time} with ${s._risk.failedAtForecast.length} failure(s) confirmed. ${s._risk.stale ? "It was not re-run after the later failure; confirmed closures are not an input of the link model (its inputs are forecast rainfall, drainage works and zone drain, elevation and density), so a re-run would return the same scores. " : ""}` : "") + (nrSat && lv.length ? `Saturated: the simulator puts every zone at ${Math.min(...lv).toFixed(2)}\u2013${Math.max(...lv).toFixed(2)} m against the ${thrM} m blocking level, so the classifier is certain. The score is one value per zone, shared by its links. ` : "") + "Ties are ordered by rule (bridges, then prepared triggers), then by zone water level from the drainage simulator. Flood-block risk by the simulator's rule, not structural failure. Failed links are confirmed history and are not ranked." },
      (s._risk ? `Issued ${s._risk.time}${s._risk.stale ? "; stale, not re-run after the later failure (closures are not a model input)" : ""}. ` : "") + (nrSat && lv.length ? `Saturated: zones at ${Math.min(...lv).toFixed(1)}\u2013${Math.max(...lv).toFixed(1)} m vs the ${thrM} m blocking level. ` : "") + `Failed links are history, not ranked. Hover for detail.`));
'''
between('  const nr = mlPanel("Network Failure Risk Prediction", "mlnr", s.ml.link_risk ? h("table"',
        "A model score, not a calibrated probability.`));\n", NR_NEW, "live risk panel")

# ------------------------------------------------------------------------------------------------ Live: stress-test panel (source is the robustness evaluation, not ML)
ST_NEW = r'''  const stassumed = pl ? ((cands[0].assumed_failed || []).map(bnm).join(" + ") || "the confirmed failure set") : "";
  const stress = mlPanel("Plan Stress-Test Evaluation", "mlstp", pl ? h("div", { class: "mlst" }, h("div", { class: "mlsb" }, h("div", { class: "lg" }, h("i", { style: "background:#13B8A6" }), "Plan B \u2013 Part 1", h("i", { style: "background:#9A86E8" }), "Plan B \u2013 Part 2"), bars),
    h("table", { class: "mst" }, h("tr", {}, h("th", {}, "Metric"), h("th", { class: "c p1h" }, "Part 1"), h("th", { class: "c p2h" }, "Part 2")), stressRows.map(([l, f]) => h("tr", {}, h("td", {}, l), cands.map(p => h("td", { class: "c nums" }, f(p)))))))
    : h("p", { class: "sub pend" }, !stOk ? "Plan stress-testing runs at the stress-test event; nothing is shown before it has happened." : "No Plan B Part 1 / Part 2 pair in this scenario: a prepared plan was activated, and the data holds no stress-test metrics for it. Choose the Combined drainage works or Part 2 case scenario to compare them."),
    h("p", { class: "fn", title: pl ? `Run at ${pbTime("st")} on the plans prepared for ${stassumed} (state revision ${cands[0].rev}); people reached = people at risk in the zones each plan serves.` : "" },
      "Demand still served when one extra road closes (fixed plan, no re-routing). A robustness evaluation recorded on the optimizer's candidates, not an ML inference and not validation. " + (pl ? `${cands[0].n_closures} closures, run ${pbTime("st")}, plans for ${stassumed}.${cands[0].from_final ? "" : " Risk-weighted and response time: n/a until the final plan check."}` : "Plan A and Adapted Plan A carry no stress metrics in the data.")));
'''
between('  const stress = mlPanel("Plan Stress-Test Prediction", "mlstp", pl',
        'Plan A and Adapted Plan A carry no stress metrics in the data.")));\n', ST_NEW, "live stress panel")
sub1('push({ t: e.t, who: e.eng === "Stress test" ? "ML" : e.eng, op: short(e),', 'push({ t: e.t, who: e.eng === "Stress test" ? "Stress test" : e.eng, op: short(e),', "timeline attribution")

sub1('`${bnm(nx.id)} RISK ${(nx.risk * 100).toFixed(0)}%`', '`${bnm(nx.id)} RISK ${riskTxtShort(nx.risk)}`', "callout text A")
sub1('tag: `RISK ${(nx.risk * 100).toFixed(0)}% predicted`', 'tag: `RISK ${riskTxtShort(nx.risk)} predicted`', "callout text B")
sub1('const pctOf = t => { const m = /at (\\d+\\.\\d)%/.exec(t); return m ? m[1] + "%" : ""; };', 'const pctOf = t => { const m = /at (\\d+\\.\\d)%/.exec(t); return m ? (+m[1] >= 99.95 ? "> 99.9%" : m[1] + "%") : ""; };', "timeline pct")
# ------------------------------------------------------------------------------------------------ Live: Model Information / Key Notes
sub1('link risk is not re-inferred after a closure.")', 'link risk is not re-inferred after a closure: the link model has no input for confirmed closures, so a re-run would return the same scores.")', "model info updates")
sub1('h("li", {}, "Stress-tests predict resilience, not validation. Outputs never close roads or deploy units.")));',
     'h("li", {}, "The stress-test is a fixed-plan robustness evaluation recorded on the optimizer\'s candidates (not an ML model); it measures resilience, not validation. ML outputs never close roads or deploy units.")));', "key notes")

# ------------------------------------------------------------------------------------------------ CSS (ML panels only)
sub1('.mlstep .hstep:not(.mlev) em{display:none}',
     '''.mlstep .hstep:not(.mlev) em{display:none}
.mst th.p1h{background:#DDF5F1;color:#0B6B60}.mst th.p2h{background:#ECE7FC;color:#46309E}
.mlsb .lg{margin-bottom:2px}
.mlwrap:not(.refm) .mst td,.mlwrap:not(.refm) .mst th{padding-top:1px;padding-bottom:1px;line-height:1.1;font-size:10px}
.nrt td.c,.nrt th.c{padding-left:3px;padding-right:3px}.nrt td:first-child{max-width:92px}.nrt tr.nrgone td{background:#FFF6F5}
.mlwrap:not(.refm) .zt2 td:nth-child(2){max-width:104px}
.chip.mod{background:#FFF3C4;border-color:#E3C14F;color:#7A5A00}''', "css")

# ------------------------------------------------------------------------------------------------ Reference Demo: data (statuses and number format as in the reference screenshot)
sub1('["Bridge 3 Link","Bridge","62.4%","At Risk","warn"],["Link A (Z1–Z2)","Major Road","62.14%","At Risk","warn"],["Link B (Z4–Z6)","Major Road","43.78%","Moderate","mod"],["Link C (Z3–Z5)","Arterial","29.61%","Low","ok"]',
     '["Bridge 3 Link","Bridge","62.4%","Monitor","info"],["Link A (Z1–Z2)","Major Road","0.6214","High","bad"],["Link B (Z4–Z6)","Major Road","0.4378","Moderate","mod"],["Link C (Z3–Z5)","Arterial","0.2961","Low","ok"]', "reference network data")

# ------------------------------------------------------------------------------------------------ Reference Demo: its own playback clock
sub1('function renderMLRef() {', r'''/* Reference Demo playback: its OWN clock (ML.rj = index into the reference timeline up to the checkpoint). It never reads or writes UI.pb,
   the scenario snapshots or any Live state. ML.rj == null means "the full approved checkpoint" (the default view). */
const mlRefN = () => { const R = REFD(), c = parseInt(R.checkpoint.slice(2), 10); return R.timeline.filter(x => parseInt(x[0].slice(2), 10) <= c).length; };
let mlRefTimer = null;
function mlRefStop() { clearInterval(mlRefTimer); mlRefTimer = null; ML.rplaying = false; }
function mlRefToggle() {
  if (ML.rplaying) { mlRefStop(); render(); return; }
  const n = mlRefN(); if (ML.rj == null || ML.rj >= n - 1) ML.rj = 0; else ML.rj++;
  ML.rplaying = true;
  mlRefTimer = setInterval(() => { if (!(UI.tab === "ml" && ML.data === "ref")) { mlRefStop(); return; } ML.rj = Math.min(ML.rj + 1, mlRefN() - 1); if (ML.rj >= mlRefN() - 1) mlRefStop(); render(); }, 2400 / (PBS.speed || 1));
  render();
}
function mlRefReset() { mlRefStop(); ML.rj = 0; render(); }
function mlRefPlayButtons(j) {
  const n = mlRefN(), atEnd = ML.rj == null || ML.rj >= n - 1;
  return [h("button", { class: "btn mlplay", type: "button", "aria-label": ML.rplaying ? "Pause the reference playback" : "Play the reference events", onclick: mlRefToggle }, icon(ML.rplaying ? "pause" : atEnd ? "replay" : "play", !atEnd || ML.rplaying), ML.rplaying ? "Pause" : atEnd ? "Replay" : "Play"),
    h("button", { class: "btn alt mlplay", type: "button", "aria-label": "Reset the reference clock to T+00", onclick: mlRefReset }, "Reset"),
    h("span", { class: "hstep nums mlev" }, `Event ${j + 1}/${n}`)];
}
function renderMLRef() {''', "reference player")
sub1('const R = REFD(), m = refModel(), fl = R.fleet_available, K = R.kpis;',
     '''const R = REFD(), m = refModel(), fl = R.fleet_available, K = R.kpis;
  const TL = R.timeline, tn0 = t => parseInt(t.slice(2), 10), RN = mlRefN(), RJ = ML.rj == null ? RN - 1 : Math.max(0, Math.min(RN - 1, ML.rj)), ix0 = re => TL.findIndex(x => re.test(x[2]));
  const G = { f1: RJ >= ix0(/Confirm Bridge 1 failure/), risk: RJ >= ix0(/Road risk forecast/), st: RJ >= ix0(/Stress-test both plans/) };
  ML.rgate = G;''', "reference gating")
sub1('h("div", { class: "mlstep" }, h("span", { class: "hstep nums" }, `Reference checkpoint ${R.checkpoint}`, h("em", {}, " fixed, illustrative"))));',
     'h("div", { class: "mlstep" }, ...mlRefPlayButtons(RJ), h("span", { class: "hstep nums" }, `Reference clock ${TL[RJ][0]} of ${R.checkpoint}`, h("em", {}, " fixed, illustrative"))));', "reference header")
sub1('tile("xc", "--red", "1", "Confirmed Failure", "(Bridge 1, T+30)"),', 'tile("xc", "--red", G.f1 ? "1" : "0", "Confirmed Failure", G.f1 ? "(Bridge 1, T+30)" : "(none yet)"),', "ref kpi failure")
sub1('tile("pin", "--orange", "1", "Highest-Risk Remaining Link", `(${K.next_failure_link}, ${(K.next_failure_risk * 100).toFixed(1)}%, ${K.next_failure_t})`),',
     'G.risk ? tile("pin", "--orange", "1", "Highest-Risk Remaining Link", `(${K.next_failure_link}, ${(K.next_failure_risk * 100).toFixed(1)}%, ${K.next_failure_t})`) : tile("pin", "--orange", "n/a", "Highest-Risk Remaining Link", "(no road forecast yet)"),', "ref kpi risk")
sub1('const fs = { state: { confirmed: { failed_links: R.map_risk.failed }, predicted: { link_failure_risk: R.map_risk.risk } }, ml: { risk_threshold: .5, link_risk: null } };',
     'const fs = { state: { confirmed: { failed_links: G.f1 ? R.map_risk.failed : [] }, predicted: { link_failure_risk: G.risk ? R.map_risk.risk : {} } }, ml: { risk_threshold: .5, link_risk: null } };', "ref map state")
sub1('mk("bridge_1", "bad", "Bridge 1 FAILED", "(T+30)"); mk("bridge_2", "warn", "Bridge 2 RISK: 88.6%", "(T+90)");',
     'const g = ML.rgate || { f1: true, risk: true }; if (g.f1) mk("bridge_1", "bad", "Bridge 1 FAILED", "(T+30)"); if (g.risk) mk("bridge_2", "warn", "Bridge 2 RISK: 88.6%", "(T+90)");', "ref callouts")
sub1('R.timeline.map(([t, eng, txt, tip]) => ({ t, who: eng, txt, tip, done: tnum(t) <= cp, cur: tnum(t) === cp, word: "Completed" }))',
     'R.timeline.map(([t, eng, txt, tip], i) => ({ t, who: eng, txt, tip, done: i <= RJ && tnum(t) <= cp, cur: i === RJ, word: "Completed" }))', "ref timeline")
between('const kp = mlPanel(`Key Predictions (Reference State: ${R.checkpoint})`, "mlkp", h("ul", { class: "kpl" },',
        'h("b", {}, "Plan Stress-Test: "), KP.stress))));\n',
        '''const kp = mlPanel(`Key Predictions (Reference State: ${TL[RJ][0]})`, "mlkp", h("ul", { class: "kpl" },
    h("li", {}, icon("waves"), h("span", {}, h("b", {}, "Flood Impact: "), KP.impact)), h("li", {}, icon("pin"), h("span", {}, h("b", {}, "Highest-Risk Remaining Link: "), G.risk ? KP.next + " Predicted, not confirmed." : "No road forecast yet (the reference issues it at T+90).")),
    h("li", {}, icon("fleet"), h("span", {}, h("b", {}, "Resource Need: "), KP.need)), h("li", {}, icon("shield"), h("span", {}, h("b", {}, "Plan Stress-Test: "), G.st ? KP.stress : "Runs at T+100, after the Plan B alternatives are prepared."))));
''', "ref key predictions")
between('const nr = mlPanel("Network Failure Risk Prediction", "mlnr", h("table", { class: "nrt" }, h("tr", {}, h("th", {}, "Network Link")',
        'cl === "mod" ? "warn" : "st") }, st))))));\n',
        '''const nrRows = R.network.filter((x, i) => i === 0 ? G.f1 : G.risk), nrCls = { bad: "bad", warn: "warn", ok: "ok", mod: "mod", info: "st" };
  const nr = mlPanel("Network Failure Risk Prediction", "mlnr", nrRows.length ? h("table", { class: "nrt" }, h("tr", {}, h("th", {}, "Network Link"), h("th", {}, "Type"), h("th", { class: "c" }, "Pred. Risk"), h("th", { class: "c" }, "Status")),
    nrRows.map(([n, t, rk, st, cl]) => h("tr", {}, h("td", { style: t === "Bridge" ? "font-weight:700" : "" }, n), h("td", {}, t), h("td", { class: "c nums", style: rk && /%/.test(rk) && t === "Bridge" && n !== "Bridge 3 Link" ? "font-weight:800" : "" }, rk == null ? "\\u2013" : rk), h("td", { class: "c" }, h("span", { class: "chip " + (nrCls[cl] || "st") }, st)))))
    : h("p", { class: "sub pend" }, "No road-risk forecast yet. The reference issues it at T+90."));
''', "ref network panel")
sub1('h("div", { class: "mlsb" }, bars, h("div", { class: "lg" }, h("i", { style: "background:#13B8A6" }), "Plan B \\u2013 Part 1", h("i", { style: "background:#9A86E8" }), "Plan B \\u2013 Part 2")),',
     'h("div", { class: "mlsb" }, h("div", { class: "lg" }, h("i", { style: "background:#13B8A6" }), "Plan B \\u2013 Part 1", h("i", { style: "background:#9A86E8" }), "Plan B \\u2013 Part 2"), bars),', "ref legend on top")
sub1('h("table", { class: "mst" }, h("tr", {}, h("th", {}, "Metric"), h("th", { class: "c" }, "Part 1"), h("th", { class: "c" }, "Part 2")),\n      S2.metrics.map(',
     'h("table", { class: "mst" }, h("tr", {}, h("th", {}, "Metric"), h("th", { class: "c p1h" }, "Part 1"), h("th", { class: "c p2h" }, "Part 2")),\n      S2.metrics.map(', "ref tinted headers")
sub1('const stress = mlPanel(`Plan Stress-Test Prediction (ML) \\u2014 ${R.checkpoint}`, "mlstp", h("div", { class: "mlst" },',
     'const stress = mlPanel(`Plan Stress-Test Prediction (ML) \\u2014 ${R.checkpoint}`, "mlstp", !G.st ? h("p", { class: "sub pend" }, "Plan stress-testing runs at T+100 in the reference timeline; nothing is shown before it.") : h("div", { class: "mlst" },', "ref stress gate")
sub1('h("dd", {}, "Approved reference scores; factor inputs were not supplied, so not re-derived.")',
     'h("dd", {}, "Approved reference scores; factor inputs were not supplied, so not re-derived. Playback reveals events only: zone scores are the fixed checkpoint values at every position.")', "ref model info")

# mode switch: leaving one mode stops the other's playback, so the two stay independent
sub1('onclick: () => { if (ML.data !== k) { ML.data = k; render(); } }', 'onclick: () => { if (ML.data !== k) { mlRefStop(); setPlaying(false); ML.data = k; render(); } }', "mode switch")

open(a.out, "w", encoding="utf-8").write(s)
print(f"{N} edits applied -> {a.out}")
