#!/usr/bin/env python3
"""Shared scenario service for the FloodOps dashboard (stdlib only).

One authoritative scenario per server: scenario id, story, playback position (the event index), the canonical event clock,
operator records and an append-only event history. Every open tab / module reads and follows it, so a reload or a second
window reconstructs the same state instead of restarting.

  python dashboard/scenario_server.py --html FloodOps_Dashboard_final.html --port 8765
  GET  /                              the dashboard
  GET  /api/scenario/state            current shared state
  POST /api/scenario/state            {client, base_version, story, pb, clock, operator}; 409 + current state if base_version is stale
  GET  /api/scenario/stream           server-sent events: every accepted state
  GET  /api/scenario/history          append-only history (story / position / operator changes)
  GET  /api/scenario/timeline?story=  the canonical event times the server accepts as a clock
  POST /api/scenario/reset            new scenario id, back to the start
Not provided: /api/health and /api/allocate (the optional live Resource Allocation run lives in the existing serve_dashboard.py).
The service stores positions and decisions; it never confirms a failure and never deploys: deployment stays an operator record.
"""
import argparse, json, os, queue, re, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

MAX_OPERATOR, MAX_HISTORY = 200, 5000


class Store:
    def __init__(self, html_path, state_path=None):
        self.html_path, self.state_path = html_path, state_path
        s = open(html_path, encoding="utf-8").read()
        D = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', s, re.S).group(1))
        self.html = s.encode("utf-8")
        self.clocks = {}
        for name, st in D["stories"].items():
            last = st["snapshots"][-1]["bridge"]
            times = {e["time"] for e in last["timeline"]} | set(last.get("step_clock") or [])
            self.clocks[name] = times
        self.lock, self.subs = threading.RLock(), []
        self.state, self.history = None, []
        self._load() or self._new()

    def _new(self):
        self.state = dict(scenario_id=uuid.uuid4().hex[:12], version=1, story=sorted(self.clocks)[-1] if "prepared" not in self.clocks else "prepared",
                          pb=-1, clock=None, operator=[], updated_by=None, updated_at=time.time())
        self.history = []; self._save()

    def _load(self):
        if not self.state_path or not os.path.exists(self.state_path): return False
        try:
            d = json.load(open(self.state_path, encoding="utf-8")); self.state, self.history = d["state"], d["history"]
            return self.state["story"] in self.clocks
        except Exception:
            return False

    def _save(self):
        if self.state_path:
            tmp = self.state_path + ".tmp"; json.dump(dict(state=self.state, history=self.history), open(tmp, "w", encoding="utf-8")); os.replace(tmp, self.state_path)

    def get(self):
        with self.lock: return dict(self.state)

    def update(self, req):
        """Return (http_status, state_or_error)."""
        with self.lock:
            story, pb, clock, op = req.get("story"), req.get("pb"), req.get("clock"), req.get("operator", [])
            if story not in self.clocks: return 400, {"error": "unknown story"}
            if not isinstance(pb, int) or isinstance(pb, bool) or not -1 <= pb < 200: return 400, {"error": "pb must be an integer event index"}
            if clock is not None and clock not in self.clocks[story]: return 400, {"error": "clock is not a canonical event time of this story"}
            if (pb == -1) != (clock is None): return 400, {"error": "clock must be null exactly when the story has not started"}
            if not isinstance(op, list) or len(op) > MAX_OPERATOR or any(not isinstance(o, dict) or o.get("story") not in self.clocks or not isinstance(o.get("kind"), str) or len(json.dumps(o)) > 2000 for o in op):
                return 400, {"error": "invalid operator records"}
            if req.get("base_version") != self.state["version"]: return 409, dict(self.state)
            old = self.state; client = str(req.get("client") or "")[:40]
            kinds = [k for k, ch in (("story", story != old["story"]), ("position", pb != old["pb"]), ("operator", op != old["operator"])) if ch]
            if not kinds: return 200, dict(old)
            self.state = dict(old, story=story, pb=pb, clock=clock, operator=op, version=old["version"] + 1, updated_by=client, updated_at=time.time())
            for k in kinds:
                self.history.append(dict(seq=len(self.history) + 1, ts=self.state["updated_at"], client=client, kind=k, story=story, pb=pb, clock=clock, version=self.state["version"]))
            del self.history[:-MAX_HISTORY]; self._save(); self._publish()
            return 200, dict(self.state)

    def reset(self):
        with self.lock:
            v = self.state["version"]; self._new(); self.state["version"] = v + 1; self._save(); self._publish(); return dict(self.state)

    def _publish(self):
        msg = json.dumps(self.state)
        for q in list(self.subs): q.put(msg)


def make_handler(store):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *a): pass
        def _json(self, code, obj):
            b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(b)
        def do_GET(self):
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(store.html))); self.end_headers(); self.wfile.write(store.html)
            elif u.path == "/api/scenario/state": self._json(200, store.get())
            elif u.path == "/api/scenario/history": self._json(200, store.history)
            elif u.path == "/api/scenario/timeline":
                st = parse_qs(u.query).get("story", [store.get()["story"]])[0]
                self._json(200, sorted(store.clocks[st])) if st in store.clocks else self._json(404, {"error": "unknown story"})
            elif u.path == "/api/scenario/stream":
                q = queue.Queue(); store.subs.append(q)
                self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-store"); self.send_header("Connection", "keep-alive"); self.end_headers()
                try:
                    self.wfile.write(b": connected\n\n"); self.wfile.flush()
                    while True:
                        try: self.wfile.write(f"data: {q.get(timeout=15)}\n\n".encode())
                        except queue.Empty: self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError): pass
                finally: store.subs.remove(q)
            else: self._json(404, {"error": "not found"})
        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > 400_000: return self._json(413, {"error": "too large"})
            try: body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError: return self._json(400, {"error": "invalid JSON"})
            if self.path == "/api/scenario/state": code, out = store.update(body); self._json(code, out)
            elif self.path == "/api/scenario/reset": self._json(200, store.reset())
            else: self._json(404, {"error": "not found"})
    return H


def serve(html, port=8765, state=None, host="127.0.0.1"):
    store = Store(html, state); srv = ThreadingHTTPServer((host, port), make_handler(store)); srv.daemon_threads = True; return srv, store


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--html", required=True); ap.add_argument("--port", type=int, default=8765); ap.add_argument("--state", default=None, help="JSON file to persist the scenario across restarts")
    a = ap.parse_args(); srv, _ = serve(a.html, a.port, a.state); print(f"FloodOps shared scenario service on http://127.0.0.1:{a.port}/"); srv.serve_forever()
