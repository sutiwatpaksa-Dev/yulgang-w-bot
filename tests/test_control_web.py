"""bot.control.web: pure helpers + a real server on port 0 with a fake service."""
import http.client
import json
import threading
from pathlib import Path

import pytest

from bot.control import web

TOKEN = "tok-123"
REAL_STATIC = Path(web.__file__).parent / "static"


# ---- pure helpers ---------------------------------------------------------------------------------

def test_check_host():
    assert web.check_host("127.0.0.1:8765", 8765)
    assert web.check_host("localhost:8765", 8765)
    for bad in (None, "", "evil.com", "evil.com:8765", "127.0.0.1", "127.0.0.1:1", "localhost",
                "127.0.0.1:8765.evil.com", "[::1]:8765", "0.0.0.0:8765"):
        assert not web.check_host(bad, 8765)


def test_check_origin():
    assert web.check_origin(None, 8765)  # absent is fine (same-origin GET / non-browser client)
    assert web.check_origin("http://127.0.0.1:8765", 8765)
    assert web.check_origin("http://localhost:8765", 8765)
    for bad in ("http://evil.com", "http://127.0.0.1:9", "https://127.0.0.1:8765", "null", ""):
        assert not web.check_origin(bad, 8765)


def test_route_table():
    r = web.route
    assert r("GET", "/").name == "index"
    assert r("GET", "/app.js").name == "static"
    assert r("GET", "/healthz").name == "healthz"
    assert r("GET", "/api/state").name == "state"
    assert (r("GET", "/api/log/2").name, r("GET", "/api/log/2").index) == ("log", 2)
    assert r("GET", "/api/log/2?n=5").index == 2
    assert r("GET", "/api/preview/2.jpg").name == "preview"
    assert r("GET", "/api/capture/2/latest").name == "capture"
    p = r("POST", "/api/instances/2/start")
    assert (p.name, p.index, p.action) == ("instance_action", 2, "start")
    assert r("POST", "/api/stop_all").name == "stop_all"
    assert r("POST", "/api/start_all").name == "start_all"
    assert r("GET", "/api/start_all") is None
    assert r("POST", "/api/clear_abort").name == "clear_abort"
    for m, path in [("GET", "/../etc/passwd"), ("GET", "/static/../x"), ("GET", "/app.js/"),
                    ("GET", "//app.js"), ("GET", "/api/log/x"), ("GET", "/api/log/2/3"),
                    ("POST", "/api/instances/2/delete"), ("GET", "/api/instances/2/start"),
                    ("POST", "/api/state"), ("GET", "/%2e%2e/x"), ("GET", "/api/log/-1"),
                    ("DELETE", "/")]:
        assert r(m, path) is None, (m, path)


# ---- fakes ----------------------------------------------------------------------------------------------

class FakeService:
    def __init__(self, tmp):
        self.cmds = []
        self.reply = (True, None)
        self.png = tmp / "cap.png"
        self.png.write_bytes(b"\x89PNG-fake")
        self.has_capture = True

    def state(self):
        return {"machine_id": "pc1", "instances": [{"index": 2}]}

    def submit(self, cmd):
        self.cmds.append(cmd)
        return self.reply

    def is_allowed(self, i):
        return i in (0, 2)

    def add_options(self):
        return {"serials": ["S1"], "bot_configs": [], "next_index": 11}

    def add_screen(self, body):
        self.cmds.append({"action": "add_screen", "body": body})
        return self.reply

    def log_tail(self, i, n):
        return [f"line{k}" for k in range(min(n, 3))]

    def capture_path(self, i):
        return self.png if self.has_capture else None


class FakePreview:
    def __init__(self):
        self.image = b"\xff\xd8jpg"
        self.calls = []

    def get(self, i):
        self.calls.append(i)
        return self.image


@pytest.fixture
def srv(tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<html><meta content='__YG_TOKEN__'></html>", encoding="utf-8")
    (static / "app.js").write_text("// js", encoding="utf-8")
    (static / "app.css").write_text("/* css */", encoding="utf-8")
    svc, prev = FakeService(tmp_path), FakePreview()
    server = web.make_server(svc, prev, TOKEN, 0, static)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    server.svc, server.prev = svc, prev
    server.port = server.server_address[1]
    yield server
    server.shutdown()
    server.server_close()


def req(server, method, path, body=None, headers=None, host=None, token=True, ctype=True,
        raw=None):
    h = {"Host": host or f"127.0.0.1:{server.port}"}
    if method == "POST":
        if token is True:
            h["X-YG-Token"] = TOKEN
        elif token:
            h["X-YG-Token"] = token
        if ctype:
            h["Content-Type"] = "application/json"
    h.update(headers or {})
    c = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else b"")
    if method == "POST":
        h["Content-Length"] = str(len(data))
    for k, v in h.items():
        c.putheader(k, v)
    c.endheaders()
    if data and method == "POST":
        c.send(data)
    r = c.getresponse()
    out = r.read()
    c.close()
    return r, out


def post(server, path, body=None, **kw):
    return req(server, "POST", path, body if body is not None else {}, **kw)


# ---- audit trail: who asked the panel to do what (added after the unexplained "main started" case) ----

def _audited(srv):
    srv.audit_log = []
    srv.audit = srv.audit_log.append
    return srv.audit_log


def test_an_accepted_start_is_audited_with_who_asked(srv):
    log = _audited(srv)
    r, _ = post(srv, "/api/instances/2/start", {"mode": "quest", "confirm_main": False},
                headers={"User-Agent": "Mozilla/5.0 test\x00\x01agent", "Origin": f"http://127.0.0.1:{srv.port}"})
    assert r.status == 200
    (rec,) = log
    assert (rec["outcome"], rec["action"], rec["index"], rec["mode"]) == ("accepted", "start", 2, "quest")
    assert rec["confirm_main"] is False and rec["peer"].startswith("127.0.0.1")
    assert rec["origin"] == f"http://127.0.0.1:{srv.port}"
    assert "\x00" not in rec["ua"] and rec["ua"].startswith("Mozilla/5.0 test")


def test_a_start_the_service_refuses_is_audited_as_refused(srv):
    log = _audited(srv)
    srv.svc.reply = (False, "low_ram")
    post(srv, "/api/instances/0/start", {"confirm_main": True})
    (rec,) = log
    assert (rec["outcome"], rec["reason"], rec["index"], rec["confirm_main"]) == ("refused", "low_ram", 0, True)


def test_a_wrong_token_is_audited_as_rejected_and_nothing_reaches_the_service(srv):
    log = _audited(srv)
    r, _ = post(srv, "/api/instances/2/start", {}, token="stale-token-from-an-old-page")
    assert r.status == 403 and srv.svc.cmds == []
    (rec,) = log
    assert (rec["outcome"], rec["reason"], rec["action"], rec["index"]) == ("rejected", "token", "start", 2)
    assert "stale-token" not in json.dumps(rec)          # the secret itself is never written


def test_a_bad_host_or_origin_post_is_audited_as_rejected(srv):
    log = _audited(srv)
    post(srv, "/api/stop_all", {}, host="evil.com:80")
    post(srv, "/api/stop_all", {}, headers={"Origin": "http://evil.com"})
    assert [(r["outcome"], r["reason"]) for r in log] == [("rejected", "host"), ("rejected", "origin")]


def test_a_failing_audit_sink_never_breaks_the_request(srv):
    def boom(rec):
        raise RuntimeError("disk full")
    srv.audit = boom
    r, _ = post(srv, "/api/instances/2/start", {})
    assert r.status == 200 and len(srv.svc.cmds) == 1


# ---- GET ------------------------------------------------------------------------------------------------

def test_healthz_and_static_and_headers(srv):
    r, b = req(srv, "GET", "/healthz")
    assert (r.status, b) == (200, b"ok")
    r, b = req(srv, "GET", "/")
    assert r.status == 200 and TOKEN.encode() in b and b"__YG_TOKEN__" not in b
    assert r.getheader("Content-Type").startswith("text/html")
    assert r.getheader("Content-Security-Policy") == "default-src 'self'; img-src 'self'"
    assert r.getheader("X-Content-Type-Options") == "nosniff"
    assert "no-store" in r.getheader("Cache-Control")
    assert r.getheader("Access-Control-Allow-Origin") is None
    r, b = req(srv, "GET", "/app.js")
    assert r.status == 200 and "javascript" in r.getheader("Content-Type")
    r, b = req(srv, "GET", "/app.css")
    assert r.status == 200 and "css" in r.getheader("Content-Type")


def test_state_log_preview_capture(srv):
    r, b = req(srv, "GET", "/api/state")
    assert r.status == 200 and json.loads(b)["machine_id"] == "pc1"
    assert r.getheader("Content-Type").startswith("application/json")
    r, b = req(srv, "GET", "/api/log/2?n=2")
    assert json.loads(b) == {"lines": ["line0", "line1"]}
    r, b = req(srv, "GET", "/api/log/2?n=99999")
    assert len(json.loads(b)["lines"]) == 3
    r, b = req(srv, "GET", "/api/log/2?n=abc")
    assert r.status == 200
    r, b = req(srv, "GET", "/api/preview/2.jpg")
    assert (r.status, b) == (200, b"\xff\xd8jpg") and r.getheader("Content-Type") == "image/jpeg"
    srv.prev.image = None
    assert req(srv, "GET", "/api/preview/2.jpg")[0].status == 404
    r, b = req(srv, "GET", "/api/capture/2/latest")
    assert (r.status, b) == (200, b"\x89PNG-fake") and r.getheader("Content-Type") == "image/png"
    srv.svc.has_capture = False
    assert req(srv, "GET", "/api/capture/2/latest")[0].status == 404


def test_log_n_is_capped_at_200(srv):
    seen = []
    srv.svc.log_tail = lambda i, n: seen.append(n) or []
    req(srv, "GET", "/api/log/2?n=5000")
    req(srv, "GET", "/api/log/2")
    assert seen == [200, 40]


def test_unknown_index_is_403(srv):
    for path in ("/api/log/9", "/api/preview/9.jpg", "/api/capture/9/latest"):
        assert req(srv, "GET", path)[0].status == 403
    assert srv.prev.calls == []


@pytest.mark.parametrize("path", ["/../etc/passwd", "/app.js/", "/static/app.js",
                                  "/%2e%2e/app.js", "/nope", "/api/log/x"])
def test_unknown_paths_404(srv, path):
    assert req(srv, "GET", path)[0].status == 404


def test_bad_host_403_everywhere(srv):
    for path in ("/", "/healthz", "/api/state", "/app.js"):
        assert req(srv, "GET", path, host="evil.com")[0].status == 403
        assert req(srv, "GET", path, host=f"evil.com:{srv.port}")[0].status == 403
    assert req(srv, "POST", "/api/stop_all", {}, host="evil.com")[0].status == 403
    assert req(srv, "GET", "/healthz", host=f"localhost:{srv.port}")[0].status == 200


def test_options_is_405_without_cors(srv):
    r, _ = req(srv, "OPTIONS", "/api/stop_all")
    assert r.status == 405 and r.getheader("Access-Control-Allow-Origin") is None
    assert req(srv, "OPTIONS", "/")[0].status == 405


def test_other_methods_are_not_served(srv):
    assert req(srv, "PUT", "/api/stop_all")[0].status in (404, 405, 501)
    assert req(srv, "DELETE", "/")[0].status in (404, 405, 501)


# ---- POST -------------------------------------------------------------------------------------------------

def test_post_start_happy_path(srv):
    r, b = post(srv, "/api/instances/2/start", {"mode": "level", "confirm_main": False})
    assert r.status == 200 and json.loads(b) == {"ok": True}
    assert srv.svc.cmds == [{"action": "start", "index": 2, "mode": "level", "confirm_main": False}]


def test_post_confirm_main_is_passed_through(srv):
    post(srv, "/api/instances/0/start", {"confirm_main": True})
    assert srv.svc.cmds[0]["confirm_main"] is True and srv.svc.cmds[0]["index"] == 0
    post(srv, "/api/instances/0/start", {"confirm_main": "true"})
    assert srv.svc.cmds[1]["confirm_main"] is False


def test_post_stop_restart_stop_all_clear_abort(srv):
    for path in ("/api/instances/2/stop", "/api/instances/2/restart", "/api/stop_all",
                 "/api/clear_abort"):
        r, b = post(srv, path, {})
        assert r.status == 200, path
    assert [c["action"] for c in srv.svc.cmds] == ["stop", "restart", "stop_all", "clear_abort"]


def test_post_refusal_is_409_with_reason(srv):
    srv.svc.reply = (False, "low_ram")
    r, b = post(srv, "/api/instances/2/start", {})
    assert r.status == 409 and json.loads(b) == {"ok": False, "reason": "low_ram"}
    srv.svc.reply = (False, "not_allowed")
    assert post(srv, "/api/instances/2/start", {})[0].status == 403


def test_post_without_or_with_wrong_token_is_403(srv):
    assert post(srv, "/api/stop_all", token=False)[0].status == 403
    assert post(srv, "/api/stop_all", token="wrong")[0].status == 403
    assert post(srv, "/api/stop_all", token=TOKEN + "x")[0].status == 403
    assert srv.svc.cmds == []


def test_post_foreign_origin_403(srv):
    r, _ = post(srv, "/api/stop_all", headers={"Origin": "http://evil.com"})
    assert r.status == 403
    r, _ = post(srv, "/api/stop_all", headers={"Origin": f"http://127.0.0.1:{srv.port}"})
    assert r.status == 200
    assert len(srv.svc.cmds) == 1


def test_post_needs_json_content_type(srv):
    assert post(srv, "/api/stop_all", ctype=False)[0].status == 415
    r, _ = post(srv, "/api/stop_all", headers={"Content-Type": "text/plain"})
    assert r.status == 415
    r, _ = post(srv, "/api/stop_all", headers={"Content-Type": "application/json; charset=utf-8"})
    assert r.status == 200


def test_post_oversized_body_413(srv):
    r, _ = post(srv, "/api/stop_all", raw=b'{"a":"' + b"x" * 2000 + b'"}')
    assert r.status == 413
    assert srv.svc.cmds == []


def test_post_unknown_index_403_and_bad_json_400(srv):
    assert post(srv, "/api/instances/9/start", {})[0].status == 403
    assert post(srv, "/api/instances/2/start", raw=b"{nope")[0].status == 400
    assert post(srv, "/api/instances/2/start", raw=b"[1]")[0].status == 400
    assert srv.svc.cmds == []


def test_post_unknown_routes_404(srv):
    assert post(srv, "/api/instances/2/delete", {})[0].status == 404
    assert post(srv, "/api/instances/../start", {})[0].status == 404
    assert post(srv, "/", {})[0].status == 404


def test_server_binds_loopback_only(srv):
    assert srv.server_address[0] == "127.0.0.1"


def test_real_static_files_are_safe():
    for name in ("index.html", "app.js", "app.css"):
        assert (REAL_STATIC / name).is_file(), name
    html = (REAL_STATIC / "index.html").read_text(encoding="utf-8")
    js = (REAL_STATIC / "app.js").read_text(encoding="utf-8")
    css = (REAL_STATIC / "app.css").read_text(encoding="utf-8")
    assert "__YG_TOKEN__" in html
    assert "innerHTML" not in js and "outerHTML" not in js and "insertAdjacentHTML" not in js
    assert "document.write" not in js and "eval(" not in js
    for text in (html, js, css):
        assert "http://" not in text and "https://" not in text  # no CDN, no external fetch
    assert "style=" not in html  # the CSP forbids inline style attributes
    assert "<script" in html and "app.js" in html


# ---- add screen ------------------------------------------------------------------------------------------

def test_add_screen_routes():
    assert web.route("GET", "/api/add_screen/options").name == "add_options"
    assert web.route("POST", "/api/add_screen").name == "add_screen"
    assert web.route("GET", "/api/add_screen") is None


def test_add_screen_options_and_post(srv):
    r, out = req(srv, "GET", "/api/add_screen/options")
    assert r.status == 200 and json.loads(out)["serials"] == ["S1"]
    body = {"index": 43, "label": "box43", "serial": "S1", "bot_config": "config/bot.box.local.yaml"}
    r, out = post(srv, "/api/add_screen", body)
    assert r.status == 200 and srv.svc.cmds[-1] == {"action": "add_screen", "body": body}
    srv.svc.reply = (False, "index_taken")
    r, out = post(srv, "/api/add_screen", body)
    assert r.status == 409 and json.loads(out)["reason"] == "index_taken"


def test_add_screen_needs_token(srv):
    assert post(srv, "/api/add_screen", {}, token=False)[0].status == 403
    assert srv.svc.cmds == []
