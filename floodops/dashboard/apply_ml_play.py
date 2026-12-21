"""Add Play/Pause and Reset to the ML Predictions header (Live Engine). Drives the same 17-event playback (UI.pb) as Bridge Scenario,
so both tabs stay on one clock. Reference Demo is a fixed T+100 snapshot and has no playback.
Usage: python apply_ml_play.py --in <html> --out <html>"""
import argparse
ap = argparse.ArgumentParser(); ap.add_argument("--in", dest="i", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
s = open(a.i, encoding="utf-8").read()
def sub1(old, new, label):
    global s
    assert s.count(old) == 1, f"anchor not unique/found: {label} ({s.count(old)})"
    s = s.replace(old, new)

# 1. playback loop also runs on the live ML tab
sub1('''  if (on && UI.tab === "bridge") { timer = setInterval(() => { if (UI.tab !== "bridge" || UI.pb >= pbN() - 1) {''',
     '''  if (on && (UI.tab === "bridge" || UI.tab === "ml")) { timer = setInterval(() => { if (!(UI.tab === "bridge" || UI.tab === "ml") || UI.pb >= pbN() - 1) {''', "loop")

# 2. ML play / reset helpers
sub1("function mlModeSwitch", '''function mlPlayInit() { if (UI.pbStory !== UI.story || UI.pb == null) { UI.pbStory = UI.story; UI.pb = syncLastOfStep(UI.step); } }
function mlPlayToggle() {
  if (UI.playing) { setPlaying(false); render(); return; }
  mlPlayInit(); if (UI.pb >= pbN() - 1) UI.pb = -1;
  pbGo(UI.pb + 1); setPlaying(true); render();
}
function mlPlayReset() { setPlaying(false); UI.pbStory = UI.story; UI.pb = -1; pbSync(); UI.part = null; render(); }
function mlPlayButtons() {
  mlPlayInit(); const atEnd = UI.pb >= pbN() - 1;
  return [h("button", { class: "btn mlplay", type: "button", "aria-label": UI.playing ? "Pause playback" : "Play the incident events", onclick: mlPlayToggle }, icon(UI.playing ? "pause" : atEnd ? "replay" : "play", !atEnd || UI.playing), UI.playing ? "Pause" : atEnd ? "Replay" : "Play"),
    h("button", { class: "btn alt mlplay", type: "button", "aria-label": "Reset to the start", onclick: mlPlayReset }, "Reset"),
    h("span", { class: "hstep nums mlev" }, `Event ${Math.max(0, UI.pb + 1)}/${pbN()}`)];
}
function mlModeSwitch''', "helpers")

# 3. live header only
sub1('''h("div", { class: "mlstep" }, h("button", { class: "ibtn", type: "button", "aria-label": "Previous step", disabled: UI.step === 0, onclick: () => go(UI.step - 1) }, icon("prev")),''',
     '''h("div", { class: "mlstep" }, ...mlPlayButtons(), h("button", { class: "ibtn", type: "button", "aria-label": "Previous step", disabled: UI.step === 0, onclick: () => { setPlaying(false); go(UI.step - 1); } }, icon("prev")),''', "header")
sub1('''aria-label": "Next step", disabled: UI.step === n - 1, onclick: () => go(UI.step + 1) }, icon("next"))));
  if (!m)''', '''aria-label": "Next step", disabled: UI.step === n - 1, onclick: () => { setPlaying(false); go(UI.step + 1); } }, icon("next"))));
  if (!m)''', "next btn") if False else None

CSS = """
.mlstep .mlplay{padding:4px 10px;font-size:12px;height:28px;display:inline-flex;align-items:center;gap:5px}.mlstep .mlplay svg{width:13px;height:13px}
.mlstep .mlev{min-width:0;font-size:11.5px;color:var(--muted);margin:0 4px}.mlstep .hstep:not(.mlev){min-width:0}.mlstep .hstep:not(.mlev) em{display:none}
"""
k = s.rindex("</style>"); s = s[:k] + CSS + s[k:]
open(a.out, "w", encoding="utf-8").write(s); print("written", a.out)
