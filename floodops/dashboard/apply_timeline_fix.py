"""Timeline completeness fix for the final single-file dashboard (ML Predictions > Prediction Timeline & Engine Events).

    python dashboard/apply_timeline_fix.py --in FloodOps_Dashboard_20_final_ml_modes.html --out FloodOps_Dashboard_20_final_timeline.html

Splices the rewritten mlTimelineList()/mlEventRows() from ml_modes.js into the page, appends the timeline CSS from ml_modes.css and replaces
D.ml_reference_demo with ml_reference_demo.json (27 reference rows). Every step asserts its anchor, so a changed input fails instead of
producing a silently different page. A full build (build_final_dashboard.py) already contains the same sources.
"""
import argparse, json, os, re
HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser(); ap.add_argument("--in", dest="inp", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
rd = lambda n: open(os.path.join(HERE, n), encoding="utf-8").read()
src = open(a.inp, encoding="utf-8").read()
m = re.search(r'(<script id="data" type="application/json">)(.*?)(</script>)', src, re.S); assert m, "data script not found"
D = json.loads(m.group(2)); R = json.loads(rd("ml_reference_demo.json"))
assert sum(z["amb"] for z in R["zones"]) == 48 and sum(z["fire"] for z in R["zones"]) == 30                      # approved baseline untouched
old = D["ml_reference_demo"]; assert {k: v for k, v in old.items() if k not in ("timeline", "timeline_note")} == {k: v for k, v in R.items() if k not in ("timeline", "timeline_note")}, "reference JSON differs from the page beyond the timeline"
D["ml_reference_demo"] = R
src = src[:m.start(2)] + json.dumps(D, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/") + src[m.end(2):]
sc = list(re.finditer(r"<script>(.*?)</script>", src, re.S)); app = sc[-1].group(1)
js = rd("ml_modes.js"); A, B = "/* Prediction timeline in the reference style", "function smoothRing("
assert A in js and B in js and A in app and B in app, "anchor missing"
app = app[:app.index(A)] + js[js.index(A):js.index(B)] + app[app.index(B):]
old = "txt: e.op, done: e.done"; assert app.count(old) == 1, "live timeline consumer not found"; app = app.replace(old, "txt: e.op, tip: e.tip, done: e.done")
old = "R.timeline.map(([t, eng, txt]) => ({ t, who: eng, txt,"; assert app.count(old) == 1, "reference timeline consumer not found"; app = app.replace(old, "R.timeline.map(([t, eng, txt, tip]) => ({ t, who: eng, txt, tip,")
src = src[:sc[-1].start(1)] + app + src[sc[-1].end(1):]
css = rd("ml_modes.css"); M = "/* timeline: keeps the approved panel size"; assert M in css
st = list(re.finditer(r"<style>(.*?)</style>", src, re.S)); b = st[1]; assert M not in b.group(1), "already applied"
src = src[:b.end(1)] + "\n" + css[css.index(M):] + src[b.end(1):]
open(a.out, "w", encoding="utf-8").write(src); print("written", a.out)
