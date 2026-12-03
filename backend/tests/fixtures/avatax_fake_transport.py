"""
A stateful stand-in for the AvaTax REST v2 sandbox, injected into
AvaTaxAdapter as its transport. No network. Responses for estimates and
errors come from the recorded-shape fixtures in tests/fixtures/avatax/;
committed documents are kept in memory keyed by `code`.

Faults (`fail`, one mode, fires once unless `sticky`):
  timeout_after_success   the document lands, then the call times out
  timeout_before_success  times out, nothing lands
  ambiguous_after_success the document lands, then the connection resets
  server_error            503 after sending; nothing lands
  commit_error            400 validation refusal on create
  rate_limited            429 with Retry-After
"""
import copy
import json
from pathlib import Path

from app.modules.tax.avatax_adapter import AvaTaxResponse
from app.modules.tax.provider_contract import ProviderMode

FIXTURES = Path(__file__).parent / "avatax"
FAKE_AVATAX_SECRET = "acct123:LICENSE_SUPERSECRET_9876:ZBCO"


def fixture(name: str) -> AvaTaxResponse:
    raw = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return AvaTaxResponse(status=raw["status"], body=copy.deepcopy(raw["body"]), headers=raw["headers"])


class FakeAvaTaxTransport:
    def __init__(self, fail: str = "", sticky: bool = False, authenticated: bool = True):
        self.fail = {fail} if fail else set()
        self.sticky = sticky
        self.authenticated = authenticated
        self.docs: dict = {}
        self.calls: list = []                      # (method, path, headers, body)
        self.hosts: set = set()

    def _fires(self, mode: str) -> bool:
        if mode not in self.fail:
            return False
        if not self.sticky:
            self.fail.discard(mode)
        return True

    def __call__(self, method, url, headers, body, timeout):
        from urllib.parse import urlparse
        parsed = urlparse(url)
        self.hosts.add(parsed.netloc)
        path = parsed.path
        self.calls.append((method, path, dict(headers), copy.deepcopy(body)))
        if method == "GET" and path.endswith("/utilities/ping"):
            return fixture("ping_ok.json" if self.authenticated else "ping_unauthenticated.json")
        if not self.authenticated:
            return fixture("error_401.json")
        if method == "POST" and path == "/api/v2/transactions/create":
            return self._create(body)
        parts = path.strip("/").split("/")                   # api v2 companies {co} transactions {code} [void]
        if len(parts) >= 6 and parts[4] == "transactions":
            code = parts[5]
            from urllib.parse import unquote
            code = unquote(code)
            if method == "GET":
                return self._get(code)
            if method == "POST" and parts[-1] == "void":
                doc = self.docs.get(code)
                if doc is None:
                    return fixture("get_404.json")
                doc["status"] = "Cancelled"
                return AvaTaxResponse(200, {"code": code, "status": "Cancelled"})
        return fixture("get_404.json")

    def _get(self, code):
        doc = self.docs.get(code)
        return fixture("get_404.json") if doc is None else AvaTaxResponse(200, copy.deepcopy(doc))

    def _create(self, body):
        if self._fires("rate_limited"):
            return fixture("error_429.json")
        if not body.get("commit"):
            return self._estimate(body)
        if self._fires("commit_error"):
            return fixture("error_validation_400.json")
        if self._fires("timeout_before_success"):
            raise TimeoutError("simulated")
        if self._fires("server_error"):
            return fixture("error_503.json")
        code = body["code"]
        if code in self.docs:
            return AvaTaxResponse(409, {"error": {"code": "DocumentAlreadyExists", "message": "exists"}})
        lines, total_tax, total_amount = [], 0, 0
        from decimal import Decimal
        for line in body["lines"]:
            expected = json.loads(line.get("ref2") or "{}")
            details = [{"country": body["addresses"]["shipTo"].get("country"), "region": body["addresses"]["shipTo"].get("region"),
                        "jurisCode": body["addresses"]["shipTo"].get("country"), "taxName": name,
                        "taxType": "SALESTAX", "rate": 0, "tax": float(Decimal(amount)),
                        "taxableAmount": float(Decimal(line["amount"]))} for name, amount in expected.items()]
            tax = sum(Decimal(str(d["tax"])) for d in details)
            lines.append({"lineNumber": line["number"], "taxableAmount": float(Decimal(line["amount"])),
                          "tax": float(tax), "details": details})
            total_tax += tax
            total_amount += Decimal(line["amount"])
        doc = {"id": 5000 + len(self.docs), "code": code, "type": body["type"], "status": "Committed",
               "date": body["date"], "currencyCode": body["currencyCode"], "totalAmount": float(total_amount),
               "totalTax": float(total_tax), "lines": lines, "referenceCode": body.get("referenceCode")}
        self.docs[code] = doc
        if self._fires("timeout_after_success"):
            raise TimeoutError("simulated")
        if self._fires("ambiguous_after_success"):
            raise ConnectionResetError("simulated")
        return AvaTaxResponse(201, copy.deepcopy(doc))

    def _estimate(self, body):
        ship = body["addresses"]["shipTo"]
        for key in (f"{ship.get('country')}-{ship.get('region')}", ship.get("country")):
            rates = json.loads((FIXTURES / "rates.json").read_text(encoding="utf-8"))
            if key in rates:
                return fixture(rates[key])
        return fixture("create_gb_zero_rated.json")


def make_avatax_adapter(fail: str = "", transport: FakeAvaTaxTransport = None, mode=ProviderMode.COMMIT):
    from app.modules.tax.avatax_adapter import AvaTaxAdapter
    transport = transport or FakeAvaTaxTransport(fail=fail)
    adapter = AvaTaxAdapter(endpoint="https://sandbox-rest.avatax.com", credentials=FAKE_AVATAX_SECRET, mode=mode,
                            transport=transport)
    adapter.fake_transport = transport
    return adapter
