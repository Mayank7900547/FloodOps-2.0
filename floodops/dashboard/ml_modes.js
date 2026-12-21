/* ---------- ML Predictions: Live Engine mode and Approved Reference Demo mode ----------
   Live Engine: the existing engine-driven view (renderMLLive), drawn from the scenario snapshots and the shared event timeline.
   Reference Demo: a separate, synthetic dataset (D.ml_reference_demo). It never reads a snapshot and never writes scenario state. */
ML.data = "live";
const PBAND = { Critical: "\u2265 85", High: "70\u201384", Moderate: "45\u201369", Low: "< 45" };
const evClock = (eng, i) => { const e = B5().timeline.find(x => x.engine === eng && x.step === i); return e ? e.time : clockOf(i); };   // ONE time per event: the timeline entry
const REFD = () => D.ml_reference_demo;
function renderML() { return ML.data === "ref" ? renderMLRef() : renderMLLive(); }
function mlModeSwitch() {
  const b = (k, t, tip) => h("button", { type: "button", "aria-pressed": String(ML.data === k), title: tip, onclick: () => { if (ML.data !== k) { ML.data = k; render(); } } }, t);
  return h("div", { class: "mlmode", role: "group", "aria-label": "ML data mode" },
    b("live", "Live Engine", "Genuine engine outputs for the active scenario and step"),
    b("ref", "Approved Reference Demo", "Separate synthetic reference scenario (T+100 checkpoint). Not engine output."));
}
/* Next failure = the most likely eligible link. Eligible: not already confirmed failed, risk issued, risk >= the model threshold.
   Risk scores saturate near 1.0 (1.0 vs 0.9998), so links within 0.005 of the top are tied; ties go to a bridge (single point of
   failure for routes), then to a link the optimizer prepared a contingency for, then risk, then id. Never alphabetical by accident. */
function mlNextFailure(roads, s) {
  const thr = s.ml.risk_threshold, el = roads.filter(r => !r.failed && r.risk != null && r.risk >= thr); if (!el.length) return null;
  const top = Math.max(...el.map(r => r.risk)), prep = new Set(((resp(s).prepared) || []).filter(p => p.decision === "prepared").map(p => p.trigger_link));
  return el.filter(r => r.risk >= top - .005).sort((a, b) => (b.type === "Bridge") - (a.type === "Bridge") || prep.has(b.id) - prep.has(a.id) || b.risk - a.risk || (a.id < b.id ? -1 : 1))[0];
}
/* Prediction timeline in the reference style: status icon, time, "Engine: event", status pill; the latest completed row is highlighted.
   The list scrolls inside its panel (the panel keeps its approved size) and opens on the current row. */
function mlTimelineList(rows) {
  const ul = h("ul", { class: "mltlv dense" }, rows.map(r => h("li", { class: (r.done ? "tl-done" : "tl-pend") + (r.cur ? " tl-cur" : ""), title: r.tip || r.txt },
    h("i", { class: "tck", "aria-hidden": "true" }, r.done ? "\u2713" : ""), h("span", { class: "tt nums" }, r.t), h("span", { class: "tx" }, h("b", {}, r.who + ": "), r.txt), h("span", { class: "tp" }, r.done ? r.word : "Pending"))));
  requestAnimationFrame(() => { const c = ul.querySelector(".tl-cur") || [...ul.querySelectorAll(".tl-done")].pop(); if (c) ul.scrollTop = Math.max(0, c.offsetTop - ul.clientHeight * .62); });
  return ul;
}
/* Live timeline = the Bridge Scenario's own event history (pbEvents): same events, same canonical times, same order.
   Transitions that happen AT a canonical event (publishing a confirmed closure, ML and routing reassessment, plan recheck, operator approval before
   deployment) are listed as their own rows with that event's time: no new timestamps are invented. They are Completed when their parent event is.
   Values in the rows are read from that step's engine snapshot. */
function mlEventRows() {
  const evs = pbEvents(), pbi = (UI.pbStory === UI.story && UI.pb != null) ? UI.pb : syncLastOfStep(UI.step), B = B5(), S = snaps(), st = story();
  const F = EVN.first, S2 = EVN.second, pctOf = t => { const m = /at (\d+\.\d)%/.exec(t); return m ? m[1] + "%" : ""; };
  const nm = id => id === st.failure_links.first ? F : id === st.failure_links.second ? S2 : lname(id);
  const planAt = i => (resp(S[i]).active || {}).label || "plan";
  const short = e => ({
    ml0: "Flood impact forecast (6 zones, severity, need)", ad0: "Confirm flood event", opt0: "Generate Plan A", val0: "Check Plan A",
    ad1: `Confirm ${F} failure`, sup1: "Reassess Plan A on new network: superseded", opt1: "Generate Adapted Plan A", val1: "Check Adapted Plan A",
    ml2: `Road risk forecast (${S2} at ${pctOf(e.txt) || "risk"})`, st: `Stress-test both plans (${(/under (\d+)/.exec(e.txt) || [])[1] || 14} closures)`,
    ad3: `Confirm ${S2} failure`, val4: "Check the exact selected plan", op4: "Approve or override the selected plan"
  })[e.id] || (e.id === "opt2" ? (/Prepares/.test(e.txt) ? "Prepare Plan B Part 1 & 2 (alternatives)" : "No contingency prepared (risk below threshold)")
    : e.id === "opt3" ? (/Generates Plan B/.test(e.txt) ? `Generate Plan B (Part 1 & 2); ${/Part (\d) in force/.exec(e.txt) ? "Part " + /Part (\d) in force/.exec(e.txt)[1] : "one part"} in force` : "Activate the plan prepared for this failure set") : e.txt);
  const out = [], push = (t, who, op, done, tip) => out.push({ t, who, op, done, tip });
  const after = (e, k) => {                       // what the engines do at a confirmed failure, from that step's snapshot
    const i = e.step, s = S[i], failed = s.state.confirmed.failed_links, zs = s.optimizer.zones, d = k <= pbi;
    const q = mlModel(s).rows.slice().sort((a, b) => b.P - a.P)[0], eta = zs.filter(z => z.minutes != null).length;
    push(e.t, "Adaptation", "Publish closure to shared network", d, `Publish the confirmed closure to the shared network state (${failed.length} confirmed: ${failed.map(nm).join(", ")}).`);
    push(e.t, "ML", "Reassess priorities and link risks", d, `Reassess zone priorities (calculated index; top ${q.idx}, P ${Math.round(q.P)}) and remaining link risks: ${s.ml.link_risk ? `${s.ml.link_risk.links.length} links re-scored` : "road-link risk is re-forecast at the next ML step"}.`);
    push(e.t, "Routing", "Recalculate accessibility and ETAs", d, `Recalculate routes and ETAs on the confirmed network (${eta} of ${zs.length} zones have an ETA under the plan in force).`);
  };
  evs.forEach((e, k) => {
    const d = k <= pbi;
    if (e.id === "dep0" || e.id === "dep1") { const p = planAt(e.step); push(e.t, "Operator", `Approve ${p} (scripted)`, d); push(e.t, "Implementation", `Deploy ${p} (simulated)`, d); return; }
    if (e.id === "op4") { push(e.t, "Operator", short(e), !!deployRec()); push(e.t, "Implementation", "Deploy selected plan (after approval)", !!deployRec()); return; }
    push(e.t, e.eng === "Stress test" ? "ML" : e.eng, short(e), d);
    if (e.id === "ad1" || e.id === "ad3") after(e, k);
    if (e.id === "opt3" && B.plans.length === 2) {
      const feas = B.plans.map(p => `${p.label.replace("Plan B ", "")} ${(p.validation || []).every(c => c.passed) ? "feasible" : "infeasible, rejected"}`).join(", "), rec = B.plans.find(p => p.chosen);
      push(e.t, "Optimization", `Recheck Part 1 & 2; ${rec ? "recommend " + rec.label.replace("Plan B ", "") : "none feasible"}`, d, `Recheck Plan B Part 1 & 2 against the confirmed network (${feas}); ${rec ? "recommend " + rec.label : "no feasible plan"}.`);
    }
  });
  return out;
}
function smoothRing(pts) { let p = pts.slice(); for (let k = 0; k < 2; k++) { const q = []; for (let i = 0; i < p.length; i++) { const a = p[i], b = p[(i + 1) % p.length]; q.push([.75 * a[0] + .25 * b[0], .75 * a[1] + .25 * b[1]], [.25 * a[0] + .75 * b[0], .25 * a[1] + .75 * b[1]]); } p = q; } return p; }
function unmetAlert() {
  if (UI.tab === "bridge" && !pbHas("opt" + Math.min(UI.step, 3))) return null;      // not before the optimizer has produced the plan in view
  const s = snap(), m = mlModel(s); if (!m) return null; if (!(resp(s).active)) return null;
  const bad = m.rows.filter(r => (r.cat === "Critical" || r.hz === "CRITICAL") && r.state !== "served"); if (!bad.length) return null;
  const B = B5(), fin = isFinal(), act = (resp(s).active || {}).label || "the active plan";
  const why = { over_time_limit: "route exceeds the response time limit", unserved_capacity: "no response units left after the zones the plan serves", unreachable: "no route from the depot" };
  const parts = bad.map(r => {
    let alt = "";
    if (fin && B.plans.length === 2) { const sv = B.plans.filter(p => p.served_zones.includes(r.id)), cur = B.plans.find(p => p.label === act);
      if (sv.length) alt = ` ${sv.map(p => `${p.label} would serve it (${num0(p.people_reached)} people reached)`).join("; ")}; the selected plan reaches ${num0(cur && cur.people_reached)}. The engine rule ranks plans by demand coverage and stress resilience, not people.`; }
    return `${r.idx} ${r.short} (${num0(r.o.people_at_risk)} people at risk, hazard ${r.H.toFixed(2)}) is not served by ${act}: ${why[r.state] || r.state || "not served"}.${alt}`; });
  return h("div", { class: "unmet", role: "alert" }, h("b", {}, "Unmet critical demand. "), parts.join(" "));
}
function mlRefLegend() {
  const sw = (c, t) => h("div", {}, h("i", { class: "dot", style: `background:${c}` }), t);
  if (ML.mode === "hazard") return [h("b", {}, "Flood Hazard (H)"), sw(HZ_FILL.CRITICAL, "Critical (\u2265 0.80)"), sw(HZ_FILL.HIGH, "High (0.60\u20130.79)"), sw(HZ_FILL.MODERATE, "Moderate (0.40\u20130.59)"), sw(HZ_FILL.LOW, "Low (0.20\u20130.39)"), sw(HZ_FILL.SAFE, "Safe (< 0.20)"), h("div", { class: "sub" }, "Reference values, synthetic.")];
  if (ML.mode === "priority") return [h("b", {}, "Operational Priority (P)"), ...PCAT.map(c => sw(PR_FILL[c[1]], `${c[1]} (${PBAND[c[1]]})`)), h("div", { class: "sub" }, "Calculated index (reference values). Not a trained ML output.")];
  return [h("b", {}, "Resource Need (estimated)"), ...REF_RS.map(b => sw(b[1], b[2])), h("div", { class: "sub" }, "Ambulances + fire brigades per zone (illustrative demand, not the available fleet).")];
}
const REF_RS = [[18, "#7B5CE5", "18 or more"], [12, "#A58FEE", "12 to 17"], [8, "#CBBDF6", "8 to 11"], [0, "#EEE9FC", "under 8"]];
const refRsFill = r => REF_RS.find(b => r.amb + r.fire >= b[0])[1];
function mlRefCallouts(ov) {
  const mk = (id, cls, a, b) => { const l = LINK[id]; if (!l) return; const p = LL(l.a), q = LL(l.b);
    L.marker([(p[0] + q[0]) / 2, (p[1] + q[1]) / 2], { icon: L.divIcon({ className: "zm", iconSize: [0, 0], html: `<div class="mlcall ${cls}"><b>${a}</b><span>${b}</span></div>` }), keyboard: false, interactive: false, zIndexOffset: 650 }).addTo(ov); };
  mk("bridge_1", "bad", "Bridge 1 FAILED", "(T+30)"); mk("bridge_2", "warn", "Bridge 2 RISK: 88.6%", "(T+90)");
}
function refModel() {
  const R = REFD();
  const rows = R.zones.map(z => { const mz = M.zones.find(q => q.zone_id === z.zone_id), hz = z.H >= .8 ? "CRITICAL" : z.H >= .6 ? "HIGH" : z.H >= .4 ? "MODERATE" : z.H >= .2 ? "LOW" : "SAFE";
    return { ref: true, id: z.zone_id, idx: z.idx, name: z.name, short: ZSHORT[z.zone_id], node: mz.node, H: z.H, hz, P: z.P, cat: z.cat, amb: z.amb, fire: z.fire, units: z.amb + z.fire, people: z.people, resp: z.resp_min }; });
  return { rows, amb: sum(rows, r => r.amb), fire: sum(rows, r => r.fire), people: sum(rows, r => r.people) };
}
function renderMLRef() {
  const R = REFD(), m = refModel(), fl = R.fleet_available, K = R.kpis;
  if (!ML.sel || !m.rows.some(r => r.id === ML.sel)) ML.sel = m.rows.slice().sort((a, b) => b.P - a.P)[0].id;
  const sel = m.rows.find(r => r.id === ML.sel), hiMod = m.rows.filter(r => r.P >= 45);
  const head = h("div", { class: "mlhead" }, h("div", { class: "mlh1" }, h("h2", {}, "ML Predictions \u2014 Flood Forecast, Failure Risk, Resource Need & Plan Stress-Test"), h("p", { class: "refbanner" }, R.label)),
    mlModeSwitch(), h("div", { class: "mlstep" }, h("span", { class: "hstep nums" }, `Reference checkpoint ${R.checkpoint}`, h("em", {}, " fixed, illustrative"))));
  const kpi = h("div", { class: "mlkpis kpis" },
    tile("waves", "--blue", K.peak_m.toFixed(1) + " m", "Predicted Flood Peak", `(${K.peak_where})`),
    tile("xc", "--red", "1", "Confirmed Failure", "(Bridge 1, T+30)"),
    tile("pin", "--orange", "1", "Next Failure Risk", `(${K.next_failure_link}, ${(K.next_failure_risk * 100).toFixed(1)}%, ${K.next_failure_t})`),
    tile("users", "--blue", m.rows.length, "Total Zones", ""),
    tile("target", "--red", hiMod.length, "High/Moderate Priority Zones", `(${hiMod.map(r => r.idx).join(", ")})`),
    tile("ambulance", "--green", m.amb, "Estimated Ambulances", `(need; fleet ${fl.ambulances})`),
    tile("firetruck", "--red", m.fire, "Estimated Fire Brigades", `(need; fleet ${fl.fire_brigades})`),
    tile("layers", "--purple", "Synthetic", "Scenario / Model Status", "reference demo only"));
  const seg = h("div", { class: "mseg", role: "group", "aria-label": "Map layer" }, [["hazard", "Flood Hazard"], ["priority", "Operational Priority"], ["resource", "Resource Need"]].map(([k, l]) => h("button", { type: "button", "aria-pressed": String(ML.mode === k), onclick: () => { ML.mode = k; render(); } }, l)));
  const fs = { state: { confirmed: { failed_links: R.map_risk.failed }, predicted: { link_failure_risk: R.map_risk.risk } }, ml: { risk_threshold: .5, link_risk: null } };
  initMap(); GIS.pending = mlMapOpts(fs, m);
  const mapP = h("section", { class: "card mlp mlmap" }, h("div", { class: "pad" }, h("div", { class: "mlmh" }, h("h3", { class: "dct" }, "Predicted Situation Map"), seg),
    h("div", { class: "mapbody" }, h("div", { class: "mapcol" }, GIS.div, GIS.noteEl), h("div", { class: "mapside mlside" }, ...mlLegend(), h("hr"), ...mlLegend2()))));
  const tnum = t => parseInt(t.slice(2), 10), cp = tnum(R.checkpoint);
  const tl = mlPanel("Prediction Timeline & Engine Events", "mltl", mlTimelineList(R.timeline.map(([t, eng, txt, tip]) => ({ t, who: eng, txt, tip, done: tnum(t) <= cp, cur: tnum(t) === cp, word: "Completed" }))));
  const KP = R.key_predictions;
  const kp = mlPanel(`Key Predictions (Reference State: ${R.checkpoint})`, "mlkp", h("ul", { class: "kpl" },
    h("li", {}, icon("waves"), h("span", {}, h("b", {}, "Flood Impact: "), KP.impact)), h("li", {}, icon("pin"), h("span", {}, h("b", {}, "Next Failure: "), KP.next, " Predicted, not confirmed.")),
    h("li", {}, icon("fleet"), h("span", {}, h("b", {}, "Resource Need: "), KP.need)), h("li", {}, icon("shield"), h("span", {}, h("b", {}, "Plan Stress-Test: "), KP.stress))));
  const catFill = c => PR_FILL[c];
  const zt = mlPanel("Zone Impact, People & Operational Criticality", "mlzt", h("table", { class: "zt2 reft2" }, h("tr", {}, ["Zone", "Area / Locality", "People (Affected Est.)", "Flood Hazard (H)", "Response (min)", "Ambul.", "Fire", "Priority (P)"].map((x, i) => h("th", { class: i > 1 ? "c" : "" }, x))),
    m.rows.map(r => h("tr", { class: "pick" + (r.id === ML.sel ? " sel" : ""), onclick: () => { ML.sel = r.id; render(); } }, h("td", {}, h("span", { class: "chip zid" }, r.idx)), h("td", {}, r.name), h("td", { class: "c nums" }, num0(r.people)),
      h("td", { class: "c nums" }, h("span", { class: "hcell", style: `background:${HZ_FILL[r.hz]}` }, r.H.toFixed(2))), h("td", { class: "c nums" }, r.resp), h("td", { class: "c nums" }, r.amb), h("td", { class: "c nums" }, r.fire),
      h("td", { class: "c" }, h("span", { class: "pcell", style: `background:${catFill(r.cat)}` }, r.P + " (" + r.cat + ")")))),
    h("tr", { class: "tot" }, h("td", { colspan: 2 }, "Total"), h("td", { class: "c nums" }, num0(m.people)), h("td", { class: "c" }, "\u2013"), h("td", { class: "c" }, "\u2013"), h("td", { class: "c nums" }, m.amb), h("td", { class: "c nums" }, m.fire), h("td", { class: "c" }, "\u2013"))));
  const nr = mlPanel("Network Failure Risk Prediction", "mlnr", h("table", { class: "nrt" }, h("tr", {}, h("th", {}, "Network Link"), h("th", {}, "Type"), h("th", { class: "c" }, "Pred. Risk"), h("th", { class: "c" }, "Status")),
    R.network.map(([n, t, rk, st, cl]) => h("tr", {}, h("td", {}, n), h("td", {}, t), h("td", { class: "c nums" }, rk == null ? "\u2013" : rk), h("td", { class: "c" }, h("span", { class: "chip " + (cl === "bad" ? "bad" : cl === "warn" ? "warn" : cl === "ok" ? "ok" : cl === "mod" ? "warn" : "st") }, st))))));
  const S2 = R.stress, col = ["#13B8A6", "#9A86E8"], W = 262, Hh = 112, lo = .8;
  const bars = S("svg", { viewBox: `0 0 ${W} ${Hh + 22}`, class: "mlsg", role: "img", "aria-label": "Plan B Part 1 versus Part 2, reference stress-test" },
    [0, .25, .5, .75, 1].map(v => { const val = lo + v * (1 - lo); return [S("line", { x1: 28, x2: W, y1: 6 + (1 - v) * Hh, y2: 6 + (1 - v) * Hh, stroke: "#D3E3F6" }), S("text", { x: 24, y: 9 + (1 - v) * Hh, "text-anchor": "end", "font-size": 9, fill: "#3F5877" }, Math.round(val * 100) + "%")]; }),
    S2.metrics.map(([lab, a, b], gi) => [[a, b].map((v, pi) => { const x = 32 + gi * 76 + pi * 30, f = Math.max(0, (v / 100 - lo) / (1 - lo)), y = 6 + (1 - f) * Hh; return [S("rect", { x, y, width: 27, height: f * Hh, rx: 3, fill: col[pi] }), S("text", { x: x + 13, y: y - 2, "text-anchor": "middle", "font-size": 8.5, fill: "#0F2747" }, v.toFixed(1) + "%")]; }),
      S("text", { x: 32 + gi * 76 + 29, y: Hh + 18, "text-anchor": "middle", "font-size": 9.5, fill: "#0F2747" }, lab)]));
  const stress = mlPanel(`Plan Stress-Test Prediction (ML) \u2014 ${R.checkpoint}`, "mlstp", h("div", { class: "mlst" }, h("div", { class: "mlsb" }, bars, h("div", { class: "lg" }, h("i", { style: "background:#13B8A6" }), "Plan B \u2013 Part 1", h("i", { style: "background:#9A86E8" }), "Plan B \u2013 Part 2")),
    h("table", { class: "mst" }, h("tr", {}, h("th", {}, "Metric"), h("th", { class: "c" }, "Part 1"), h("th", { class: "c" }, "Part 2")),
      S2.metrics.map(([l, a, b]) => h("tr", {}, h("td", {}, l), h("td", { class: "c nums" }, a.toFixed(1) + "%"), h("td", { class: "c nums" }, b.toFixed(1) + "%"))), S2.usage.map(([l, a, b]) => h("tr", {}, h("td", {}, l), h("td", { class: "c nums" }, a), h("td", { class: "c nums" }, b))))));
  const fac = mlPanel("Prediction Model & Factors", "mlfac", h("div", { class: "facw" }, h("div", { class: "facl" },
    h("p", { class: "fh fph" }, "Key Model Outputs (as presented in the reference)"), h("p", {}, h("b", {}, "Flood Hazard Severity (H): "), "predicted flood severity (rainfall, drainage capacity, land use)."), h("p", {}, h("b", {}, "Network Risk: "), "likelihood of flood-related blockage of links."), h("p", {}, h("b", {}, "Resource Need: "), "estimated response resource demand.")),
    h("div", { class: "facr" }, h("div", { class: "fcap" }, "Operational Criticality (P) \u2014 calculated index weights"), R.priority_weights.map(([l, w], i) => h("div", { class: "fbar" }, h("span", { class: "fn1" }, l), h("span", { class: "ft" }, h("i", { style: `width:${w / 30 * 100}%;background:var(${["--red", "--blue", "--orange", "--purple", "--teal"][i]})` })), h("span", { class: "fv nums" }, w + "%"))))));
  const info = mlPanel("Model Information", "mlmi", h("dl", { class: "mld" },
    h("dt", {}, "Data mode"), h("dd", {}, "Illustrative dataset; not produced by the Live Engine models."), h("dt", {}, "Demand vs fleet"), h("dd", {}, `Estimated demand (${m.amb} / ${m.fire}) is separate from the available fleet (${fl.ambulances} ambulances, ${fl.fire_brigades} fire brigades).`), h("dt", {}, "Outputs"), h("dd", {}, "H, calculated P, resource need, road-link risk, stress-test metrics."),
    h("dt", {}, "Risk threshold"), h("dd", {}, "0.50 (high-risk classification), as stated in the reference."), h("dt", {}, "Scores"), h("dd", {}, "Approved reference scores; factor inputs were not supplied, so not re-derived."),
    h("dt", {}, "Horizon"), h("dd", {}, "0\u2013180 min. T+ clock is the reference's own, not the Live Engine clock.")));
  const notes = mlPanel("Key Notes & Limitations", "mlkn", h("ul", { class: "knl" },
    h("li", {}, "Synthetic reference data, not real incident records and not Live Engine output."), h("li", {}, "Road-link risk = estimated flood-related blockage likelihood."), h("li", {}, "Operational Priority (P) is a calculated index using the shown factors."),
    h("li", {}, "Bridge failures are scripted scenario events, later confirmed by Adaptation."), h("li", {}, "Plan stress-test evaluates predicted performance under 14 hypothetical road closures."), h("li", {}, "Outputs support Optimization and Adaptation; they never close roads or deploy units.")));
  return [h("div", { class: "mlwrap refm" }, head, kpi, h("div", { class: "mlr1" }, mapP, tl, kp), h("div", { class: "mlr2" }, zt, nr, stress), h("div", { class: "mlr3" }, fac, info, notes))];
}
