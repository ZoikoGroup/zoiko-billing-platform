"""
A stateful stand-in for a Vertex REST sandbox, injected into VertexAdapter as its transport. No network.
Estimates and errors come from the synthetic fixtures in tests/fixtures/vertex/; committed documents are kept in
memory keyed by documentNumber.

Faults (`fail`, one mode, fires once unless `sticky`): timeout_after_success, timeout_before_success,
ambiguous_after_success, server_error, commit_error, rate_limited (same meaning as the AvaTax fake).
"""
import copy
import json
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote, urlparse

from app.modules.tax.provider_contract import ProviderMode
from app.modules.tax.vertex_adapter import VertexResponse

FIXTURES = Path(__file__).parent / "vertex"
FAKE_VERTEX_SECRET = "vclient123:VERTEX_SECRET_SUPERSECRET_5544:ZBCO"
SALE = "/vertex-restapi/v1/sale"


def fixture(name: str) -> VertexResponse:
    raw = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return VertexResponse(status=raw["status"], body=copy.deepcopy(raw["body"]), headers=raw["headers"])


class FakeVertexTransport:
    def __init__(self, fail: str = "", sticky: bool = False, authenticated: bool = True, expire_token_once: bool = False):
        self.fail = {fail} if fail else set()
        self.sticky = sticky
        self.authenticated = authenticated
        self.expire_token_once = expire_token_once
        self.docs: dict = {}
        self.calls: list = []                      # (method, path, headers, body)
        self.hosts: set = set()
        self.tokens_issued = 0

    def _fires(self, mode: str) -> bool:
        if mode not in self.fail:
            return False
        if not self.sticky:
            self.fail.discard(mode)
        return True

    def __call__(self, method, url, headers, body, timeout):
        parsed = urlparse(url)
        self.hosts.add(parsed.netloc)
        path = parsed.path
        self.calls.append((method, path, dict(headers), copy.deepcopy(body)))
        if method == "POST" and path == "/oauth/token":
            if not self.authenticated:
                return fixture("oauth_401.json")
            self.tokens_issued += 1
            resp = fixture("oauth_token.json")
            resp.body["access_token"] = f"synthetic-token-{self.tokens_issued}"
            return resp
        if self.expire_token_once and headers.get("Authorization") == "Bearer synthetic-token-1":
            self.expire_token_once = False
            return VertexResponse(401, {"error": {"code": "TokenExpired"}}, {})
        if method == "POST" and path == SALE:
            return self._create(body)
        if path.startswith(SALE + "/"):
            code = unquote(path[len(SALE) + 1:].split("/")[0])
            if method == "GET":
                doc = self.docs.get(code)
                return fixture("get_404.json") if doc is None else VertexResponse(200, copy.deepcopy(doc))
            if method == "POST" and path.endswith("/void"):
                doc = self.docs.get(code)
                if doc is None:
                    return fixture("get_404.json")
                doc["status"] = "VOIDED"
                return VertexResponse(200, {"documentNumber": code, "status": "VOIDED"})
        return fixture("get_404.json")

    def _create(self, body):
        if self._fires("rate_limited"):
            return fixture("error_429.json")
        if body.get("saleMessageType") == "QUOTATION":
            return self._estimate(body)
        if self._fires("commit_error"):
            return fixture("error_validation_400.json")
        if self._fires("timeout_before_success"):
            raise TimeoutError("simulated")
        if self._fires("server_error"):
            return fixture("error_503.json")
        code = body["documentNumber"]
        if code in self.docs:
            return VertexResponse(409, {"error": {"code": "DocumentAlreadyExists", "message": "exists"}})
        dest = body["customer"]["destination"]
        lines, total_tax, subtotal = [], Decimal("0"), Decimal("0")
        for line in body["lineItems"]:
            expected = json.loads((line.get("userDefined") or {}).get("expected") or "{}")
            taxes = [{"jurisdiction": {"country": dest.get("country"), "mainDivision": dest.get("mainDivision"),
                                       "name": dest.get("country")},
                      "imposition": {"name": name}, "impositionType": {"userDefined": "VAT"}, "effectiveRate": 0,
                      "calculatedTax": float(Decimal(amount)), "taxable": float(Decimal(line["extendedPrice"])),
                      "taxResult": "TAXABLE"} for name, amount in expected.items()]
            tax = sum((Decimal(str(t["calculatedTax"])) for t in taxes), Decimal("0"))
            lines.append({"lineItemNumber": line["lineItemNumber"], "extendedPrice": float(Decimal(line["extendedPrice"])),
                          "totalTax": float(tax), "taxes": taxes})
            total_tax += tax
            subtotal += Decimal(line["extendedPrice"])
        doc = {"saleMessageType": body["saleMessageType"], "documentNumber": code, "status": "POSTED",
               "documentDate": body["documentDate"], "currency": body["currency"], "subTotal": float(subtotal),
               "totalTax": float(total_tax), "total": float(subtotal + total_tax), "lineItems": lines,
               "originalDocumentNumber": body.get("originalDocumentNumber")}
        self.docs[code] = doc
        if self._fires("timeout_after_success"):
            raise TimeoutError("simulated")
        if self._fires("ambiguous_after_success"):
            raise ConnectionResetError("simulated")
        return VertexResponse(201, copy.deepcopy(doc))

    def _estimate(self, body):
        dest = body["customer"]["destination"]
        rates = json.loads((FIXTURES / "rates.json").read_text(encoding="utf-8"))
        for key in (f"{dest.get('country')}-{dest.get('mainDivision')}", dest.get("country")):
            if key in rates:
                return fixture(rates[key])
        return fixture("quote_gb_zero_rated.json")


def make_vertex_adapter(fail: str = "", transport: FakeVertexTransport = None, mode=ProviderMode.COMMIT):
    from app.modules.tax.vertex_adapter import VertexAdapter
    transport = transport or FakeVertexTransport(fail=fail)
    adapter = VertexAdapter(endpoint="https://sandbox.vertex-tax.example", credentials=FAKE_VERTEX_SECRET, mode=mode,
                            transport=transport)
    adapter.fake_transport = transport
    return adapter
