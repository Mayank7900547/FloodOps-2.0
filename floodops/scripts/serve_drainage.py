"""Local server for the standalone Drainage Simulation.  Every Run Simulation click is answered by the Python model.

    PYTHONPATH=src python scripts/serve_drainage.py [--port 8766]      then open http://127.0.0.1:8766

GET /            the dashboard (built from the model on start)
GET /api/run?scenario=N   model output for scenario N, always computed from the baseline
POST /api/event  appends run / reset events to drainage_events.jsonl (versioned flood-state outputs, for later integration)
"""
import argparse, json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "scripts"))
from floodops.drainage import payload as P
from build_drainage_dashboard import build_html


def make_handler(html: str, event_log: Path):
    class H(BaseHTTPRequestHandler):
        def _send(self, code, body, ctype):
            b = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(b)
        def do_GET(self):
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"): return self._send(200, html, "text/html; charset=utf-8")
            if u.path == "/api/health": return self._send(200, '{"ok":true}', "application/json")
            if u.path == "/api/run":
                try: sid = int(parse_qs(u.query).get("scenario", [""])[0]); return self._send(200, json.dumps({**P.result_for(sid), "source": "live"}), "application/json")
                except (ValueError, IndexError): return self._send(400, '{"error":"scenario must be 0..4"}', "application/json")
            self._send(404, "not found", "text/plain")
        def do_POST(self):
            if urlparse(self.path).path != "/api/event": return self._send(404, "not found", "text/plain")
            n = int(self.headers.get("Content-Length") or 0)
            try: ev = json.loads(self.rfile.read(n))
            except ValueError: return self._send(400, '{"error":"bad json"}', "application/json")
            with open(event_log, "a", encoding="utf-8") as f: f.write(json.dumps(ev) + "\n")
            self._send(204, b"", "text/plain")
        def log_message(self, *a): pass
    return H


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--port", type=int, default=8766); a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(build_html(), Path("drainage_events.jsonl")))
    print(f"FloodOps Drainage Simulation (standalone, synthetic) at http://127.0.0.1:{a.port}  - Ctrl+C to stop"); srv.serve_forever()
