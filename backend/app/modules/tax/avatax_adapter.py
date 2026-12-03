"""
app/modules/tax/avatax_adapter.py
---------------------------------
AvaTax (Avalara) adapter against the provider-neutral contract in
provider_contract.py (P1-2). SANDBOX ONLY for now: there is no contract and
no credential, so the live switch is OFF.

The HTTP layer is an injected `transport`:

    transport(method, url, headers, body, timeout) -> AvaTaxResponse

The default transport (`DisabledTransport`) refuses every call, so nothing
here can reach the network. Tests and the sandbox harness inject the fake in
tests/fixtures/avatax_fake_transport.py. A real HTTP transport is a separate,
reviewed change that is only wired once a contract exists.

Mapping (AvaTax REST v2):
  determine()          POST /api/v2/transactions/create  type SalesOrder, commit=false,
                       a 100.00 probe line per request line (rates only; our engine
                       applies the rate, as for every provider)
  commit()             same endpoint, type SalesInvoice, commit=true, code = our key.
                       409 (document exists) is answered by reading the document
                       back, so a retry with the same key is idempotent.
  transaction_state()  GET  /api/v2/companies/{co}/transactions/{code}
  void()               POST /api/v2/companies/{co}/transactions/{code}/void
  adjust()             create type ReturnInvoice, referenceCode = original
Errors: 429 -> ProviderRateLimited; other 4xx -> ProviderRefused (definite);
5xx, a reset or a timeout -> ProviderAmbiguous / ProviderTimeout (settle with
transaction_state first). Credentials ("account:licence[:company]") are used
only for the Authorization header and never appear in an error or log.
"""
import base64
import json
import logging
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional

from app.modules.tax.engines import ComponentResult, EngineRequest, LineResult
from app.modules.tax.enums import RoundingMode, RoundingRule, TaxOutcome
from app.modules.tax.provider_contract import (
    PROVIDER_REGISTRY,
    ProviderAdapter,
    ProviderAmbiguous,
    ProviderCapabilities,
    ProviderDefinition,
    ProviderError,
    ProviderMode,
    ProviderRateLimited,
    ProviderRefused,
    ProviderTimeout,
    ProviderTransaction,
    RemoteTransactionState,
)

log = logging.getLogger(__name__)

PROVIDER_NAME = "avatax"
#: The public AvaTax hosts. PRODUCTION is listed so a connection can name it,
#: but the default transport refuses to call anything (live switch OFF).
AVATAX_ENDPOINTS = {"SANDBOX": "https://sandbox-rest.avatax.com", "PRODUCTION": "https://rest.avatax.com"}
DEFAULT_COMPANY = "DEFAULT"
DEFAULT_TIMEOUT_SECONDS = 20
PROBE_AMOUNT = Decimal("100")

#: AvaTax exemption / untaxed reason text -> our canonical reason codes.
_REASON_MAP = {"EXEMPT": "EXEMPT", "ZERORATED": "ZERO_RATED", "ZERO_RATED": "ZERO_RATED",
               "NONTAXABLE": "NON_TAXABLE", "NON_TAXABLE": "NON_TAXABLE", "REVERSECHARGE": "REVERSE_CHARGE",
               "OUTOFSCOPE": "OUT_OF_SCOPE", "BELOWTHRESHOLD": "BELOW_THRESHOLD"}


@dataclass
class AvaTaxResponse:
    status: int
    body: dict = field(default_factory=dict)
    headers: dict = field(default_factory=dict)


class DisabledTransport:
    """The live switch, OFF: no network, ever."""

    def __call__(self, method, url, headers, body, timeout):
        raise ProviderRefused("The AvaTax live transport is switched off; only a sandbox transport may be injected.")


class AvaTaxAdapter(ProviderAdapter):
    name = PROVIDER_NAME
    version = "avatax-rest-v2-sandbox-1"
    rounding_rule = RoundingRule.PER_LINE
    rounding_mode = RoundingMode.HALF_UP

    def __init__(self, *, endpoint: str, credentials: str, mode: ProviderMode = ProviderMode.COMMIT,
                 transport=None, company_code: Optional[str] = None):
        self.endpoint = endpoint.rstrip("/")
        self.mode = mode
        parts = (credentials or "").split(":")
        self._auth = "Basic " + base64.b64encode(":".join(parts[:2]).encode()).decode() if len(parts) >= 2 else None
        self.company = company_code or (parts[2] if len(parts) > 2 and parts[2] else DEFAULT_COMPANY)
        self.transport = transport or DisabledTransport()

    # ── plumbing ────────────────────────────────────────────────────────
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(markets=(("US", "SALES_TAX"), ("CA", "GST"), ("GB", "VAT")), address_validation=True,
                                    exemptions=True, void=True, adjust=True, link_reference=False,
                                    max_requests_per_minute=None, mode=self.mode)

    def _call(self, method: str, path: str, body: Optional[dict] = None) -> AvaTaxResponse:
        if not self._auth:
            raise ProviderRefused("AvaTax credentials are not configured.")
        headers = {"Authorization": self._auth, "Accept": "application/json", "Content-Type": "application/json",
                   "X-Avalara-Client": "ZoikoBilling; tax; sandbox"}
        try:
            return self.transport(method, f"{self.endpoint}{path}", headers, body, DEFAULT_TIMEOUT_SECONDS)
        except ProviderError:
            raise
        except TimeoutError:
            raise ProviderTimeout("AvaTax did not answer in time.") from None
        except (ConnectionError, OSError):
            raise ProviderAmbiguous("The connection to AvaTax failed after the request may have been sent.") from None

    @staticmethod
    def _error_code(resp: AvaTaxResponse) -> str:
        err = (resp.body or {}).get("error") or {}
        return str(err.get("code") or f"HTTP_{resp.status}")[:60]

    def _raise_for(self, resp: AvaTaxResponse):
        """Map a non-success reply; never echoes the body (it can quote input)."""
        if resp.status == 429:
            try:
                delay = int(resp.headers.get("Retry-After", 60))
            except (TypeError, ValueError):
                delay = 60
            raise ProviderRateLimited("AvaTax throttled the request.", retry_after_seconds=max(delay, 1))
        if 400 <= resp.status < 500:
            raise ProviderRefused(f"AvaTax refused the request ({self._error_code(resp)}).")
        raise ProviderAmbiguous(f"AvaTax answered {resp.status}; the outcome is unknown.")

    @staticmethod
    def _txn_path_code(code: str) -> str:
        from urllib.parse import quote
        return quote(str(code), safe="")

    # ── determine ───────────────────────────────────────────────────────
    def determine(self, request: EngineRequest) -> LineResult:
        place = ((request.facts.get("buyer") or {}).get("place_of_supply") or {}).get("address") or {}
        if not place.get("country_code"):
            return LineResult.not_determined("PROVIDER_NO_ADDRESS", "AvaTax needs a place-of-supply address.")
        body = {
            "type": "SalesOrder", "companyCode": self.company, "commit": False,
            "date": request.tax_date.isoformat(), "customerCode": "ZB-ESTIMATE", "currencyCode": request.currency,
            "addresses": {"shipTo": {"line1": place.get("line1"), "city": place.get("city"),
                                     "region": place.get("subdivision_code"), "country": place["country_code"],
                                     "postalCode": place.get("postal_code")}},
            "lines": [{"number": "1", "quantity": 1, "amount": str(PROBE_AMOUNT),
                       "taxCode": request.line.tax_code, "taxIncluded": bool(request.line.is_tax_inclusive)}],
        }
        try:
            resp = self._call("POST", "/api/v2/transactions/create", body)
        except ProviderError as exc:
            return LineResult.not_determined("PROVIDER_UNAVAILABLE", f"AvaTax estimate failed: {type(exc).__name__}.")
        if resp.status >= 300:
            return LineResult.not_determined("PROVIDER_UNAVAILABLE",
                                             f"AvaTax estimate refused ({self._error_code(resp)}).")
        lines = (resp.body or {}).get("lines") or []
        if not lines:
            return LineResult.not_determined("PROVIDER_EMPTY", "AvaTax returned no line.")
        details = lines[0].get("details") or []
        components, unmapped = [], False
        for d in details:
            if Decimal(str(d.get("rate", 0))) == 0 and Decimal(str(d.get("tax", 0))) == 0:
                continue
            act = self._activation_for(d, request.activations)
            if act is None:
                unmapped = True
                continue
            components.append(ComponentResult(
                component_code=self.component_code(d), rate_percent=Decimal(str(d["rate"])) * 100,
                rate_source="PROVIDER", label=d.get("jurisName"), jurisdiction_id=act.jurisdiction_id,
                tax_type_id=act.tax_type_id, activation_id=act.id,
                provider_tax_amount=Decimal(str(d.get("tax", 0)))))
        if unmapped:
            # A component for a jurisdiction we hold no obligation for: the gate sees it as a contradiction.
            from app.modules.tax.registry_models import TaxJurisdiction
            ids = []
            for d in details:
                if self._activation_for(d, request.activations) is None and request.db is not None:
                    j = request.db.query(TaxJurisdiction).filter(TaxJurisdiction.code.in_(
                        [d.get("jurisCode"), f"{d.get('country')}-{d.get('region')}", d.get("country")])).first()
                    if j is not None:
                        ids.append(j.id)
            if not ids:
                return LineResult.not_determined("PROVIDER_COMPONENT_UNMAPPED",
                                                 "AvaTax returned a tax component we cannot map to a jurisdiction.")
        else:
            ids = None
        reason = None
        if not components and details:
            raw = lines[0].get("exemptReason") or details[0].get("exemptReason") or ""
            reason = _REASON_MAP.get(str(raw).replace(" ", "").upper())
        return LineResult(
            # An untaxed reply stays STANDARD here: the determination gate then demands a recognised reason
            # code (zero-rated, exempt, ...) or sends the line to review. It is never taken as 0%.
            outcome=TaxOutcome.STANDARD, explanation_code="PROVIDER_STANDARD",
            components=components, legal_reason="AvaTax sandbox determination.",
            provider_tax_date=date.fromisoformat((resp.body or {})["date"][:10]) if (resp.body or {}).get("date") else None,
            provider_currency=(resp.body or {}).get("currencyCode"),
            provider_line_tax=Decimal(str(lines[0].get("tax", 0))), reason_code=reason,
            applied_jurisdiction_ids=ids or None)

    @staticmethod
    def component_code(detail: dict) -> str:
        return str(detail.get("taxName") or detail.get("jurisCode") or "UNKNOWN")

    @staticmethod
    def _activation_for(detail: dict, activations) -> Optional[object]:
        """The activation whose jurisdiction and tax type this AvaTax detail belongs to."""
        country, region = detail.get("country"), detail.get("region")
        codes = {detail.get("jurisCode"), country, f"{country}-{region}" if region else None} - {None}
        tax_name = str(detail.get("taxName") or "").upper()
        tax_type = str(detail.get("taxType") or "").upper()
        for a in activations:
            if a.jurisdiction is None or a.jurisdiction.code not in codes:
                continue
            tcode = (a.tax_type.code if a.tax_type else "").upper()
            if not tcode or tcode in tax_name or tcode == tax_type or tax_name.endswith(tcode):
                return a
        return None

    # ── commit / state / void / adjust ──────────────────────────────────
    def _document(self, doc_type: str, idempotency_key: str, payload: dict, commit: bool,
                  reference: Optional[str] = None) -> dict:
        buyer = (payload.get("buyer") or {}).get("address") or {}
        seller = payload.get("seller") or {}
        body = {
            "type": doc_type, "companyCode": self.company, "commit": commit, "code": idempotency_key,
            "date": payload.get("tax_date"), "customerCode": (payload.get("buyer") or {}).get("customer_ref") or "ZB-CUSTOMER",
            "currencyCode": payload.get("currency"),
            "addresses": {"shipFrom": {"country": seller.get("country_code"), "region": seller.get("subdivision_code")},
                          "shipTo": {"line1": buyer.get("line1"), "line2": buyer.get("line2"), "city": buyer.get("city"),
                                     "region": buyer.get("subdivision_code"), "country": buyer.get("country_code"),
                                     "postalCode": buyer.get("postal_code")}},
            "lines": [{
                "number": str(l["line_id"]), "quantity": l["quantity"], "amount": l["net_amount"],
                "taxCode": l.get("tax_code"), "taxIncluded": bool(l.get("is_tax_inclusive")),
                "discounted": Decimal(str(l.get("line_discount") or 0)) != 0,
                "ref1": str(l["line_id"]),
                # What we expect the provider to charge, per component: audit trail for the drift check.
                "ref2": json.dumps({c["component_code"]: c["tax_amount"] for c in l.get("components", [])},
                                   separators=(",", ":"), sort_keys=True)[:250],
            } for l in payload.get("lines", [])],
        }
        if reference:
            body["referenceCode"] = reference
        return body

    def commit(self, *, idempotency_key: str, payload: dict, quote_ref: str = None) -> str:
        if self.mode == ProviderMode.ESTIMATE_ONLY:
            raise ProviderRefused("This connection is estimate-only and can never commit.")
        resp = self._call("POST", "/api/v2/transactions/create",
                          self._document("SalesInvoice", idempotency_key, payload, True))
        return self._created_code(resp, idempotency_key)

    def _created_code(self, resp: AvaTaxResponse, key: str) -> str:
        if resp.status in (200, 201):
            return str((resp.body or {}).get("code") or key)
        if resp.status == 409:                       # document exists: the retry of the same key
            existing = self._call("GET", f"/api/v2/companies/{self.company}/transactions/{self._txn_path_code(key)}")
            if existing.status == 200:
                return str((existing.body or {}).get("code") or key)
            self._raise_for(existing)
        self._raise_for(resp)

    def transaction_state(self, *, idempotency_key: str) -> ProviderTransaction:
        resp = self._call("GET", f"/api/v2/companies/{self.company}/transactions/{self._txn_path_code(idempotency_key)}")
        if resp.status == 404:
            return ProviderTransaction(state=RemoteTransactionState.NOT_FOUND)
        if resp.status != 200:
            if 400 <= resp.status < 500 and resp.status != 429:
                raise ProviderError(f"AvaTax state lookup failed ({self._error_code(resp)}).")
            self._raise_for(resp)
        b = resp.body or {}
        status = str(b.get("status") or "").upper()
        state = RemoteTransactionState.VOIDED if status in ("CANCELLED", "VOIDED") else RemoteTransactionState.COMMITTED
        components: dict = {}
        for line in b.get("lines") or []:
            for d in line.get("details") or []:
                code = self.component_code(d)
                components[code] = components.get(code, Decimal("0")) + Decimal(str(d.get("tax", 0)))
        total_tax = Decimal(str(b.get("totalTax", 0)))
        return ProviderTransaction(
            state=state, transaction_id=str(b.get("code") or idempotency_key), currency=b.get("currencyCode"),
            tax_date=date.fromisoformat(b["date"][:10]) if b.get("date") else None, total_tax=total_tax,
            total_amount=Decimal(str(b.get("totalAmount", 0))) + total_tax, components=components)

    def void(self, *, transaction_id: str, idempotency_key: str, reason: str) -> None:
        resp = self._call("POST", f"/api/v2/companies/{self.company}/transactions/{self._txn_path_code(transaction_id)}/void",
                          {"code": "DocVoided"})
        if resp.status in (200, 201):
            return
        if resp.status == 404:
            raise ProviderError("AvaTax holds no such transaction to void.")
        self._raise_for(resp)

    def adjust(self, *, transaction_id: str, idempotency_key: str, payload: dict) -> str:
        original = self._call("GET", f"/api/v2/companies/{self.company}/transactions/{self._txn_path_code(transaction_id)}")
        if original.status == 404:
            raise ProviderRefused("The original transaction is unknown to AvaTax.")
        if original.status != 200:
            self._raise_for(original)
        resp = self._call("POST", "/api/v2/transactions/create",
                          self._document("ReturnInvoice", idempotency_key, payload, True, reference=transaction_id))
        return self._created_code(resp, idempotency_key)

    def test_connection(self) -> dict:
        try:
            resp = self._call("GET", "/api/v2/utilities/ping")
        except ProviderError as exc:
            return {"ok": False, "detail": f"unreachable ({type(exc).__name__})"}
        ok = resp.status == 200 and bool((resp.body or {}).get("authenticated"))
        return {"ok": ok, "detail": "AvaTax sandbox reachable" if ok else "AvaTax rejected the credentials"}


def avatax_factory(*, endpoint: str, credentials: str, mode: ProviderMode, transport=None) -> AvaTaxAdapter:
    return AvaTaxAdapter(endpoint=endpoint, credentials=credentials, mode=mode, transport=transport)


def register_avatax() -> None:
    """Registered at import. Endpoints are fixed here; the transport stays
    disabled until a reviewed live transport exists."""
    PROVIDER_REGISTRY[PROVIDER_NAME] = ProviderDefinition(name=PROVIDER_NAME, factory=avatax_factory,
                                                          endpoints=dict(AVATAX_ENDPOINTS))


register_avatax()
