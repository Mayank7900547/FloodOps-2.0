"""Make the ML Predictions map use the Bridge Scenario map renderer (drawGis side mode) and chrome.
Both modes (Live Engine, Approved Reference Demo) and all four layers keep working; only the map presentation changes.
Usage: python apply_ml_bridge_map.py --in <html> --out <html>   (every step asserts its anchor)"""
import argparse, re
ap = argparse.ArgumentParser(); ap.add_argument("--in", dest="i", required=True); ap.add_argument("--out", required=True); a = ap.parse_args()
s = open(a.i, encoding="utf-8").read()

def sub1(old, new, label):
    global s
    assert s.count(old) == 1, f"anchor not unique/found: {label} ({s.count(old)})"
    s = s.replace(old, new)

# A. legend hook in the shared map renderer
sub1("""  const LG = o.legendEl || GIS.legendEl; if (o.legendEl) GIS.legendEl.replaceChildren();""",
     """  const LG = o.legendEl || GIS.legendEl; if (o.legendEl) GIS.legendEl.replaceChildren();
  if (o.legendNodes) { LG.replaceChildren(...o.legendNodes()); if (A) placeLabels(); return; }""", "legend hook")

# B. new ML map built on the Bridge renderer
FN = r'''function mlBridgeMap(seg, sn, m) {
  const ref = ML.data === "ref", failed = sn.state.confirmed.failed_links, thr = sn.ml.risk_threshold, lfr = sn.state.predicted.link_failure_risk || {};
  const zones = m.rows.map(r => {
    const fill = ML.mode === "hazard" ? HZ_FILL[r.hz] || "#EEF3F8" : ML.mode === "priority" ? PR_FILL[r.cat] : r.ref ? refRsFill(r) : rsFill(r.units);
    const sub = ML.mode === "resource" ? (r.ref ? `A ${r.amb}<br>F ${r.fire}` : `${r.units} units`) : `H ${r.H.toFixed(2)}<br>P ${Math.round(r.P)}`;
    return { id: r.id, idx: r.idx, node: r.node, short: r.short, fill, fillOpacity: .5, sub, title: `${r.name}: H ${r.H.toFixed(2)} (${hzTxt(r.hz)}), P ${Math.round(r.P)} (${r.cat}), ${r.ref ? r.amb + " ambulances, " + r.fire + " fire brigades (estimated, illustrative)" : r.units + " units needed"}` };
  });
  const callouts = [], flagged = [];
  if (ref) {
    failed.forEach(id => callouts.push({ link: id, kind: "bad", text: "Bridge 1", tag: "FAILED (T+30)", cls: "" }));
    Object.keys(lfr).filter(id => /^bridge/.test(id) && !failed.includes(id) && lfr[id] >= thr).forEach(id => { flagged.push(id); if (id === "bridge_2") callouts.push({ link: id, kind: "amb", text: "Bridge 2", tag: `RISK ${(lfr[id] * 100).toFixed(1)}% (T+90)`, cls: "up" }); });
  } else {
    failed.forEach((id, i) => { if (/^bridge/.test(id)) callouts.push({ link: id, kind: "bad", text: bnm(id), tag: "FAILED", cls: i ? "up" : "" }); });
    const nx = mlNextFailure(mlRoadRows(sn), sn);
    if (nx && ML.roads && /^bridge/.test(nx.id)) { flagged.push(nx.id); callouts.push({ link: nx.id, kind: "amb", text: bnm(nx.id), tag: `RISK ${(nx.risk * 100).toFixed(0)}% predicted`, cls: "up" }); }
  }
  const legendNodes = () => [...(ref ? mlRefLegend() : mlLegend()),
    h("div", {}, h("i", { class: "sw", style: "border-color:#D43F3A;border-top-style:dashed" }), "Confirmed failure"), h("div", {}, h("i", { class: "tri" }), "Predicted risk")];
  const o = { side: true, zones, sel: ML.sel, onZone: id => { ML.sel = id; render(); }, closed: failed, fresh: ref ? [] : newlyFailed(sn), flagged, routes: [], callouts, legendNodes, legendEl: h("div", { class: "gis-legend side" }) };
  initMap(); GIS.pending = o;
  return h("section", { class: "card mlp mlmap" }, h("div", { class: "pad" }, h("div", { class: "mlmh" }, h("h3", { class: "dct" }, "Predicted Situation Map"), seg),
    h("div", { class: "mapbody2" }, h("div", { class: "mapcol2" }, GIS.div, GIS.noteEl, o.legendEl))));
}
'''
sub1("function mlLegend() {", FN + "function mlLegend() {", "insert fn")

# C. use it in both modes
pat = re.compile(r'  initMap\(\); GIS\.pending = mlMapOpts\((s|fs), m\);\n  const mapP = h\("section", \{ class: "card mlp mlmap" \}.*?mlLegend2\(\)\)\)\)\);\n', re.S)
ms = pat.findall(s); assert len(ms) == 2, len(ms)
s = pat.sub(lambda mo: f"  const mapP = mlBridgeMap(seg, {mo.group(1)}, m);\n", s)

# D. CSS: reuse the Bridge map rules (body.br ...) for the ML tab, plus ML-specific sizing
css_blocks = "".join(re.findall(r"<style>(.*?)</style>", s, re.S))
KEEP = re.compile(r"mapcol2|\.gis|leaflet|\.zlab|\.hosp|\.depb|\.bcall|\.rtl|\.pm\b|\.xm\b|\.zm\b")
clone = []
for m_ in re.finditer(r"([^{}@]+)\{([^{}]*)\}", css_blocks):
    sels = [x.strip() for x in m_.group(1).split(",")]
    keep = [x.replace("body.br ", "body.mltab ", 1) for x in sels if x.startswith("body.br ") and KEEP.search(x)]
    if keep: clone.append(",".join(keep) + "{" + m_.group(2) + "}")
CSS = "\n/* ML map = Bridge map renderer: Bridge map rules re-scoped to the ML tab */\n" + "\n".join(clone) + """
.mlmap .mapbody2{flex:1;min-height:0;position:relative}.mlmap .mapcol2{position:absolute;inset:0;min-height:0;height:auto}
.mlmap .mapcol2 .gis-legend{width:auto;min-width:112px;max-width:150px;padding:4px 6px;font-size:9.5px;line-height:1.2;top:64px!important;right:10px!important;max-height:calc(100% - 70px);overflow:hidden}
.mlmap .mapcol2 .gis-legend b{font-size:10.5px;margin-bottom:2px}.mlmap .mapcol2 .gis-legend>div{margin:1px 0;gap:5px;white-space:nowrap}
.mlmap .mapcol2 .dot{width:16px;height:10px;border-radius:3px;flex:none;border:1px solid rgba(15,39,71,.25)}
.mlmap .mapcol2 .sw{width:18px;border-top:2px solid;flex:none}
.mlmap .mapcol2 .tri{width:0;height:0;border-left:6px solid transparent;border-right:6px solid transparent;border-bottom:10px solid #E3A21A;flex:none;margin:0 3px}
.mlmap .mapcol2 .zlab span{line-height:1.05}
"""
k = s.rindex("</style>"); s = s[:k] + CSS + s[k:]
open(a.out, "w", encoding="utf-8").write(s); print("written", a.out, "cloned css rules:", len(clone))
