"""Local dashboard app: serves the dashboard and runs the REAL what-if engine for scenarios typed on the page (SYNTHETIC / hypothetical).

  GET  /            the dashboard (built on start)
  GET  /api/health  {"ok": true}
  POST /api/whatif  {"scenario": {...}, "before": {...} | null} -> {"result": ..., "change": ... | null}; 400 {"error": ...} on bad input
Binds to 127.0.0.1 only. Usage: PYTHONPATH=src python3 scripts/serve_dashboard.py [--port 8765]"""
import argparse
import json
import pathlib
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from floodops.stage4 import fleetplan as FP       # noqa: E402
from floodops.stage4 import whatif as WI          # noqa: E402
import build_dashboard                              # noqa: E402

MAX_BODY = 100_000


def run_whatif(payload: dict) -> dict:
    """Pure function behind POST /api/whatif (also used by the tests). Raises WI.ScenarioError on invalid input."""
    if not isinstance(payload, dict) or not isinstance(payload.get("scenario"), dict):
        raise WI.ScenarioError("the request must be an object with a 'scenario'")
    result = WI.solve_whatif(WI.from_dict(payload["scenario"]))
    change = None
    if payload.get("before") is not None:
        if not isinstance(payload["before"], dict):
            raise WI.ScenarioError("'before' must be a scenario object")
        change = WI.what_changed(WI.solve_whatif(WI.from_dict(payload["before"])), result)
    return {"result": result.as_dict(), "change": change}


def run_allocate(payload: dict) -> dict:
    """Pure function behind POST /api/allocate (also used by the tests). Raises FP.ScenarioError on invalid input."""
    if not isinstance(payload, dict) or not isinstance(payload.get("scenario"), dict):
        raise FP.ScenarioError("the request must be an object with a 'scenario'")
    result = FP.solve(FP.from_dict(payload["scenario"]))
    change = None
    if payload.get("before") is not None:
        if not isinstance(payload["before"], dict):
            raise FP.ScenarioError("'before' must be a scenario object")
        change = FP.what_changed(FP.solve(FP.from_dict(payload["before"])), result)
    return {"result": result, "change": change}


def make_handler(page: bytes):
    class H(BaseHTTPRequestHandler):
        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code, obj):
            self._send(code, json.dumps(obj).encode())

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send(200, page, "text/html; charset=utf-8")
            elif self.path == "/api/health":
                self._json(200, {"ok": True})
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self):
            run = {"/api/whatif": run_whatif, "/api/allocate": run_allocate}.get(self.path)
            if run is None:
                return self._json(404, {"error": "not found"})
            try:
                n = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self._json(400, {"error": "bad Content-Length"})
            if n <= 0 or n > MAX_BODY:
                return self._json(400, {"error": f"the request body must be between 1 and {MAX_BODY} bytes"})
            try:
                payload = json.loads(self.rfile.read(n))
                self._json(200, run(payload))
            except (json.JSONDecodeError, UnicodeDecodeError):
                self._json(400, {"error": "the request body is not valid JSON"})
            except (WI.ScenarioError, FP.ScenarioError) as e:
                self._json(400, {"error": str(e)})

        def log_message(self, *a):
            pass
    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    port = ap.parse_args().port
    print("Building the dashboard from the real engines (takes a few seconds)...")
    page = build_dashboard.build().encode()
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(page))
    print(f"Open http://127.0.0.1:{port}/   (Ctrl+C to stop). Simulated data only.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
