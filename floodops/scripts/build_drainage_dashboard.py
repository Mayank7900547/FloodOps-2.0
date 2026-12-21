"""Build the standalone Drainage Simulation dashboard (one HTML file).

The Python model (floodops.drainage.model + scenario_config.json) produces every number; this script embeds its outputs
and the map geometry, plus Leaflet, into dashboard/drainage_template.html.  The page only displays them.

    PYTHONPATH=src python scripts/build_drainage_dashboard.py [--out FloodOps_Drainage_Simulation.html]
"""
import argparse, json, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from floodops.drainage import payload as P


def px_to_rem(text: str) -> str:
    """Authoring units are px at the reference size 1672 x 941; every Npx becomes N/10 rem so the page scales with the window."""
    return re.sub(r"(-?\d*\.?\d+)px", lambda m: ("%g" % round(float(m.group(1)) / 10, 4)) + "rem", text)


def build_html(payload: dict | None = None) -> str:
    payload = payload or P.build_payload()
    tpl = (ROOT / "dashboard" / "drainage_template.html").read_text(encoding="utf-8")
    vend = ROOT / "dashboard" / "vendor"
    css = (vend / "leaflet.css").read_text(encoding="utf-8"); js = (vend / "leaflet.js").read_text(encoding="utf-8")
    app = (ROOT / "dashboard" / "drainage_app.js").read_text(encoding="utf-8")
    head, rest = tpl.split("<style>/*__LEAFLET_CSS__*/</style>", 1)
    own_css, rest = rest.split("</style>", 1)                     # first remaining <style> is the dashboard's own
    own_css = own_css.replace("<style>", "", 1)
    data = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    out = head + "<style>" + css + "</style>\n<style>" + px_to_rem(own_css) + "</style>" + px_to_rem(rest)
    out = out.replace("/*__DATA__*/", data).replace("/*__LEAFLET_JS__*/", js.replace("</script", "<\\/script")).replace("/*__APP_JS__*/", px_to_rem(app).replace("</script", "<\\/script"))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("out", nargs="?", default="FloodOps_Drainage_Simulation.html"); a = ap.parse_args()
    html = build_html(); Path(a.out).write_text(html, encoding="utf-8"); print(f"wrote {a.out} ({len(html) // 1024} KB)")
