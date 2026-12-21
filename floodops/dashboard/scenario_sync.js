/* ---------- Shared scenario state (optional scenario_server.py) ----------
   Without the service the page is static, as before. With it, story, playback position, the event clock and operator decisions
   are one server-held scenario: reloads and other windows follow the same state. The ML Predictions data mode is a view choice and is not shared. */
const SYNC = { on: false, id: null, ver: 0, client: Math.random().toString(36).slice(2, 10), last: "", busy: false };
function syncLastOfStep(step) { let k = -1; pbEvents().forEach((e, i) => { if (e.step === step) k = i; }); return k; }
function syncCurrent() {
  const pb = (UI.pbStory === UI.story && UI.pb != null) ? UI.pb : syncLastOfStep(UI.step), e = pb >= 0 ? pbEvents()[pb] : null;
  return { story: UI.story, pb, clock: e ? e.t : null, operator: UI.operator };
}
function syncChip() {
  let c = document.getElementById("syncchip"); if (!SYNC.on) return;
  if (!c) { c = document.createElement("div"); c.id = "syncchip"; c.className = "syncchip"; document.body.appendChild(c); }
  c.textContent = `Shared scenario ${SYNC.id} \u00b7 v${SYNC.ver}`; c.title = "One scenario, one clock and one event history held by scenario_server.py";
}
function syncAdopt(st) {
  SYNC.id = st.scenario_id; SYNC.ver = st.version;
  if (D.stories[st.story]) { UI.story = st.story; UI.pbStory = st.story; UI.operator = st.operator || []; saveOperator(); UI.pb = Math.max(-1, Math.min(pbN() - 1, st.pb)); pbSync(); UI.part = null; }
  SYNC.last = JSON.stringify(syncCurrent()); syncChip();
}
async function syncPush() {
  if (!SYNC.on || SYNC.busy) return;
  const cur = syncCurrent(), js = JSON.stringify(cur); if (js === SYNC.last) return;
  SYNC.last = js; SYNC.busy = true;
  try {
    const r = await fetch("/api/scenario/state", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...cur, client: SYNC.client, base_version: SYNC.ver }) });
    const st = await r.json();
    if (r.status === 409) { SYNC.busy = false; setPlaying(false); syncAdopt(st); render(); return; }
    if (r.ok) { SYNC.ver = st.version; syncChip(); }
  } catch (e) { /* service unreachable: keep working locally */ }
  SYNC.busy = false; if (JSON.stringify(syncCurrent()) !== SYNC.last) syncPush();
}
async function syncBoot() {
  if (location.protocol === "file:") return;      // opened as a plain file: static mode
  try {
    const c = new AbortController(), t = setTimeout(() => c.abort(), 1500), r = await fetch("/api/scenario/state", { signal: c.signal }); clearTimeout(t);
    if (!r.ok) return; const st = await r.json(); SYNC.on = true; setPlaying(false); syncAdopt(st); render();
    const es = new EventSource("/api/scenario/stream");
    es.onmessage = ev => { const s = JSON.parse(ev.data); if (s.version <= SYNC.ver || s.updated_by === SYNC.client) return; setPlaying(false); syncAdopt(s); render(); };
  } catch (e) { /* static mode */ }
}
