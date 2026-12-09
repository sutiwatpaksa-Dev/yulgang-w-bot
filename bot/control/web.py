"""The panel's web server: stdlib only, bound to 127.0.0.1, exact-match routes, no file reading by path.

Checks on every request: Host must be a loopback name with our port (DNS rebinding), Origin (when sent)
must be our own. POSTs also need the random per-start token (header X-YG-Token, embedded in the served
page), a JSON content type and a body of at most 1 KB. There are no CORS headers and OPTIONS is 405.
"""
from __future__ import annotations

import json
import re
import secrets
from collections import namedtuple
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

MAX_BODY = 1024
LOG_DEFAULT_N = 40
LOG_MAX_N = 200
TOKEN_PLACEHOLDER = "__YG_TOKEN__"
HOST = "127.0.0.1"
CSP = "default-src 'self'; img-src 'self'"

Route = namedtuple("Route", "name index action")
_STATIC = {"/app.js": ("app.js", "application/javascript; charset=utf-8"),
           "/app.css": ("app.css", "text/css; charset=utf-8")}
_RE_LOG = re.compile(r"/api/log/(\d{1,3})")
_RE_PREVIEW = re.compile(r"/api/preview/(\d{1,3})\.jpg")
_RE_CAPTURE = re.compile(r"/api/capture/(\d{1,3})/latest")
_RE_ACTION = re.compile(r"/api/instances/(\d{1,3})/(start|stop|restart)")


def new_token() -> str:
    return secrets.token_urlsafe(32)


def check_host(host_header, port: int) -> bool:
    return host_header in (f"127.0.0.1:{port}", f"localhost:{port}")


def check_origin(origin, port: int) -> bool:
    if origin is None:
        return True
    return origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")


def route(method: str, target: str):
    """Exact-match routing; None for anything unknown (including every path trick)."""
    path, _, _query = target.partition("?")
    if method == "GET":
        if path == "/":
            return Route("index", None, None)
        if path in _STATIC:
            return Route("static", None, path)
        if path == "/healthz":
            return Route("healthz", None, None)
        if path == "/api/state":
            return Route("state", None, None)
        if path == "/api/add_screen/options":
            return Route("add_options", None, None)
        for rx, name in ((_RE_LOG, "log"), (_RE_PREVIEW, "preview"), (_RE_CAPTURE, "capture")):
            m = rx.fullmatch(path)
            if m:
                return Route(name, int(m.group(1)), None)
    elif method == "POST":
        if path == "/api/stop_all":
            return Route("stop_all", None, "stop_all")
        if path == "/api/add_screen":
            return Route("add_screen", None, "add_screen")
        if path == "/api/start_all":
            return Route("start_all", None, "start_all")
        if path == "/api/clear_abort":
            return Route("clear_abort", None, "clear_abort")
        m = _RE_ACTION.fullmatch(path)
        if m:
            return Route("instance_action", int(m.group(1)), m.group(2))
    return None


class _Handler(BaseHTTPRequestHandler):
    server_version = "YGControl"
    sys_version = ""

    def log_message(self, fmt, *args):  # no access log: nothing about the panel goes to a console
        pass

    # ---- output ---------------------------------------------------------------------------------
    def _send(self, status: int, body: bytes = b"", ctype: str = "text/plain; charset=utf-8") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, obj) -> None:
        self._send(status, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

    # ---- common checks ---------------------------------------------------------------------------
    def _port(self) -> int:
        return self.server.server_address[1]

    def _guard(self) -> bool:
        self._reject = None
        if not check_host(self.headers.get("Host"), self._port()):
            self._reject = "host"
            self._send(403, b"forbidden")
            return False
        if not check_origin(self.headers.get("Origin"), self._port()):
            self._reject = "origin"
            self._send(403, b"forbidden")
            return False
        return True

    def _audit(self, outcome: str, reason, r=None, body=None) -> None:
        """Who asked the panel to do what, and what happened (accepted / refused / rejected).
        Never the token or the body text; a failing sink never breaks the request."""
        try:
            ua = "".join(c if c.isprintable() else " " for c in (self.headers.get("User-Agent") or ""))
            rec = {"outcome": outcome, "reason": reason,
                   "action": getattr(r, "action", None) if r else None,
                   "index": getattr(r, "index", None) if r else None,
                   "mode": body.get("mode") if isinstance(body, dict) else None,
                   "confirm_main": bool(isinstance(body, dict) and body.get("confirm_main") is True),
                   "peer": f"{self.client_address[0]}:{self.client_address[1]}",
                   "origin": self.headers.get("Origin"), "ua": " ".join(ua.split())[:120]}
            self.server.audit(rec)
        except Exception:
            pass

    # ---- methods ---------------------------------------------------------------------------------
    def do_OPTIONS(self):
        if self._guard():
            self._send(405, b"method not allowed")

    def do_GET(self):
        if not self._guard():
            return
        r = route("GET", self.path)
        if r is None:
            return self._send(404, b"not found")
        srv = self.server
        if r.index is not None and not srv.service.is_allowed(r.index):
            return self._send(403, b"forbidden")
        if r.name == "healthz":
            return self._send(200, b"ok")
        if r.name == "index":
            return self._send(200, srv.index_html, "text/html; charset=utf-8")
        if r.name == "static":
            body, ctype = srv.static[r.action]
            return self._send(200, body, ctype)
        if r.name == "state":
            return self._json(200, srv.service.state())
        if r.name == "add_options":
            return self._json(200, srv.service.add_options())
        if r.name == "log":
            q = parse_qs(self.path.partition("?")[2])
            try:
                n = int(q.get("n", [LOG_DEFAULT_N])[0])
            except ValueError:
                n = LOG_DEFAULT_N
            n = max(1, min(n, LOG_MAX_N))
            return self._json(200, {"lines": srv.service.log_tail(r.index, n)})
        if r.name == "preview":
            jpg = srv.preview.get(r.index)
            if not jpg:
                return self._send(404, b"no image")
            return self._send(200, jpg, "image/jpeg")
        if r.name == "capture":
            p = srv.service.capture_path(r.index)
            try:
                data = p.read_bytes() if p is not None else None
            except OSError:
                data = None
            if data is None:
                return self._send(404, b"no capture")
            return self._send(200, data, "image/png")
        return self._send(404, b"not found")

    def do_POST(self):
        if not self._guard():
            self._audit("rejected", self._reject, route("POST", self.path))
            return
        r = route("POST", self.path)
        if r is None:
            return self._send(404, b"not found")
        srv = self.server
        sent = (self.headers.get("X-YG-Token") or "").encode("utf-8", "replace")
        if not secrets.compare_digest(sent, srv.token.encode("utf-8")):
            self._audit("rejected", "token", r)     # e.g. a button pressed in a page from before a panel restart
            return self._send(403, b"forbidden")
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            self._audit("rejected", "content-type", r)
            return self._send(415, b"json only")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._send(400, b"bad length")
        if length < 0:
            return self._send(400, b"bad length")
        if length > MAX_BODY:
            try:
                self.rfile.read(min(length, 65536))  # drain so the client can read our answer
            except OSError:
                pass
            return self._send(413, b"body too large")
        if r.index is not None and not srv.service.is_allowed(r.index):
            self._audit("rejected", "not_allowed", r)
            return self._send(403, b"forbidden")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self._send(400, b"bad json")
        if not isinstance(body, dict):
            return self._send(400, b"bad json")
        if r.name == "add_screen":
            ok, reason = srv.service.add_screen(body)
            self._audit("accepted" if ok else "refused", None if ok else reason, r)
            if ok:
                return self._json(200, {"ok": True})
            return self._json(409, {"ok": False, "reason": reason})
        cmd = {"action": r.action}
        if r.index is not None:
            cmd.update(index=r.index, mode=body.get("mode"),
                       confirm_main=body.get("confirm_main") is True)
            if "tasks" in body:
                cmd["tasks"] = body["tasks"]  # D52: validated by preflight (names + bools)
        ok, reason = srv.service.submit(cmd)
        self._audit("accepted" if ok else "refused", None if ok else reason, r, body)
        if ok:
            return self._json(200, {"ok": True})
        return self._json(403 if reason == "not_allowed" else 409, {"ok": False, "reason": reason})


class PanelServer(ThreadingHTTPServer):
    daemon_threads = True


def make_server(service, preview, token: str, port: int, static_dir, audit=None) -> PanelServer:
    d = Path(static_dir)
    html = (d / "index.html").read_text(encoding="utf-8").replace(TOKEN_PLACEHOLDER, token)
    static = {}
    for _path, (name, ctype) in _STATIC.items():
        static[_path] = ((d / name).read_bytes(), ctype)
    server = PanelServer((HOST, port), _Handler)
    server.service = service
    server.preview = preview
    server.token = token
    server.audit = audit or (lambda rec: None)   # sink for the command audit trail (cli wires it)
    server.index_html = html.encode("utf-8")
    server.static = static
    return server
