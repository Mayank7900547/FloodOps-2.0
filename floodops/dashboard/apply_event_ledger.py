"""Canonical event ledger for the Prepared Plan B scenario (first verified correction).

Scope: Prepared story only. Other stories keep their current event list and behaviour. No CSS, map animation, button or other-tab change.
What it does:
  * pbEvents() returns ONE authoritative ledger for the Prepared story (pbEventsCanon): every event carries id, time, engine, origin
    (stored / scripted / derived / ui), stored source, revision and an effect (fx).
  * lifecycle(k) folds the effects of events 0..k into plan lifecycle state (generated, validated, approved, deployed, stale, recommended).
  * pbProjectAt() takes staleness from the confirmed network, masks the flood observations until Adaptation confirms the flood, and exposes _life.
  * Panels that read final-step data early are gated by the event that actually produces it (stress metrics, recommendation, validation, rationale).
  * Stale outcomes (plan computed before a confirmed closure) are not shown as current results.
Usage: python apply_event_ledger.py --in <html> --out <html>"""
import argparse, re
ap = argparse.ArgumentParser(); ap.add_argument("--in", dest="i", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
s = open(a.i, encoding="utf-8").read()
N = 0
def sub1(old, new, label):
    global s, N
    assert s.count(old) == 1, f"anchor not unique/found: {label} ({s.count(old)})"
    s = s.replace(old, new); N += 1
def line(prefix, new, label):
    """replace the one whole line that starts with prefix"""
    global s, N
    m = [x for x in re.finditer(r"^" + re.escape(prefix) + r".*$", s, re.M)]
    assert len(m) == 1, f"line anchor not unique/found: {label} ({len(m)})"
    s = s[:m[0].start()] + new + s[m[0].end():]; N += 1

# ---------------------------------------------------------------- 1. ledger, lifecycle, helpers
LEDGER = r'''
/* ---------- Canonical event ledger (Prepared Plan B only) ----------
   One authoritative, ordered event list. Each event states WHAT it is (origin), where its data comes from (src) and what it changes (fx).
   origin: stored   = a record stored in the scenario data (engine output, validation result)
           scripted = a scenario-script input or scripted demo step (no real operator input)
           derived  = computed by the dashboard from stored data, not a separate engine run
           ui       = a decision gate the dashboard shows (nothing has executed)
   A label never proves an engine executed; origin and src say what is actually behind the row. */
const CANON = () => UI.story === "prepared";
function pbEventsCanon() {
  const B = B5(), S = snaps(), vs = B.step_validation || [], out = [], st = story(), last = S.length - 1;
  const lab = i => (resp(S[i]).active || {}).label || "plan", rev = i => resp(S[i]).based_on_revision;
  const vtxt = i => { const v = vs[i] || []; return `${v.every(c => c.passed) ? "Passed" : "Failed"}: ${v.filter(c => c.passed).length} of ${v.length} checks on the plan in force`; };
  const tl = (eng, i) => { const e = B.timeline.find(x => x.engine === eng && x.step === i); if (!e) throw new Error("ledger: no stored timeline entry " + eng + " step " + i); return e; };
  const add = o => out.push(Object.assign({ prod: false, fx: {}, cls: "" }, o));
  const c0 = S[0].state.confirmed, recL = ((B.plans || []).find(p => p.chosen) || {}).label || null, pl = (B.plans || []).map(p => p.label);
  const v4 = (B.plans || []).find(p => p.chosen), v4ok = !!(v4 && (v4.validation || []).every(c => c.passed));
  add({ id: "ml0", t: tl("ML", 0).time, eng: "ML", txt: evText(tl("ML", 0).text), tag: "Predicted", cls: "ml", step: 0, origin: "scripted", src: "scenario script: RainfallForecast + ZoneImpactPredicted x6 (rev 1-7)", tsrc: "stored", fx: { forecast: true } });
  add({ id: "ad0", t: tl("ML", 0).time, eng: "Adaptation", txt: `Confirms the flood: ${c0.rainfall_mm_hr} mm/hr rain and ${c0.units_available} response units observed (scenario input)`, tag: "Confirmed", cls: "bad", step: 0, origin: "scripted", src: "scenario script (confirmed): RainfallObserved + UnitsObserved (rev 8-9)", tsrc: "inherited from ml0 (no stored time)", fx: { flood: true } });
  add({ id: "opt0", t: tl("Optimization", 0).time, eng: "Optimization", txt: evText(tl("Optimization", 0).text), tag: "Plan Generated", step: 0, prod: true, origin: "stored", src: `optimizer output, snapshot 0 (rev ${rev(0)})`, tsrc: "stored", fx: { gen: lab(0) } });
  add({ id: "val0", t: S.length ? B.step_clock[0] : "", eng: "Validation", txt: `${lab(0)}: ${vtxt(0)}`, tag: "Validation Passed", cls: "ok", step: 0, origin: "stored", src: "validation checks stored for step 0", tsrc: "inherited from opt0", fx: { val: lab(0), passed: (vs[0] || []).every(c => c.passed) } });
  add({ id: "ap0", t: B.step_clock[0], eng: "Operator", txt: `${lab(0)} approved (scripted approval in this demo)`, tag: "Approved (scripted)", cls: "ok", step: 0, origin: "scripted", src: "demo progression, no real operator input", tsrc: "inherited from opt0", fx: { appr: lab(0) } });
  add({ id: "dep0", t: B.step_clock[0], eng: "Operator", txt: `${lab(0)} deployed (simulated)`, tag: "Deployed", cls: "ok", step: 0, origin: "scripted", src: "demo progression, nothing is dispatched", tsrc: "inherited from opt0", fx: { dep: lab(0) } });
  add({ id: "ad1", t: tl("Adaptation", 1).time, eng: "Adaptation", txt: evText(tl("Adaptation", 1).text), tag: "Confirmed", cls: "bad", step: 1, origin: "scripted", src: "scenario script (confirmed event), LinkFailed rev 10", tsrc: "stored", fx: { fail: st.failure_links.first } });
  add({ id: "sup1", t: tl("Adaptation", 1).time, eng: "Optimization", txt: `${lab(0)} was computed before the closure; reassessment pending`, tag: "Reassessment Pending", cls: "warn", step: 1, origin: "derived", src: "dashboard: the confirmed network changed after the plan was computed", tsrc: "inherited from ad1", fx: {} });
  add({ id: "opt1", t: tl("Optimization", 1).time, eng: "Optimization", txt: evText(tl("Optimization", 1).text), tag: "Plan Generated", step: 1, prod: true, origin: "stored", src: `optimizer output, snapshot 1 (rev ${rev(1)})`, tsrc: "stored", fx: { gen: lab(1) } });
  add({ id: "val1", t: B.step_clock[1], eng: "Validation", txt: `${lab(1)}: ${vtxt(1)}`, tag: "Validation Passed", cls: "ok", step: 1, origin: "stored", src: "validation checks stored for step 1", tsrc: "inherited from opt1", fx: { val: lab(1), passed: (vs[1] || []).every(c => c.passed) } });
  add({ id: "ap1", t: B.step_clock[1], eng: "Operator", txt: `${lab(1)} approved (scripted approval in this demo)`, tag: "Approved (scripted)", cls: "ok", step: 1, origin: "scripted", src: "demo progression, no real operator input", tsrc: "inherited from opt1", fx: { appr: lab(1) } });
  add({ id: "dep1", t: B.step_clock[1], eng: "Operator", txt: `${lab(1)} deployed (simulated)`, tag: "Deployed", cls: "ok", step: 1, origin: "scripted", src: "demo progression, nothing is dispatched", tsrc: "inherited from opt1", fx: { dep: lab(1) } });
  add({ id: "ml2", t: tl("ML", 2).time, eng: "ML", txt: evText(tl("ML", 2).text), tag: "Predicted", cls: "ml", step: 2, origin: "stored", src: "ML link-risk engine (SYNTHETIC): LinkFailureRisk x16 (rev 11-26)", tsrc: "stored", fx: { risk: true } });
  add({ id: "opt2", t: tl("Optimization", 2).time, eng: "Optimization", txt: evText(tl("Optimization", 2).text), tag: "Contingency, inactive", cls: "warn", step: 2, origin: "stored", src: `optimizer prepared plans, snapshot 2 (rev ${rev(2)})`, tsrc: "stored", fx: { prep: pl } });
  add({ id: "st", t: B.step_clock[2], eng: "Stress test", txt: `Plan B Part 1 and Part 2 tested under ${(B.plans[0] || {}).n_closures} additional road closures`, tag: "Stress-Tested", cls: "ml", step: 2, origin: "stored", src: "evaluation stored on the optimizer's prepared candidate record (single-link closures); a separate ML execution is not recorded", tsrc: "inherited from opt2", fx: { stress: pl } });
  add({ id: "ad3", t: tl("Adaptation", 3).time, eng: "Adaptation", txt: evText(tl("Adaptation", 3).text), tag: "Confirmed", cls: "bad", step: 3, origin: "scripted", src: "scenario script (confirmed event), LinkFailed rev 27", tsrc: "stored", fx: { fail: st.failure_links.second } });
  add({ id: "opt3", t: tl("Optimization", 3).time, eng: "Optimization", txt: `Recommends ${recL ? PL(recL) : "none"}: the plan prepared for exactly this confirmed failure set is still valid (not deployed)`, tag: "Plan Recommended", step: 3, prod: true, origin: "stored", src: `optimizer decision "prepared plan still valid", snapshot 3 (rev ${rev(3)}); a separate recheck of both candidates is not recorded, feasibility of both exists only in the 10:45 validation`, tsrc: "stored", fx: { decide: pl, rec: recL } });
  add({ id: "val" + last, t: evClock("Validation", last), eng: "Validation", txt: "Checks the exact selected plan", tag: "Validation Passed", cls: "ok", step: last, origin: "stored", src: "validation checks on the selected plan (bridge.validation)", tsrc: "stored", fx: { val: recL, passed: v4ok } });
  add({ id: "op" + last, t: evClock("Implementation", last), eng: "Operator", txt: "Decision pending: approve or override", tag: "Awaiting Operator Approval", cls: "warn", step: last, origin: "ui", src: "operator decision gate; nothing is approved or deployed until the operator acts", tsrc: "stored", fx: { gate: true } });
  out.forEach((e, k) => { e.k = k; });
  return out;
}
/* lifecycle(k): fold the effects of events 0..k. Recommended, validated, approved and deployed are separate states. */
function lifecycle(k) {
  const dr = opRecs().filter(o => o.kind === "deployed").slice(-1)[0] || null; PBS.lc = PBS.lc || {};
  const key = UI.story + "|" + k + "|" + (dr ? dr.plan : ""); if (PBS.lc[key]) return PBS.lc[key];
  const ev = pbEvents(), L = { k, flood: false, forecast: false, failed: [], risk: false, prepared: false, stressed: false, decided: false, recommended: null, active: null, view: null, stale: false, gate: false, plans: {} };
  const P = l => L.plans[l] || (L.plans[l] = { label: l, generated: false, validated: false, approved: false, deployed: false, superseded: false, stale: false, prepared: false, stressed: false, decided: false, recommended: false });
  for (let i = 0; i <= k && i < ev.length; i++) { const f = ev[i].fx || {};
    if (f.forecast) L.forecast = true;
    if (f.flood) L.flood = true;
    if (f.fail) { L.failed.push(f.fail); if (L.active) { P(L.active).stale = true; } }
    if (f.gen) { P(f.gen).generated = true; L.view = f.gen; }
    if (f.val && f.passed) P(f.val).validated = true;
    if (f.appr) P(f.appr).approved = true;
    if (f.dep) { if (L.active && L.active !== f.dep) { const o = P(L.active); o.deployed = false; o.superseded = true; } const p = P(f.dep); p.deployed = true; p.stale = false; L.active = f.dep; L.view = f.dep; }
    if (f.risk) L.risk = true;
    if (f.prep) { L.prepared = true; f.prep.forEach(l => { P(l).prepared = true; }); }
    if (f.stress) { L.stressed = true; f.stress.forEach(l => { P(l).stressed = true; }); }
    if (f.decide) { L.decided = true; f.decide.forEach(l => { P(l).decided = true; }); }
    if (f.rec) { P(f.rec).recommended = true; L.recommended = f.rec; L.view = f.rec; }
    if (f.gate) L.gate = true;
  }
  const gk = pbIdx("op" + (snaps().length - 1));
  if (dr && gk >= 0 && k >= gk) { if (L.active && L.active !== dr.plan) { const o = P(L.active); o.deployed = false; o.superseded = true; } const p = P(dr.plan); p.approved = true; p.deployed = true; p.stale = false; L.active = dr.plan; L.view = dr.plan; }
  L.stale = !!(L.active && P(L.active).stale);
  return (PBS.lc[key] = L);
}
const LF = () => (CANON() && pbOn() && UI.pb >= 0 ? pbProjectAt(UI.pb)._life : null);
function lifeTag(l) {
  const L = LF(), p = L && l ? L.plans[l] : null; if (!p) return "";
  return p.deployed ? (p.stale ? "in force, stale: reassessment pending" : "in force") : p.superseded ? "superseded" : p.approved ? "approved, not deployed"
    : p.recommended && p.validated ? "recommended, validated, awaiting approval" : p.recommended ? "recommended, not deployed" : p.validated ? "validated, not deployed" : p.generated ? "generated, not deployed"
    : p.decided ? "alternative, not deployed" : p.prepared ? "contingency, inactive" : "";
}
const lifeSfx = l => { const t = lifeTag(l); return t ? ", " + t : ""; };
/* Plan B alternatives exist as stored records from the preparation event, but a field is shown only once the event that produces it has happened. */
function gatePlans(ps) {
  const st = pbDone("st"), rc = pbDone("opt3");
  return ps.map(p => Object.assign({}, p, st ? {} : { metric_b: null, worst_case: null, risk_weighted: null, by_closure: {}, worst_case_links: [], catastrophic: [] }, rc ? {} : { chosen: false, validation: [] }));
}
'''
sub1("const PBS = { cache: {}, speed: 1 };", "const PBS = { cache: {}, speed: 1 };" + LEDGER, "ledger block")
sub1("function pbEvents() {\n  if (PBS.cache[UI.story]) return PBS.cache[UI.story];\n",
     "function pbEvents() {\n  if (PBS.cache[UI.story]) return PBS.cache[UI.story];\n  if (CANON()) return (PBS.cache[UI.story] = pbEventsCanon());\n", "pbEvents canon")

# ---------------------------------------------------------------- 2. projection
sub1('PBS.pcache = PBS.pcache || {}; const key = UI.story + "|" + k;',
     'PBS.pcache = PBS.pcache || {}; const key = UI.story + "|" + k + "|" + (CANON() ? (opRecs().filter(o => o.kind === "deployed").slice(-1)[0] || { plan: "" }).plan : "");', "pcache key")
sub1("  let state = real.state, mlx = real.ml, opt = real.optimizer;\n",
     "  let state = real.state, mlx = real.ml, opt = real.optimizer;\n"
     "  if (CANON() && !has(\"ad0\")) state = Object.assign({}, state, { confirmed: Object.assign({}, state.confirmed, { rainfall_mm_hr: null, units_available: null }) });   // the flood is not confirmed until Adaptation confirms it\n", "mask flood")
sub1("    if (prev) opt = Object.assign({}, prev.optimizer, { stale: true, staleFailed: prev.state.confirmed.failed_links.slice() });",
     "    if (prev) opt = Object.assign({}, prev.optimizer, { stale: CANON() ? state.confirmed.failed_links.length !== prev.state.confirmed.failed_links.length : true, staleFailed: prev.state.confirmed.failed_links.slice() });   // stale only when the confirmed network changed after that plan was computed", "stale")
sub1("return (PBS.pcache[key] = Object.assign({}, real, { state, ml: mlx, optimizer: opt, _k: k, _risk: risk }));",
     "return (PBS.pcache[key] = Object.assign({}, real, { state, ml: mlx, optimizer: opt, _k: k, _risk: risk, _life: CANON() ? lifecycle(k) : null }));", "projection life")

# ---------------------------------------------------------------- 3. Bridge panels: gate by event, lifecycle labels, stale outcomes
sub1("const plans = (late || prep2) ? B.plans : [];",
     "const plans0 = (late || prep2) ? B.plans : [], plans = CANON() ? gatePlans(plans0) : plans0;", "brSel gate")

# statusOf: Plan A / Adapted Plan A follow the ledger; Plan B alternatives stay contingencies until the recheck event
sub1('''  if (c.label === "Plan A" || c.label === "Adapted Plan A") {
    if (pbOn()) {''', '''  if (c.label === "Plan A" || c.label === "Adapted Plan A") {
    if (CANON() && pbOn() && LF()) { const p = LF().plans[c.label] || {};
      if (p.deployed) return p.stale ? ["Deployed, stale: reassessment pending", "warn"] : ["Deployed (scripted approval)", "ok"];
      if (p.superseded) return ["Superseded", "warn"];
      if (p.approved) return ["Approved, not deployed", "warn"]; if (p.validated) return ["Validated, not deployed", "warn"]; return ["Generated", ""]; }
    if (pbOn()) {''', "statusOf A")
sub1('if (UI.step === 2 && c.kind === "plan") return ["Contingency alternative, inactive", ""];',
     'if ((UI.step === 2 || (CANON() && pbOn() && !pbDone("opt3"))) && c.kind === "plan") return ["Contingency alternative, inactive", ""];', "statusOf B")
sub1('if (/^Superseded/.test(t)) return ["Superseded", "p-sup"]; if (/^Deployed/.test(t)) return ["Deployed", "p-dep"];',
     'if (/^Superseded/.test(t)) return ["Superseded", "p-sup"]; if (/^Deployed, stale/.test(t)) return ["Deployed \\u00b7 stale", "p-rec"]; if (/^Deployed/.test(t)) return ["Deployed", "p-dep"]; if (/^Approved/.test(t)) return ["Approved", "p-rec"];', "shortStatus")

# KPI tile: People Reached
sub1('  const c1 = conf.includes(first), c2 = conf.includes(second), mlOk = pbDone("ml0"), baseDep = !cur || pbBaseDeployed(cur.label);',
     '  const c1 = conf.includes(first), c2 = conf.includes(second), mlOk = pbDone("ml0"), baseDep = !cur || pbBaseDeployed(cur.label);\n'
     '  const stK = CANON() && pbOn() && !!s.optimizer.stale && !sel, lfK = CANON() && pbOn() && ctx.late && sel ? lifeTag(sel.label) : "";   // a plan computed before a confirmed closure is not reported as a current result', "kpi vars")
line('    T("check", "--green", cur ? num0(reached) : ',
     '    T("check", "--green", cur && !stK ? num0(reached) : "\\u2014", "People Reached", !cur ? "(no plan yet)" : stK ? "(stale: reassessment pending)" : tot ? `(${pct(reached / tot)}, ${dep ? "Final Plan" : lfK ? lfK.replace("recommended, validated, awaiting approval", "recommended, validated") : ctx.late ? "Selected Plan" : baseDep ? "Plan in force" : "Plan generated"})` : ""),', "kpi people")

# map
sub1('const zrows = zoneRows(s, "plan"), zs = s.optimizer.zones;',
     'const zrows = zoneRows(s, "plan"), zs = s.optimizer.zones, stMap = CANON() && pbOn() && !!s.optimizer.stale && !sel;', "map stale var")
sub1("const svd = sel ? sel.served_zones.includes(z.id) : act ? z.id in act.assignments : false;",
     "const svd = sel ? sel.served_zones.includes(z.id) : act && !stMap ? z.id in act.assignments : false;", "map svd")
sub1(": act ? Object.entries(act.assignments).map(([z, a]) => ({ route: a.route, zone: z })) : [];\n  const tag = sel ?",
     ": act && !stMap ? Object.entries(act.assignments).map(([z, a]) => ({ route: a.route, zone: z })) : [];\n  const tag = sel ?", "map routes")
sub1('  const tag = sel ? (dep ? "deployed" : prep2 ? "contingency alternative, inactive" : viewing ? "operator selection, not recommended" : "recommended, not deployed") : "in force";',
     '  const tag = sel ? (dep ? "deployed" : prep2 ? "contingency alternative, inactive" : viewing ? "operator selection, not recommended" : "recommended, not deployed") : (CANON() && pbOn() ? (lifeTag((act || {}).label) || "in force") : "in force");', "map tag")

# zone table
line("  const { sel } = ctx, s = snap(), act = resp(s).active, zs = s.optimizer.zones, served = sel",
     "  const { sel } = ctx, s = snap(), act = resp(s).active, zs = s.optimizer.zones, stZ = CANON() && pbOn() && !!s.optimizer.stale && !sel, served = sel ? sel.served_zones : act && !stZ ? Object.keys(act.assignments) : [];", "zone head")
sub1('const note = (z, sv) => sv ? "Served" :', 'const note = (z, sv) => stZ ? "Reassessment pending" : sv ? "Served" :', "zone note")
sub1('"Zone-Level Impact & Allocation", sel ? `(${PL(sel.label)})` : act ? `(${act.label})` : "", h("table", { class: "brt zt" },',
     '"Zone-Level Impact & Allocation", sel ? `(${PL(sel.label)}${lifeSfx(sel.label)})` : act ? `(${act.label}${lifeSfx(act.label)})` : "", h("table", { class: "brt zt" },', "zone header")
sub1('h("tr", { class: "tot" }, h("td", {}, "Total"), h("td", { class: "r nums" }, num0(tot)), h("td", { class: "r nums" }, num0(reached)), h("td", { class: "r nums" }, sum(zs.filter(z => served.includes(z.zone_id)), z => z.units_needed)),',
     'h("tr", { class: "tot" }, h("td", {}, "Total"), h("td", { class: "r nums" }, num0(tot)), h("td", { class: "r nums" }, stZ ? "\\u2013" : num0(reached)), h("td", { class: "r nums" }, stZ ? "\\u2013" : sum(zs.filter(z => served.includes(z.zone_id)), z => z.units_needed)),', "zone total")

# final outcome
sub1("  const st3 = pbOn() && UI.step === 3 && !pbDone(\"opt3\"), s3 = UI.step === 3 && !st3,",
     "  const stO = CANON() && pbOn() && !!s.optimizer.stale && !sel;\n  const st3 = pbOn() && UI.step === 3 && !pbDone(\"opt3\"), s3 = UI.step === 3 && !st3,", "outcome var")
sub1('const state = dep ? ["ok", `${PL(dep.plan)} Deployed`] : fin ?',
     'const state = dep ? ["ok", `${PL(dep.plan)} Deployed`] : stO ? ["warn", `${PL(cur.label)}: stale, reassessment pending`] : fin ?', "outcome state")
sub1('const dtext = dep ? `Deployed (${dep.sim})` : fin ? "Not deployed"', 'const dtext = dep ? `Deployed (${dep.sim})` : stO ? "Deployed (scripted), stale" : fin ? "Not deployed"', "outcome dtext")
sub1('`${num0(cur.reached)} / ${num0(tot)} (${tot ? pct(cur.reached / tot) : "n/a"})`), row("home", "--orange", "Zones Served:", `${cur.zones} / ${M.zones.length}`),',
     'stO ? "\\u2014 (not reassessed)" : `${num0(cur.reached)} / ${num0(tot)} (${tot ? pct(cur.reached / tot) : "n/a"})`), row("home", "--orange", "Zones Served:", stO ? "\\u2014" : `${cur.zones} / ${M.zones.length}`),', "outcome rows")
sub1('row("ambulance", "--red", "Avg. Response Time:", mn(cur.avg)),', 'row("ambulance", "--red", "Avg. Response Time:", stO ? "\\u2014" : mn(cur.avg)),', "outcome avg")

# workflow: the Optimization stage reports the contingency until the recheck event; the engine's "activated" decision is a recommendation
sub1("  const stressed = plans.length === 2;", "  const stressed = plans.length === 2 && (!CANON() || !pbOn() || pbDone(\"st\"));", "stressed")
sub1('tag: UI.step === 2 ? "Contingency prepared (inactive)" : stressed && UI.step >= 3 ? "Plan Recommended" : "Plan Generated", text: DECISION[r.decision] || r.decision },',
     'tag: UI.step === 2 || (CANON() && pbOn() && UI.step === 3 && !pbDone("opt3")) ? "Contingency prepared (inactive)" : stressed && UI.step >= 3 && (!CANON() || !pbOn() || pbDone("opt3")) ? "Plan Recommended" : "Plan Generated", text: CANON() && pbOn() && r.decision === "activated_prepared" && !dep ? "Recommends the prepared plan: still valid on the confirmed network (not deployed)" : DECISION[r.decision] || r.decision },', "engine opt tag")

# rationale / notes / closure table: not before the events that produce them
sub1('"Plan B is only built after the second failure is confirmed. Before that the optimizer works from the plan in force and prepares inactive contingency plans."));',
     '"Plan B is only built after the second failure is confirmed. Before that the optimizer works from the plan in force and prepares inactive contingency plans."));\n'
     '  if (CANON() && pbOn() && !pbDone("opt3")) return cardR("flag", "--blue", "Optimization Rationale", "", h("p", { class: "brmuted" }, `Plan B Part 1 and Part 2 are compared and one is recommended only after the second failure is confirmed and the optimizer decides (${pbTime("opt3")}).`));', "rationale gate")
sub1('why = B.why.filter(f => [', 'why = (CANON() && pbOn() && !pbDone("opt3") ? [] : B.why).filter(f => [', "why gate")
sub1("let rk = null; if (ctx.plans.length === 2) {", 'let rk = null; if (ctx.plans.length === 2 && (!CANON() || !pbOn() || pbDone("st"))) {', "rk gate")
sub1("ctx.plans.length === 2 ? brClosureTable(ctx.plans) : null,", 'ctx.plans.length === 2 && (!CANON() || !pbOn() || pbDone("st")) ? brClosureTable(ctx.plans) : null,', "closure table gate")

# playback decision banner and stage text
sub1("`Independent checks passed on ${lab}. It is deployed next (scripted approval in this demo).`",
     "`Independent checks passed on ${lab}. It is approved next (scripted approval in this demo), then deployed.`", "val text")
sub1('if (id === "sup1") return ["Current Decision: Plan A superseded", `${EVN.first} is closed, so the plan in force is no longer current. The optimizer repairs it.`, "warn"];',
     'if (id === "sup1") return CANON() ? [`Current Decision: ${lab} stale, reassessment pending`, `${EVN.first} was confirmed after ${lab} was computed, so its outcome is not valid for the new network. ${lab} stays deployed until a replacement is generated, validated, approved and deployed.`, "warn"] : ["Current Decision: Plan A superseded", `${EVN.first} is closed, so the plan in force is no longer current. The optimizer repairs it.`, "warn"];\n'
     '  if (id === "ap0" || id === "ap1") return [`Current Decision: ${lab} approved (scripted)`, `The scripted approval in this demo approves ${lab}; no real operator acted. It is deployed next.`, "ok"];', "decision")
sub1("`${lab()} is generated; scripted approval deploys it after validation.`",
     '(pbDone("ap" + s) ? `${lab()} is approved (scripted); deployment is the next event.` : `${lab()} is generated; scripted approval deploys it after validation.`)', "stage text")

# ---------------------------------------------------------------- 4. ML tab: event rows follow the ledger origins
sub1('prov = (e, kind, parent, src) => `${e.id} | ${kind === "event" ? "recorded in the scenario data" : kind === "scripted" ? "scripted demo step, no real operator input" : "explanatory row, not a separate engine run"} | parent ${parent || "none"}',
     'prov = (e, kind, parent, src) => `${e.id} | ${kind === "event" ? "recorded in the scenario data" : kind === "scripted" ? "scripted demo step, no real operator input" : "explanatory row, not a separate engine run"} | origin ${e.origin || "n/a"} | parent ${parent || "none"}', "prov origin")
sub1('const d = k <= pbi, src = { ML: "ML engine (SYNTHETIC)"', 'const d = k <= pbi, src = e.src || { ML: "ML engine (SYNTHETIC)"', "src")
sub1('ml0: "Flood impact forecast (6 zones, severity, need)", opt0:', 'ml0: "Flood impact forecast (6 zones, severity, need)", ad0: "Confirm the flood (rain and units observed)", opt0:', "short ad0")
sub1(': e.id === "opt3" ? (/Generates Plan B/.test(e.txt)', ': e.id === "opt3" ? (CANON() ? "Recommend the plan prepared for this failure set (not deployed)" : /Generates Plan B/.test(e.txt)', "short opt3")
sub1('    if (e.id === "dep0" || e.id === "dep1") { const p = planAt(e.step);',
     '    if (e.id === "ap0" || e.id === "ap1") { push({ t: e.t, who: "Operator", op: `Approve ${planAt(e.step)} (scripted)`, done: d, kind: "scripted", word: "Scripted", tip: prov(e, "scripted", "val" + e.step, "demo progression, no real operator input") }); return; }\n'
     '    if (e.id === "dep0" || e.id === "dep1") { const p = planAt(e.step);', "ml ap branch")
sub1('      push({ t: e.t, who: "Operator", op: `Approve ${p} (scripted)`, done: d, kind: "scripted"',
     '      if (!evs.some(q => q.id === "ap" + e.step)) push({ t: e.t, who: "Operator", op: `Approve ${p} (scripted)`, done: d, kind: "scripted"', "ml dep approve")
sub1('if (e.id === "opt3" && B.plans.length === 2) {', 'if (e.id === "opt3" && B.plans.length === 2 && CANON()) push({ t: e.t, who: "Optimization", op: "Independent recheck of both Plan B candidates", done: d, kind: "derived", word: "Not recorded", tip: prov(e, "derived", "opt3", "none") + " | the scenario data holds no separate recheck record; feasibility of both candidates exists only in the 10:45 validation" });\n    if (e.id === "opt3" && B.plans.length === 2 && !CANON()) {', "ml derived recheck")

# unmet-demand text names the lifecycle of the plan it talks about
sub1("const B = B5(), fin = isFinal(), act = (resp(s).active || {}).label || \"the active plan\";",
     "const B = B5(), fin = isFinal(), act = (resp(s).active || {}).label || \"the active plan\", actTxt = lifeTag(act) && !/^in force$/.test(lifeTag(act)) ? `${act} (${lifeTag(act)})` : act;", "unmet label")
sub1("is not served by ${act}: ${why[r.state]", "is not served by ${actTxt}: ${why[r.state]", "unmet text")


# outcome: a validation result computed before a confirmed closure is stale, not current
sub1('row("shield", "--green", "Validation Status:", checks.length ? (ok ? "Passed" : "Blocked") : "Not run"),',
     'row("shield", "--green", "Validation Status:", stO ? "Stale (predates the closure)" : checks.length ? (ok ? "Passed" : "Blocked") : "Not run"),', "outcome validation")
# map header names the lifecycle of the plan in view (previously only an operator-selected plan had a label)
sub1('sel ? h("span", { class: "rcs" }, `\\u2014 ${PL(sel.label)} (${tag})`) : null),',
     'sel ? h("span", { class: "rcs" }, `\\u2014 ${PL(sel.label)} (${tag})`) : (CANON() && pbOn() && act ? h("span", { class: "rcs" }, `\\u2014 ${PL(act.label)} (${tag})`) : null)),', "map header")
# ML zone table: ETAs belong to the plan in view; say what state that plan is in
sub1('h("p", { class: "fn" }, "People at risk = prabhag zone population x ML severity (assumption). ETA: routing engine, not ML."));',
     'h("p", { class: "fn" }, "People at risk = prabhag zone population x ML severity (assumption). ETA: routing engine, not ML." + (CANON() && pbOn() && lifeTag((resp(s).active || {}).label) ? ` ETAs are those of ${(resp(s).active || {}).label} (${lifeTag((resp(s).active || {}).label)}).` : "")));', "ml zone fn")


# predicted-only link on the Bridge map comes from the ML forecast records at the ML event, not from the later optimizer echo
sub1('function flaggedLinks(s) { const r = resp(s);',
     'function flaggedLinks(s) { if (CANON() && pbOn()) { const lr = (s.state.predicted || {}).link_failure_risk || {}; return Object.keys(lr).filter(id => lr[id] >= 0.5); }\n  const r = resp(s);', "flaggedLinks")

open(a.out, "w", encoding="utf-8").write(s)
print(f"{N} edits applied -> {a.out}")
