"""Build the single-file dashboard: dashboard/index.html (SYNTHETIC data, real engines).

Runs the ML engines, the adaptation engine and the optimization engine for the scripted incident stories, then embeds the result
(plus the vendored Leaflet map library and the bundled OpenStreetMap roads) into dashboard/dashboard_template.html.
Usage: PYTHONPATH=src python3 scripts/build_dashboard.py [output.html]"""
import json
import pathlib
import re
import sys

from floodops.stage4 import story

ROOT = pathlib.Path(__file__).resolve().parents[1]
DASH = ROOT / "dashboard"


def embed_json(data: dict) -> str:
    """JSON that is safe inside a <script> element (no early </script>, no U+2028/2029 line terminators)."""
    return json.dumps(data, separators=(",", ":"), allow_nan=False).replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def leaflet_css() -> str:
    css = (DASH / "vendor" / "leaflet.css").read_text()
    return re.sub(r"url\((?:\"|')?images/[^)]*\)", "none", css)           # the sprite images are not bundled; the page draws its own icons


def build(data: dict | None = None) -> str:
    data = data if data is not None else story.build_dashboard_data()
    html = (DASH / "dashboard_template.html").read_text()
    for marker in ("/*__DATA__*/", "/*__LEAFLET_CSS__*/", "/*__LEAFLET_JS__*/"):
        assert html.count(marker) == 1, marker
    js = (DASH / "vendor" / "leaflet.js").read_text().replace("</script", "<\\/script")
    return html.replace("/*__LEAFLET_CSS__*/", leaflet_css()).replace("/*__LEAFLET_JS__*/", js).replace("/*__DATA__*/", embed_json(data))


if __name__ == "__main__":
    out = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else DASH / "index.html"
    out.write_text(build())
    print("wrote", out, f"({out.stat().st_size // 1024} KB)")
