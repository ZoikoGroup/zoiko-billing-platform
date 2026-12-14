"""Real HTTP transports for the free government services (HMRC VAT check, ABN Lookup, EU VIES). Sandbox use only.

Each factory returns a transport for `app.modules.tax.verification_services`: a callable taking the request dict the
adapter builds ({"method", "path", optional "params" / "json"}) and returning {"status": int, "json": dict | None}.

Nothing about a vendor is hard-coded here: base URLs, the HMRC token URL and the ABN guid parameter name come from
environment variables that DevOps copies from the vendor's own documentation (see FREE_SANDBOX_SETUP.md). If a required
variable is missing the factory raises at once, naming the variable, before any network call. Secrets are read from the
environment, sent only to the vendor host, and never logged, printed or returned.

No test calls these against the internet; tests/test_free_sandbox_transports.py exercises them against a local server.
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT_SECONDS = 15


class SandboxConfigError(RuntimeError):
    pass


def _need(env, name):
    value = (env.get(name) or "").strip()
    if not value:
        raise SandboxConfigError(f"{name} is not set (copy it from the vendor's documentation; see FREE_SANDBOX_SETUP.md)")
    return value


def _https_or_local(url, name):
    if not (url.startswith("https://") or url.startswith("http://127.0.0.1") or url.startswith("http://localhost")):
        raise SandboxConfigError(f"{name} must be an https URL")
    return url.rstrip("/")


def _parse_body(raw: bytes):
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return None
    m = re.fullmatch(r"[A-Za-z_$][\w$]*\((.*)\)\s*;?", text, re.S)         # a JSONP wrapper, if the service adds one
    if m:
        text = m.group(1)
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _send(method, url, headers, body=None):
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:           # noqa: S310 (https enforced above)
            return {"status": resp.status, "json": _parse_body(resp.read())}
    except urllib.error.HTTPError as exc:
        return {"status": exc.code, "json": _parse_body(exc.read() or b"")}
    # timeouts and connection errors propagate: the adapter maps them to UNAVAILABLE, never to a verdict


def _url(base, request):
    url = base + request["path"]
    if request.get("params"):
        url += "?" + urllib.parse.urlencode(request["params"])
    return url


def make_vies(env=None):
    env = os.environ if env is None else env
    base = _https_or_local(_need(env, "VENDOR_VIES_BASE_URL"), "VENDOR_VIES_BASE_URL")

    def transport(request):
        body = json.dumps(request["json"]).encode() if request.get("json") is not None else None
        return _send(request["method"], _url(base, request), {"Accept": "application/json", "Content-Type": "application/json"}, body)
    return transport


def make_abn(env=None):
    env = os.environ if env is None else env
    base = _https_or_local(_need(env, "VENDOR_ABN_BASE_URL"), "VENDOR_ABN_BASE_URL")
    guid, param = _need(env, "VENDOR_ABN_GUID"), _need(env, "VENDOR_ABN_GUID_PARAM")

    def transport(request):
        request = {**request, "params": {**(request.get("params") or {}), param: guid}}
        return _send(request["method"], _url(base, request), {"Accept": "application/json"})
    return transport


def make_hmrc(env=None):
    env = os.environ if env is None else env
    base = _https_or_local(_need(env, "VENDOR_HMRC_BASE_URL"), "VENDOR_HMRC_BASE_URL")
    token_url = _https_or_local(_need(env, "VENDOR_HMRC_TOKEN_URL"), "VENDOR_HMRC_TOKEN_URL")
    client_id, secret = _need(env, "VENDOR_HMRC_CLIENT_ID"), _need(env, "VENDOR_HMRC_CLIENT_SECRET")
    accept = (env.get("VENDOR_HMRC_ACCEPT") or "application/json").strip()
    scope = (env.get("VENDOR_HMRC_SCOPE") or "").strip()
    cache = {"token": None, "until": 0.0}

    def token():
        if cache["token"] and time.time() < cache["until"] - 30:
            return cache["token"]
        form = {"grant_type": "client_credentials", "client_id": client_id, "client_secret": secret}
        if scope:
            form["scope"] = scope
        reply = _send("POST", token_url, {"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
                      urllib.parse.urlencode(form).encode())
        body = reply["json"] or {}
        if reply["status"] != 200 or not body.get("access_token"):
            raise ConnectionError("HMRC token request failed")                    # no detail: it could echo a secret
        cache["token"], cache["until"] = body["access_token"], time.time() + float(body.get("expires_in") or 300)
        return cache["token"]

    def transport(request):
        return _send(request["method"], _url(base, request), {"Accept": accept, "Authorization": "Bearer " + token()})
    return transport
