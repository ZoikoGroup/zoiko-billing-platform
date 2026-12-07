"""
app/modules/tax/vertex_adapter.py
---------------------------------
Vertex (O Series) adapter against the provider-neutral contract in provider_contract.py (P2-6). SANDBOX ONLY:
there is no contract and no credential, so the live switch is OFF.

The HTTP layer is an injected `transport`:

    transport(method, url, headers, body, timeout) -> VertexResponse

The default transport (`DisabledTransport`) refuses every call, so nothing here can reach the network. Tests
inject tests/fixtures/vertex_fake_transport.py. A real HTTP transport is a separate, reviewed change once a
contract exists. The request and reply shapes follow the REST shape as far as it is publicly known, rebuilt as
SYNTHETIC fixtures; they MUST be re-fitted to recorded sandbox replies before any live use.

Mapping:
  auth                 POST /oauth/token (client credentials) -> bearer token, cached in the adapter
  determine()          POST /vertex-restapi/v1/sale  saleMessageType QUOTATION, one 100.00 probe line
                       (rates only; our engine applies the rate, as for every provider)
  commit()             same endpoint, saleMessageType INVOICE, postToJournal=true, documentNumber = our key.
                       409 (document exists) is answered by reading the document back (idempotent retry).
  transaction_state()  GET  /vertex-restapi/v1/sale/{documentNumber}
  void()               POST /vertex-restapi/v1/sale/{documentNumber}/void
  adjust()             saleMessageType RETURN with originalDocumentNumber = original
Errors: 429 -> ProviderRateLimited; other 4xx -> ProviderRefused (definite); 5xx, a reset or a timeout ->
ProviderAmbiguous / ProviderTimeout (settle with transaction_state first). Credentials
("client_id:client_secret[:company]") are used only to get the token and never appear in an error or log.
"""
import json
import logging
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional
from urllib.parse import quote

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

PROVIDER_NAME = "vertex"
#: Placeholder hosts (.example) until a contract names the real tenant host; the live switch is off anyway.
VERTEX_ENDPOINTS = {"SANDBOX": "https://sandbox.vertex-tax.example", "PRODUCTION": "https://calc.vertex-tax.example"}
DEFAULT_COMPANY = "DEFAULT"
DEFAULT_TIMEOUT_SECONDS = 20
PROBE_AMOUNT = Decimal("100")
SALE = "/vertex-restapi/v1/sale"

_REASON_MAP = {"EXEMPT": "EXEMPT", "ZERORATED": "ZERO_RATED", "ZERO_RATED": "ZERO_RATED",
               "NONTAXABLE": "NON_TAXABLE", "NON_TAXABLE": "NON_TAXABLE", "NO_TAX": "NON_TAXABLE",
               "REVERSECHARGE": "REVERSE_CHARGE", "OUTOFSCOPE": "OUT_OF_SCOPE"}


@dataclass
class VertexResponse:
    status: int
    body: dict = field(default_factory=dict)
    headers: dict = field(default_factory=dict)


class DisabledTransport:
    """The live switch, OFF: no network, ever."""

    def __call__(self, method, url, headers, body, timeout):
        raise ProviderRefused("The Vertex live transport is switched off; only a sandbox transport may be injected.")


class VertexAdapter(ProviderAdapter):
    name = PROVIDER_NAME
    version = "vertex-rest-sandbox-1"
    rounding_rule = RoundingRule.PER_LINE
    rounding_mode = RoundingMode.HALF_UP

    def __init__(self, *, endpoint: str, credentials: str, mode: ProviderMode = ProviderMode.COMMIT,
                 transport=None, company_code: Optional[str] = None):
        self.endpoint = endpoint.rstrip("/")
        self.mode = mode
        parts = (credentials or "").split(":")
        self._client = (parts[0], parts[1]) if len(parts) >= 2 and parts[0] and parts[1] else None
        self.company = company_code or (parts[2] if len(parts) > 2 and parts[2] else DEFAULT_COMPANY)
        self.transport = transport or DisabledTransport()
        self._token: Optional[str] = None

    # ── plumbing ────────────────────────────────────────────────────────
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(markets=(("US", "SALES_TAX"), ("CA", "GST"), ("GB", "VAT")), address_validation=False,
                                    exemptions=True, void=True, adjust=True, link_reference=False,
                                    max_requests_per_minute=None, mode=self.mode)

    def _send(self, method: str, path: str, headers: dict, body: Optional[dict]) -> VertexResponse:
        try:
            return self.transport(method, f"{self.endpoint}{path}", headers, body, DEFAULT_TIMEOUT_SECONDS)
        except ProviderError:
            raise
        except TimeoutError:
            raise ProviderTimeout("Vertex did not answer in time.") from None
        except (ConnectionError, OSError):
            raise ProviderAmbiguous("The connection to Vertex failed after the request may have been sent.") from None

    def _bearer(self) -> str:
        if self._token:
            return self._token
        if not self._client:
            raise ProviderRefused("Vertex credentials are not configured.")
        resp = self._send("POST", "/oauth/token", {"Accept": "application/json"},
                          {"grant_type": "client_credentials", "client_id": self._client[0],
                           "client_secret": self._client[1]})
        token = (resp.body or {}).get("access_token") if resp.status == 200 else None
        if not token:
            if resp.status == 429 or resp.status >= 500:
                self._raise_for(resp)
            raise ProviderRefused("Vertex rejected the credentials.")
        self._token = str(token)
        return self._token

    def _call(self, method: str, path: str, body: Optional[dict] = None) -> VertexResponse:
        headers = {"Authorization": f"Bearer {self._bearer()}", "Accept": "application/json",
                   "Content-Type": "application/json"}
        resp = self._send(method, path, headers, body)
        if resp.status == 401:
            self._token = None                                  # expired: one fresh token, one retry
            headers["Authorization"] = f"Bearer {self._bearer()}"
            resp = self._send(method, path, headers, body)
        return resp

    @staticmethod
    def _error_code(resp: VertexResponse) -> str:
        err = (resp.body or {}).get("error") or {}
        return str(err.get("code") or f"HTTP_{resp.status}")[:60]

    def _raise_for(self, resp: VertexResponse):
        """Map a non-success reply; never echoes the body (it can quote input)."""
        if resp.status == 429:
            try:
                delay = int(resp.headers.get("Retry-After", 60))
            except (TypeError, ValueError):
                delay = 60
            raise ProviderRateLimited("Vertex throttled the request.", retry_after_seconds=max(delay, 1))
        if 400 <= resp.status < 500:
            raise ProviderRefused(f"Vertex refused the request ({self._error_code(resp)}).")
        raise ProviderAmbiguous(f"Vertex answered {resp.status}; the outcome is unknown.")

    @staticmethod
    def _doc_path(code: str) -> str:
        return f"{SALE}/{quote(str(code), safe='')}"

    # ── determine ───────────────────────────────────────────────────────
    def determine(self, request: EngineRequest) -> LineResult:
        place = ((request.facts.get("buyer") or {}).get("place_of_supply") or {}).get("address") or {}
        if not place.get("country_code"):
            return LineResult.not_determined("PROVIDER_NO_ADDRESS", "Vertex needs a place-of-supply address.")
        body = {
            "saleMessageType": "QUOTATION", "transactionType": "SALE", "documentNumber": "ZB-ESTIMATE",
            "documentDate": request.tax_date.isoformat(), "currency": {"isoCurrencyCodeAlpha": request.currency},
            "seller": {"company": self.company},
            "customer": {"destination": {"streetAddress1": place.get("line1"), "city": place.get("city"),
                                         "mainDivision": place.get("subdivision_code"), "country": place["country_code"],
                                         "postalCode": place.get("postal_code")}},
            "lineItems": [{"lineItemNumber": 1, "quantity": {"value": 1}, "extendedPrice": str(PROBE_AMOUNT),
                           "product": {"productClass": request.line.tax_code},
                           "taxIncluded": bool(request.line.is_tax_inclusive)}],
        }
        try:
            resp = self._call("POST", SALE, body)
        except ProviderError as exc:
            return LineResult.not_determined("PROVIDER_UNAVAILABLE", f"Vertex estimate failed: {type(exc).__name__}.")
        if resp.status >= 300:
            return LineResult.not_determined("PROVIDER_UNAVAILABLE", f"Vertex estimate refused ({self._error_code(resp)}).")
        lines = (resp.body or {}).get("lineItems") or []
        if not lines:
            return LineResult.not_determined("PROVIDER_EMPTY", "Vertex returned no line.")
        taxes = lines[0].get("taxes") or []
        components, unmapped = [], False
        for t in taxes:
            if Decimal(str(t.get("effectiveRate", 0))) == 0 and Decimal(str(t.get("calculatedTax", 0))) == 0:
                continue
            act = self._activation_for(t, request.activations)
            if act is None:
                unmapped = True
                continue
            components.append(ComponentResult(
                component_code=self.component_code(t), rate_percent=Decimal(str(t["effectiveRate"])) * 100,
                rate_source="PROVIDER", label=(t.get("jurisdiction") or {}).get("name"),
                jurisdiction_id=act.jurisdiction_id, tax_type_id=act.tax_type_id, activation_id=act.id,
                provider_tax_amount=Decimal(str(t.get("calculatedTax", 0)))))
        ids = None
        if unmapped:
            from app.modules.tax.registry_models import TaxJurisdiction
            found = []
            for t in taxes:
                if self._activation_for(t, request.activations) is None and request.db is not None:
                    j = request.db.query(TaxJurisdiction).filter(TaxJurisdiction.code.in_(list(self._codes(t)))).first()
                    if j is not None:
                        found.append(j.id)
            if not found:
                return LineResult.not_determined("PROVIDER_COMPONENT_UNMAPPED",
                                                 "Vertex returned a tax component we cannot map to a jurisdiction.")
            ids = found
        reason = None
        if not components and taxes:
            raw = taxes[0].get("exemptReasonCode") or taxes[0].get("taxResult") or ""
            reason = _REASON_MAP.get(str(raw).replace(" ", "").upper())
        doc_date = (resp.body or {}).get("documentDate")
        return LineResult(
            # An untaxed reply stays STANDARD here: the determination gate then demands a recognised reason
            # code or sends the line to review. It is never taken as 0%.
            outcome=TaxOutcome.STANDARD, explanation_code="PROVIDER_STANDARD", components=components,
            legal_reason="Vertex sandbox determination.",
            provider_tax_date=date.fromisoformat(doc_date[:10]) if doc_date else None,
            provider_currency=((resp.body or {}).get("currency") or {}).get("isoCurrencyCodeAlpha"),
            provider_line_tax=Decimal(str(lines[0].get("totalTax", 0))), reason_code=reason,
            applied_jurisdiction_ids=ids)

    @staticmethod
    def component_code(tax: dict) -> str:
        return str((tax.get("imposition") or {}).get("name") or (tax.get("jurisdiction") or {}).get("name") or "UNKNOWN")

    @staticmethod
    def _codes(tax: dict) -> set:
        j = tax.get("jurisdiction") or {}
        country, region = j.get("country"), j.get("mainDivision")
        return {str(j["jurisdictionId"]) if j.get("jurisdictionId") is not None else None, country,
                f"{country}-{region}" if region else None} - {None}

    @classmethod
    def _activation_for(cls, tax: dict, activations) -> Optional[object]:
        codes = cls._codes(tax)
        name = str((tax.get("imposition") or {}).get("name") or "").upper()
        kind = str((tax.get("impositionType") or {}).get("userDefined") or "").upper()
        for a in activations:
            if a.jurisdiction is None or a.jurisdiction.code not in codes:
                continue
            tcode = (a.tax_type.code if a.tax_type else "").upper()
            if not tcode or tcode in name or tcode == kind or name.endswith(tcode):
                return a
        return None

    # ── commit / state / void / adjust ──────────────────────────────────
    def _document(self, message_type: str, key: str, payload: dict, original: Optional[str] = None) -> dict:
        buyer = (payload.get("buyer") or {}).get("address") or {}
        seller = payload.get("seller") or {}
        body = {
            "saleMessageType": message_type, "transactionType": "SALE", "documentNumber": key,
            "documentDate": payload.get("tax_date"), "postToJournal": True,
            "currency": {"isoCurrencyCodeAlpha": payload.get("currency")},
            "seller": {"company": self.company,
                       "physicalOrigin": {"country": seller.get("country_code"), "mainDivision": seller.get("subdivision_code")}},
            "customer": {"customerCode": (payload.get("buyer") or {}).get("customer_ref") or "ZB-CUSTOMER",
                         "destination": {"streetAddress1": buyer.get("line1"), "streetAddress2": buyer.get("line2"),
                                         "city": buyer.get("city"), "mainDivision": buyer.get("subdivision_code"),
                                         "country": buyer.get("country_code"), "postalCode": buyer.get("postal_code")}},
            "lineItems": [{
                "lineItemNumber": l["line_id"], "quantity": {"value": l["quantity"]}, "extendedPrice": l["net_amount"],
                "product": {"productClass": l.get("tax_code")}, "taxIncluded": bool(l.get("is_tax_inclusive")),
                # What we expect the provider to charge, per component: audit trail for the drift check.
                "userDefined": {"expected": json.dumps({c["component_code"]: c["tax_amount"] for c in l.get("components", [])},
                                                       separators=(",", ":"), sort_keys=True)[:250]},
            } for l in payload.get("lines", [])],
        }
        if original:
            body["originalDocumentNumber"] = original
        return body

    def commit(self, *, idempotency_key: str, payload: dict, quote_ref: str = None) -> str:
        if self.mode == ProviderMode.ESTIMATE_ONLY:
            raise ProviderRefused("This connection is estimate-only and can never commit.")
        resp = self._call("POST", SALE, self._document("INVOICE", idempotency_key, payload))
        return self._created_code(resp, idempotency_key)

    def _created_code(self, resp: VertexResponse, key: str) -> str:
        if resp.status in (200, 201):
            return str((resp.body or {}).get("documentNumber") or key)
        if resp.status == 409:                       # document exists: the retry of the same key
            existing = self._call("GET", self._doc_path(key))
            if existing.status == 200:
                return str((existing.body or {}).get("documentNumber") or key)
            self._raise_for(existing)
        self._raise_for(resp)

    def transaction_state(self, *, idempotency_key: str) -> ProviderTransaction:
        resp = self._call("GET", self._doc_path(idempotency_key))
        if resp.status == 404:
            return ProviderTransaction(state=RemoteTransactionState.NOT_FOUND)
        if resp.status != 200:
            if 400 <= resp.status < 500 and resp.status != 429:
                raise ProviderError(f"Vertex state lookup failed ({self._error_code(resp)}).")
            self._raise_for(resp)
        b = resp.body or {}
        voided = str(b.get("status") or "").upper() in ("VOIDED", "DELETED", "CANCELLED")
        components: dict = {}
        for line in b.get("lineItems") or []:
            for t in line.get("taxes") or []:
                code = self.component_code(t)
                components[code] = components.get(code, Decimal("0")) + Decimal(str(t.get("calculatedTax", 0)))
        total_tax = Decimal(str(b.get("totalTax", 0)))
        return ProviderTransaction(
            state=RemoteTransactionState.VOIDED if voided else RemoteTransactionState.COMMITTED,
            transaction_id=str(b.get("documentNumber") or idempotency_key),
            currency=(b.get("currency") or {}).get("isoCurrencyCodeAlpha"),
            tax_date=date.fromisoformat(b["documentDate"][:10]) if b.get("documentDate") else None,
            total_tax=total_tax, total_amount=Decimal(str(b.get("subTotal", 0))) + total_tax, components=components)

    def void(self, *, transaction_id: str, idempotency_key: str, reason: str) -> None:
        resp = self._call("POST", f"{self._doc_path(transaction_id)}/void", {"reason": "DocVoided"})
        if resp.status in (200, 201):
            return
        if resp.status == 404:
            raise ProviderError("Vertex holds no such transaction to void.")
        self._raise_for(resp)

    def adjust(self, *, transaction_id: str, idempotency_key: str, payload: dict) -> str:
        original = self._call("GET", self._doc_path(transaction_id))
        if original.status == 404:
            raise ProviderRefused("The original transaction is unknown to Vertex.")
        if original.status != 200:
            self._raise_for(original)
        resp = self._call("POST", SALE, self._document("RETURN", idempotency_key, payload, original=transaction_id))
        return self._created_code(resp, idempotency_key)

    def test_connection(self) -> dict:
        try:
            self._bearer()
        except ProviderError as exc:
            return {"ok": False, "detail": f"unreachable or rejected ({type(exc).__name__})"}
        return {"ok": True, "detail": "Vertex sandbox reachable"}


def vertex_factory(*, endpoint: str, credentials: str, mode: ProviderMode, transport=None) -> VertexAdapter:
    return VertexAdapter(endpoint=endpoint, credentials=credentials, mode=mode, transport=transport)


def register_vertex() -> None:
    """Registered at import. Endpoints are fixed here; the transport stays disabled until a reviewed live
    transport exists."""
    PROVIDER_REGISTRY[PROVIDER_NAME] = ProviderDefinition(name=PROVIDER_NAME, factory=vertex_factory,
                                                          endpoints=dict(VERTEX_ENDPOINTS))


register_vertex()
