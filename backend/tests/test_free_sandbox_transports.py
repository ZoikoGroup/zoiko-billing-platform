"""Part 6 (14 Dec, tax): the free-sandbox transports and the one-command runner, proven against a LOCAL server only.
No test here touches the internet or any vendor."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from scripts import free_sandbox as fs
from tests.vendor_kits import http_transports as ht


class _H(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def _reply(self, code, body):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(data)

    def do_GET(self):
        type(self).seen.append(("GET", self.path, dict(self.headers)))
        if self.path.startswith("/jsonp"):
            return self._reply(200, b'cb({"Abn":"1"});')
        if self.path.startswith("/missing"):
            return self._reply(404, {"code": "NOT_FOUND"})
        self._reply(200, {"target": {"vatNumber": "123456789"}})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode()
        type(self).seen.append(("POST", self.path, dict(self.headers), body))
        if self.path == "/token":
            return self._reply(200, {"access_token": "tok-123", "expires_in": 3600})
        if self.path == "/badtoken":
            return self._reply(401, {"error": "invalid_client", "client_secret": "leak-me"})
        self._reply(200, {"valid": True})


@pytest.fixture()
def server():
    _H.seen = []
    s = HTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


def test_a_missing_setting_fails_before_any_call_and_names_it():
    for factory, env, name in ((ht.make_vies, {}, "VENDOR_VIES_BASE_URL"), (ht.make_abn, {"VENDOR_ABN_BASE_URL": "https://x"}, "VENDOR_ABN_GUID"),
                               (ht.make_hmrc, {"VENDOR_HMRC_BASE_URL": "https://x"}, "VENDOR_HMRC_TOKEN_URL")):
        with pytest.raises(ht.SandboxConfigError, match=name):
            factory(env)


def test_plain_http_to_a_remote_host_is_refused():
    with pytest.raises(ht.SandboxConfigError, match="https"):
        ht.make_vies({"VENDOR_VIES_BASE_URL": "http://example.com"})


def test_vies_posts_json(server):
    t = ht.make_vies({"VENDOR_VIES_BASE_URL": server})
    assert t({"method": "POST", "path": "/check", "json": {"countryCode": "FR", "vatNumber": "1"}}) == {"status": 200, "json": {"valid": True}}
    assert json.loads(_H.seen[0][3]) == {"countryCode": "FR", "vatNumber": "1"}


def test_abn_adds_the_guid_under_the_configured_name_and_reads_jsonp(server):
    t = ht.make_abn({"VENDOR_ABN_BASE_URL": server, "VENDOR_ABN_GUID": "g-1", "VENDOR_ABN_GUID_PARAM": "guidparam"})
    out = t({"method": "GET", "path": "/jsonp", "params": {"abn": "5"}})
    assert out == {"status": 200, "json": {"Abn": "1"}} and "guidparam=g-1" in _H.seen[0][1] and "abn=5" in _H.seen[0][1]


def test_hmrc_gets_a_token_once_and_sends_it_as_bearer(server):
    env = {"VENDOR_HMRC_BASE_URL": server, "VENDOR_HMRC_TOKEN_URL": server + "/token", "VENDOR_HMRC_CLIENT_ID": "cid",
           "VENDOR_HMRC_CLIENT_SECRET": "sec", "VENDOR_HMRC_ACCEPT": "application/vnd.test+json"}
    t = ht.make_hmrc(env)
    for _ in range(2):
        assert t({"method": "GET", "path": "/lookup/1"})["status"] == 200
    posts = [s for s in _H.seen if s[0] == "POST"]
    assert len(posts) == 1 and "grant_type=client_credentials" in posts[0][3]
    gets = [s for s in _H.seen if s[0] == "GET"]
    assert gets[0][2]["Authorization"] == "Bearer tok-123" and gets[0][2]["Accept"] == "application/vnd.test+json"


def test_a_failed_token_request_never_echoes_the_secret(server):
    t = ht.make_hmrc({"VENDOR_HMRC_BASE_URL": server, "VENDOR_HMRC_TOKEN_URL": server + "/badtoken", "VENDOR_HMRC_CLIENT_ID": "c",
                      "VENDOR_HMRC_CLIENT_SECRET": "sec"})
    with pytest.raises(ConnectionError) as e:
        t({"method": "GET", "path": "/x"})
    assert "leak-me" not in str(e.value) and "sec" not in str(e.value)


def test_http_errors_are_returned_not_raised_so_the_adapter_decides(server):
    t = ht.make_vies({"VENDOR_VIES_BASE_URL": server})
    assert t({"method": "GET", "path": "/missing"}) == {"status": 404, "json": {"code": "NOT_FOUND"}}


# ── the one command ──────────────────────────────────────────────────────────

def test_runner_runs_only_services_whose_settings_are_present():
    env = {"VENDOR_VIES_BASE_URL": "https://x", "VENDOR_VIES_TEST_COUNTRY": "FR", "VENDOR_VIES_TEST_NUMBER": "1"}
    ready, absent = fs.plan([], env)
    assert ready == ["VIES"] and set(absent) == {"HMRC", "ABN"} and "VENDOR_HMRC_CLIENT_ID" in absent["HMRC"]


def test_runner_with_nothing_configured_runs_nothing_and_says_a_skip_is_not_a_pass(capsys):
    assert fs.main([], {}) == 2
    out = capsys.readouterr().out
    assert "NOT RUN" in out and "not a pass" in out


def test_runner_never_prints_a_secret(capsys):
    fs.main(["HMRC"], {"VENDOR_HMRC_CLIENT_SECRET": "super-secret-value"})
    assert "super-secret-value" not in capsys.readouterr().out


def test_runner_factories_exist():
    import importlib
    for path in fs.FACTORIES.values():
        mod, _, name = path.partition(":")
        assert callable(getattr(importlib.import_module(mod), name))
