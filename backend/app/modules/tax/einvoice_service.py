"""
app/modules/tax/einvoice_service.py
-----------------------------------
India e-invoice flow (P1-5; Doc 02 "IRP workflow"), on top of the gateway contract (irp_contract.py).

Order of events for an invoice that needs an IRN:
  1. applicability: an APPROVED, effective-dated obligation for the seller entity covers the document
     type AND the buyer is identified by a GSTIN (B2B). Never inferred from tenant revenue.
  2. freeze the statutory payload (digest) and persist the record before any call.
  3. submit Generate IRN. After a timeout or any unknown outcome, Get IRN by document BEFORE any
     resubmission; a payload that may already be registered is never changed.
  4. on success check the IRN (recomputed locally), the signed QR and the document identity, then store
     IRN, AckNo, AckDt, signed invoice, signed QR and the response digest.
  5. the invoice is issued only after all of this (the caller moves the operation to ISSUED).

Fail closed: no gateway, switched off, rejected, unknown, mismatched = no IRN = the invoice is not issued.
A definite rejection (StatutoryRejected) holds the operation; an unknown outcome (StatutoryPending) leaves
it STATUTORY_PENDING. A cancelled IRN's document identity is never reused. Every query is scoped by
organization_id.
"""
import hashlib
import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.tax.einvoice_models import EInvoiceObligation, EInvoiceRecord, EInvoiceState
from app.modules.tax.enums import RegistrationStatus, TenantApprovalStatus, VerificationStatus
from app.modules.tax.identifier_crypto import identifier_hash, last4
from app.modules.tax.india_gst import check_gstin, check_hsn_sac, state_code
from app.modules.tax.irp_contract import (
    CANCEL_WINDOW_HOURS, IrpAck, IrpAmbiguous, IrpCancelRefused, IrpDuplicate, IrpGateway, IrpRejected, IrpUnavailable,
    resolve_gateway,
)

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "1.1"
IRP_DOC_TYPES = {"invoice": "INV", "credit_note": "CRN", "debit_note": "DBN"}
_DOC_NO = re.compile(r"^[A-Z0-9][A-Z0-9/-]{0,15}$")


class StatutoryPending(BadRequestException):
    """The authority's outcome is unknown or it cannot be asked: the operation stays STATUTORY_PENDING."""

    def __init__(self, message: str, code: str = "IRP_PENDING"):
        super().__init__(message)
        self.code = code


class StatutoryRejected(BadRequestException):
    """The authority refused, or what it returned does not match: the operation is HELD."""

    def __init__(self, message: str, code: str = "IRP_REJECTED"):
        super().__init__(message)
        self.code = code


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def financial_year(day: date) -> str:
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{str(start + 1)[2:]}"


def expected_irn(gstin: str, fy: str, doc_type: str, number: str) -> str:
    """The IRN is the SHA-256 of seller GSTIN + financial year + document type + number."""
    return hashlib.sha256(f"{gstin}{fy}{doc_type}{number}".encode()).hexdigest()


def _digest(payload: dict) -> str:
    body = {k: v for k, v in payload.items() if k != "Digest"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def _money(value) -> str:
    return str(Decimal(str(value)).quantize(Decimal("0.01")))


class EInvoiceService:
    def __init__(self, db: Session, gateway: Optional[IrpGateway] = None, now=None):
        self.db = db
        self._gateway = gateway
        self.now = now or _now

    def gateway(self) -> IrpGateway:
        return self._gateway or resolve_gateway()

    # ── obligations (tenant maker-checker) ───────────────────────────────
    def propose_obligation(self, organization_id: int, actor_id: int, *, seller_entity_id: int,
                           effective_from: date, document_types: list, turnover_evidence_ref: str,
                           effective_to: Optional[date] = None) -> EInvoiceObligation:
        from app.modules.tax.models import SellerLegalEntity

        entity = self.db.query(SellerLegalEntity).filter(SellerLegalEntity.id == seller_entity_id,
                                                         SellerLegalEntity.organization_id == organization_id).first()
        if entity is None:
            raise NotFoundException("Seller legal entity", seller_entity_id)
        types = sorted({t for t in document_types or []})
        if not types or any(t not in IRP_DOC_TYPES for t in types):
            raise BadRequestException("Choose covered document types from: invoice, credit_note, debit_note.")
        if not (turnover_evidence_ref or "").strip():
            raise BadRequestException("An e-invoice obligation needs a reference to the PAN-level turnover evidence.")
        if effective_to is not None and effective_to <= effective_from:
            raise BadRequestException("effective_to must be after effective_from.")
        row = EInvoiceObligation(organization_id=organization_id, seller_entity_id=seller_entity_id,
                                 effective_from=effective_from, effective_to=effective_to, document_types=types,
                                 turnover_evidence_ref=turnover_evidence_ref.strip(),
                                 status=TenantApprovalStatus.PROPOSED, proposed_by=actor_id, created_at=self.now())
        self.db.add(row)
        self.db.commit()
        return row

    def decide_obligation(self, organization_id: int, actor_id: int, obligation_id: int, *, approve: bool,
                          reason: Optional[str] = None) -> EInvoiceObligation:
        row = self._obligation(organization_id, obligation_id)
        if row.status != TenantApprovalStatus.PROPOSED:
            raise BadRequestException(f"Obligation {row.id} is {row.status.name}, not PROPOSED.")
        if row.proposed_by is not None and row.proposed_by == actor_id:
            raise BadRequestException("You proposed this obligation; a different user must decide it.")
        row.status = TenantApprovalStatus.APPROVED if approve else TenantApprovalStatus.REJECTED
        row.approved_by, row.approved_at, row.decision_reason = actor_id, self.now(), reason
        self.db.commit()
        return row

    def _obligation(self, organization_id: int, obligation_id: int) -> EInvoiceObligation:
        row = self.db.query(EInvoiceObligation).filter(EInvoiceObligation.id == obligation_id,
                                                       EInvoiceObligation.organization_id == organization_id).first()
        if row is None:
            raise NotFoundException("E-invoice obligation", obligation_id)
        return row

    def obligation_applies(self, organization_id: int, seller_entity_id: Optional[int], document_type: str,
                           day: date) -> bool:
        if seller_entity_id is None:
            return False
        for o in self.db.query(EInvoiceObligation).filter(
                EInvoiceObligation.organization_id == organization_id,
                EInvoiceObligation.seller_entity_id == seller_entity_id,
                EInvoiceObligation.status == TenantApprovalStatus.APPROVED):
            if o.effective_from <= day and (o.effective_to is None or day < o.effective_to) \
                    and document_type in (o.document_types or []):
                return True
        return False

    # ── applicability and payload ────────────────────────────────────────
    def _buyer_gstin(self, organization_id: int, customer_id: int) -> Optional[str]:
        from app.modules.tax.models import CustomerTaxId

        rows = self.db.query(CustomerTaxId).filter(
            CustomerTaxId.organization_id == organization_id, CustomerTaxId.customer_id == customer_id,
            CustomerTaxId.superseded_at.is_(None)).order_by(CustomerTaxId.id.desc()).all()
        gstins = [r for r in rows if (r.id_type or "").upper() in ("GSTIN", "GST")]
        if not gstins:
            return None
        row = gstins[0]
        if row.verification_status in (VerificationStatus.NOT_VALID, VerificationStatus.INVALID) \
                or not check_gstin(row.value_raw).ok:
            raise StatutoryRejected("The buyer's GSTIN is not valid; correct the customer's tax ID.",
                                    "BUYER_GSTIN_NOT_VALID")
        return row.value_normalized

    def needs_irn(self, organization_id: int, invoice, document_type: str = "invoice") -> bool:
        """An approved obligation covers this document AND the buyer is a GSTIN (B2B) buyer."""
        day = invoice.issue_date
        if not self.obligation_applies(organization_id, invoice.seller_entity_id, document_type, day):
            return False
        if self._buyer_gstin(organization_id, invoice.customer_id) is not None:
            return True
        return self._export_in_scope(organization_id, invoice)

    # ── exports (flag india_einvoice_exports, default OFF) ───────────────
    EXPORT_FLAG = "india_einvoice_exports"

    def _sac_flag_active(self, organization_id: int) -> bool:
        """The named 4-digit refusal only appears once the tenant has the SAC flag in audit or enforce; with it off the old code stays."""
        from app.core import rollout

        try:
            return rollout.effective(self.db, "india_sac_digits_by_turnover", organization_id)[0] in ("audit", "enforce")
        except Exception:  # noqa: BLE001
            return False

    def _switch_on(self, key: str, organization_id: int) -> bool:
        from app.core import rollout

        try:
            return rollout.effective(self.db, key, organization_id)[0] == "on"
        except Exception:  # noqa: BLE001  an unreadable flag never switches new behaviour on
            return False

    def _export_flag_on(self, organization_id: int) -> bool:
        return self._switch_on(self.EXPORT_FLAG, organization_id)

    def form_for(self, organization_id: int) -> str:
        """The form a new e-invoice of this tenant is built in: the earlier payload, or (flag india_einvoice_inv01_v12, default
        OFF) the version of the complete FORM GST INV-01 that is set up."""
        from app.modules.tax import einvoice_inv01

        return einvoice_inv01.configured_version() if self._switch_on(einvoice_inv01.FLAG, organization_id) else einvoice_inv01.FLAT

    def is_export(self, organization_id: int, invoice) -> bool:
        """An export: the buyer has no GSTIN AND the recorded billing address and the supply address (service location, else
        billing) are all known and outside India. Anything unknown is NOT an export (never guessed)."""
        from app.modules.tax.enums import AddressRole
        from app.modules.tax.models import CustomerTaxAddress

        rows = self.db.query(CustomerTaxAddress).filter(
            CustomerTaxAddress.organization_id == organization_id, CustomerTaxAddress.customer_id == invoice.customer_id,
            CustomerTaxAddress.superseded_at.is_(None)).all()
        by_role = {r.role: (r.country_code or "").upper() for r in rows}
        billing = by_role.get(AddressRole.BILLING)
        supply = by_role.get(AddressRole.SERVICE_LOCATION) or billing
        return bool(billing) and bool(supply) and billing != "IN" and supply != "IN"

    def _export_in_scope(self, organization_id: int, invoice) -> bool:
        """13/2020-CT p.1 (IN-05a) and 04/2026-CT p.1 (ii) (IN-05c): "supply of goods or services or both for exports"."""
        return self._export_flag_on(organization_id) and self.is_export(organization_id, invoice)

    def _seller_gstin(self, organization_id: int, seller_entity_id: int, day: date) -> str:
        from app.modules.tax.models import EntityTaxRegistration
        from app.modules.tax.registry_models import TaxJurisdiction

        for r in self.db.query(EntityTaxRegistration).filter(
                EntityTaxRegistration.organization_id == organization_id,
                EntityTaxRegistration.seller_entity_id == seller_entity_id,
                EntityTaxRegistration.status == RegistrationStatus.ACTIVE).order_by(EntityTaxRegistration.id):
            j = self.db.get(TaxJurisdiction, r.jurisdiction_id)
            if j is None or j.code != "IN" or r.valid_from > day or (r.valid_to is not None and day >= r.valid_to):
                continue
            if r.verification_status in (VerificationStatus.NOT_VALID, VerificationStatus.INVALID) \
                    or not check_gstin(r.registration_number).ok:
                raise StatutoryRejected("The seller's GSTIN is not valid; correct the registration.",
                                        "SELLER_GSTIN_NOT_VALID")
            return r.registration_number
        raise StatutoryRejected("The seller entity has no active GSTIN registration for this date.",
                                "SELLER_GSTIN_MISSING")

    def details_warning(self, organization_id: int, invoice) -> Optional[tuple]:
        """(message, blocks) for the page of a draft that needs an e-invoice: what is missing or recommended in the company's and
        the customer's details, before anything is sent. None with the flag off, or when there is nothing to say."""
        from app.modules.tax import einvoice_inv01

        if not self._switch_on(einvoice_inv01.FLAG, organization_id):
            return None
        try:
            if not self.needs_irn(organization_id, invoice):
                return None
            buyer = self._buyer_gstin(organization_id, invoice.customer_id)
            if buyer is None:                                    # an export: refused when it is finalized
                return None
            seller = self._seller_gstin(organization_id, invoice.seller_entity_id, invoice.issue_date)
            problems, _, _ = einvoice_inv01.check_parties(self.db, organization_id, invoice, seller, buyer)
        except StatutoryRejected as exc:
            return exc.message, True
        message = problems.message()
        return (message, problems.blocks) if message else None

    def _line_sac(self, organization_id: int, ql) -> str:
        from app.modules.tax.classification_service import ClassificationService

        cls = ClassificationService(self.db).current(organization_id, ql.product_id) if ql.product_id else None
        hsn = getattr(cls, "hsn_sac_code", None)
        problem = check_hsn_sac(hsn, True)
        if problem == "SAC_INVALID" and re.match(r"^99\d{2}$", (hsn or "").strip()) and self._sac_flag_active(organization_id):
            # No SAC relief is ever applied here. Six digits is Zoiko's own choice (DEC-2026-12-29-IN-PARTB), not a legal claim: the
            # two turnover tests look at different years, so a seller in the 4-digit band can still have to e-invoice.
            raise StatutoryRejected(f"Line {ql.line_number} has a 4-digit SAC. Zoiko sends 6-digit SAC codes on e-invoices. "
                                    "Enter the 6-digit SAC on the product.", "SAC_SIX_DIGITS_REQUIRED_FOR_EINVOICE")
        if problem:
            raise StatutoryRejected(f"Line {ql.line_number} has no valid SAC ({problem}).", problem)
        return hsn

    def build_payload(self, organization_id: int, invoice, quote, document_type: str = "invoice",
                      form: Optional[str] = None) -> dict:
        """form: only for a document already sent once, to rebuild it in the form it was sent in. Otherwise the tenant's form."""
        from app.modules.billing.models import InvoiceItem
        from app.modules.tax import einvoice_inv01
        from app.modules.tax.document_statutory import india_place_of_supply

        seller = self._seller_gstin(organization_id, invoice.seller_entity_id, invoice.issue_date)
        buyer = self._buyer_gstin(organization_id, invoice.customer_id)
        if buyer is None and self._export_in_scope(organization_id, invoice):
            # Sources IN-05a / IN-05c say exports are e-invoiced, but the originals we hold do not give the INV-01 export fields
            # (IN-15 is quoted by its heading only): the buyer GSTIN/state placeholders, the supply type with or without payment of
            # tax, the port and shipping details. Nothing is guessed. See docs/tax-implementation/INDIA_D1_D3_PLAN.md section 4.
            raise StatutoryRejected("This is an export. The e-invoice fields for an export (buyer identifier and state, supply type "
                                    "with or without payment of tax, port details) are not yet taken from an approved source, so it "
                                    "cannot be sent to the tax authority. The invoice is held.", "EXPORT_FIELD_NEEDS_SOURCE")
        number = (invoice.invoice_number or "").strip().upper()
        if not _DOC_NO.match(number):
            raise StatutoryRejected("The document number must be 1-16 characters (letters, digits, / and -) for the "
                                    "authority.", "DOC_NUMBER_INVALID")
        pos = india_place_of_supply(quote)
        if pos is None:
            raise StatutoryRejected("The place-of-supply state is missing or unknown.", "PLACE_OF_SUPPLY_MISSING")
        form = form or self.form_for(organization_id)
        if form != einvoice_inv01.FLAT:
            return einvoice_inv01.build(self.db, organization_id, invoice, quote, document_type=document_type, version=form,
                                        seller_gstin=seller, buyer_gstin=buyer, pos=pos,
                                        sac_for_line=lambda ql: self._line_sac(organization_id, ql))
        items = {i.id: i for i in self.db.query(InvoiceItem).filter(InvoiceItem.invoice_id == invoice.id,
                                                                    InvoiceItem.organization_id == organization_id)}
        lines, totals = [], {"AssVal": Decimal("0"), "CgstVal": Decimal("0"), "SgstVal": Decimal("0"),
                             "IgstVal": Decimal("0"), "TotInvVal": Decimal("0")}
        for ql in sorted(quote.lines, key=lambda x: x.line_number):
            item = items.get(ql.document_line_id)
            hsn = self._line_sac(organization_id, ql)
            entry = {"SlNo": str(ql.line_number), "PrdDesc": (getattr(item, "description", "") or "")[:300],
                     "HsnCd": hsn, "Qty": str(ql.quantity), "AssAmt": _money(ql.taxable_base),
                     "CgstRt": "0", "CgstAmt": "0.00", "SgstRt": "0", "SgstAmt": "0.00", "IgstRt": "0", "IgstAmt": "0.00",
                     "TotItemVal": _money(ql.line_total)}
            for c in ql.components:
                key = {"IN-CGST": "Cgst", "IN-SGST": "Sgst", "IN-UTGST": "Sgst", "IN-IGST": "Igst"}.get(c.component_code)
                if key is None:
                    raise StatutoryRejected(f"Tax component {c.component_code} is not an Indian GST component.",
                                            "COMPONENT_NOT_GST")
                entry[f"{key}Rt"] = str(c.rate_percent)
                entry[f"{key}Amt"] = _money(c.tax_amount)
                totals[f"{key}Val"] += Decimal(str(c.tax_amount))
            totals["AssVal"] += Decimal(str(ql.taxable_base))
            totals["TotInvVal"] += Decimal(str(ql.line_total))
            lines.append(entry)
        if not lines:
            raise StatutoryRejected("The document has no lines.", "NO_LINES")
        payload = {"Version": SCHEMA_VERSION, "DocType": IRP_DOC_TYPES[document_type], "DocNo": number,
                   "DocDate": invoice.issue_date.isoformat(), "FinancialYear": financial_year(invoice.issue_date),
                   "SellerGstin": seller, "BuyerGstin": buyer, "PlaceOfSupply": pos, "Currency": quote.currency,
                   "Items": lines, "Totals": {k: _money(v) for k, v in totals.items()}}
        payload["Digest"] = _digest(payload)
        return payload

    # ── registration ─────────────────────────────────────────────────────
    def record_for(self, organization_id: int, document_type: str, document_id: int) -> Optional[EInvoiceRecord]:
        return self.db.query(EInvoiceRecord).filter(
            EInvoiceRecord.organization_id == organization_id, EInvoiceRecord.document_type == document_type,
            EInvoiceRecord.document_id == document_id).first()

    PARK_ALERT_KEY = "cert.parked_einvoice"

    def _certification_gate(self, record: Optional[EInvoiceRecord], quote) -> None:
        """R2-2: the E_INVOICE certification flag, checked before a record is created or anything is sent.
        Lookups and cancellation of an already registered IRN are never gated (they do not come through here).
        A job already in flight (a record exists but is not registered) is PARKED with an alert, untouched; it
        resumes on the next finalize once the flag is restored. A new registration is refused."""
        from app.modules.tax import certification_enforcement as cert
        from app.modules.tax.certification_models import CapabilityFlag
        from app.modules.tax.certification_resolver import DOC_E_INVOICE

        outcome = cert.check_quote(self.db, quote, "tax.einvoice.register", document_capability=DOC_E_INVOICE,
                                   flag=CapabilityFlag.E_INVOICE, commit_on_block=True)
        if outcome is None:                                   # no governed engine: nothing to certify here
            outcome = cert.evaluate(self.db, CapabilityFlag.E_INVOICE, "tax.einvoice.register", [dict()],
                                    commit_on_block=True)
        if not outcome.blocked:
            if record is not None:
                cert.clear_parked_alert(self.db, self.PARK_ALERT_KEY)
            return
        if record is not None:
            cert.raise_parked_alert(self.db, self.PARK_ALERT_KEY, "Tax: e-invoice registration is parked by certification",
                                    "One or more e-invoice registrations are parked because the E_INVOICE "
                                    "certification flag is off. Nothing is cancelled; they resume when it is restored.")
            self.db.commit()
            raise StatutoryPending(outcome.message + " The registration is parked and resumes when the flag is "
                                   "restored.", "CERT_E_INVOICE_PARKED")
        raise StatutoryRejected(outcome.message, "CERT_E_INVOICE_OFF")

    def register(self, organization_id: int, actor_id: Optional[int], invoice, quote, *,
                 document_type: str = "invoice", operation_id: Optional[str] = None) -> EInvoiceRecord:
        """Register (or recover) the IRN. Returns a REGISTERED record, or raises StatutoryPending /
        StatutoryRejected. Everything that must survive the caller's rollback is committed first."""
        record = self.record_for(organization_id, document_type, invoice.id)
        if record is not None and record.state == EInvoiceState.REGISTERED:
            return record
        if record is not None and record.state == EInvoiceState.CANCELLED:
            raise StatutoryRejected("This document's IRN was cancelled and its number cannot be reused; issue a new "
                                    "document.", "IRN_CANCELLED_IDENTITY")
        self._certification_gate(record, quote)
        try:
            gateway = self.gateway()
        except IrpUnavailable as exc:
            raise StatutoryPending(f"The tax authority gateway cannot be reached: {exc}", exc.code) from None
        from app.modules.tax import einvoice_inv01

        # A document already sent keeps the form it was sent in, so switching the form or its version never changes the frozen
        # payload: the authority is asked about it first, as for any unknown outcome.
        sent = record is not None and record.attempts > 0 and record.state == EInvoiceState.PENDING and record.payload_json
        payload = self.build_payload(organization_id, invoice, quote, document_type,
                                     form=einvoice_inv01.form_of(sent) if sent else None)
        digest = payload.get("Digest") or _digest(payload)           # the complete form is stored exactly as sent, without ours
        now = self.now()
        if record is None:
            ident = einvoice_inv01.identity(payload)
            seller = ident["SellerGstin"]
            record = EInvoiceRecord(
                organization_id=organization_id, document_type=document_type, document_id=invoice.id,
                seller_gstin=seller, seller_gstin_hash=identifier_hash(organization_id, "GSTIN", seller),
                seller_gstin_last4=last4(seller), financial_year=ident["FinancialYear"], doc_number=ident["DocNo"],
                state=EInvoiceState.PENDING, payload_json=payload, payload_digest=digest, attempts=0,
                operation_id=operation_id, created_by=actor_id, created_at=now, updated_at=now)
            self.db.add(record)
        elif digest != record.payload_digest:
            if record.attempts > 0 and record.state == EInvoiceState.PENDING:
                raise StatutoryPending("A previous attempt may already be registered; the frozen payload cannot "
                                       "change until the authority's answer is known.", "IRP_PAYLOAD_FROZEN")
            record.payload_json, record.payload_digest = payload, digest      # corrected before registration
        record.operation_id = operation_id or record.operation_id
        self.db.commit()

        if record.payload_json is None or record.seller_gstin is None:
            # Stored under a key this environment does not have. Never ask or send with an empty value.
            raise StatutoryPending("The stored e-invoice data cannot be read, so nothing is sent to the tax authority. "
                                   "Contact Zoiko support.", "EINVOICE_PAYLOAD_UNREADABLE")
        if record.attempts > 0 and record.state == EInvoiceState.PENDING:
            known = self._lookup(gateway, record)            # unknown outcome: ask before any resubmission
            if known is not None:
                return self._adopt(record, known)
        record.attempts += 1
        record.state, record.updated_at = EInvoiceState.PENDING, self.now()
        self.db.commit()
        try:
            ack = gateway.generate_irn(record.payload_json)
        except IrpDuplicate as dup:
            return self._adopt(record, dup.ack)
        except IrpRejected as exc:
            record.state, record.last_error_code, record.updated_at = EInvoiceState.REJECTED, exc.code, self.now()
            self.db.commit()
            raise StatutoryRejected(f"The tax authority rejected the invoice ({exc.code}); correct it and finalize "
                                    "again.", exc.code) from None
        except Exception as exc:                              # noqa: BLE001  any unknown outcome is ambiguous
            code = getattr(exc, "code", "IRP_UNKNOWN")
            record.last_error_code, record.updated_at = code, self.now()
            self.db.commit()
            if not isinstance(exc, IrpAmbiguous):
                logger.exception("IRP generate failed unexpectedly for %s %s", document_type, invoice.id)
            known = self._lookup(gateway, record, swallow=True)
            if known is not None:
                return self._adopt(record, known)
            raise StatutoryPending("The tax authority's answer is not known yet; finalize again to check before "
                                   "anything is resubmitted.", code) from None
        return self._adopt(record, ack)

    def _lookup(self, gateway: IrpGateway, record: EInvoiceRecord, swallow: bool = False) -> Optional[IrpAck]:
        try:
            return gateway.get_irn_by_document(record.seller_gstin, record.financial_year,
                                               _irp_type(record.document_type), record.doc_number)
        except Exception as exc:                              # noqa: BLE001
            if swallow:
                return None
            raise StatutoryPending("The tax authority cannot be asked right now; nothing is resubmitted until it "
                                   "answers.", getattr(exc, "code", "IRP_LOOKUP_UNAVAILABLE")) from None

    def _adopt(self, record: EInvoiceRecord, ack: IrpAck) -> EInvoiceRecord:
        """Validate the authority's answer, then store it."""
        gateway = self.gateway()
        irp_type = _irp_type(record.document_type)
        problems = []
        if ack.irn != expected_irn(record.seller_gstin, record.financial_year, irp_type, record.doc_number):
            problems.append("IRN_MISMATCH")
        elif not gateway.verify_signed_qr(ack, seller_gstin=record.seller_gstin, doc_number=record.doc_number):
            problems.append("QR_MISMATCH")
        if problems:
            record.state, record.last_error_code, record.updated_at = (EInvoiceState.REVIEW_REQUIRED, problems[0],
                                                                       self.now())
            self.db.commit()
            raise StatutoryRejected("The authority's answer does not match the invoice (IRN or signed QR); it needs "
                                    "review before the invoice can be issued.", problems[0])
        record.irn, record.ack_no, record.ack_date = ack.irn, ack.ack_no, ack.ack_date
        record.signed_invoice, record.signed_qr, record.response_digest = ack.signed_invoice, ack.signed_qr, ack.response_digest
        record.state, record.last_error_code, record.updated_at = EInvoiceState.REGISTERED, None, self.now()
        self.db.commit()
        return record

    # ── cancellation ─────────────────────────────────────────────────────
    def cancel(self, organization_id: int, document_type: str, document_id: int, *, reason_code: str,
               remarks: str) -> EInvoiceRecord:
        record = self.record_for(organization_id, document_type, document_id)
        if record is None or record.state != EInvoiceState.REGISTERED:
            raise BadRequestException("Only a registered IRN can be cancelled.")
        if self.now() - _aware(record.ack_date) > timedelta(hours=CANCEL_WINDOW_HOURS):
            raise BadRequestException("The IRN cancellation window has closed; issue a credit or debit note instead.")
        try:
            self.gateway().cancel_irn(record.irn, reason_code, remarks, self.now())
        except IrpCancelRefused as exc:
            raise BadRequestException(f"The tax authority refused the cancellation ({exc.code}); issue a credit or "
                                      "debit note instead.") from None
        except IrpAmbiguous as exc:
            raise BadRequestException("The tax authority could not be asked; the IRN is unchanged. Try again.") from None
        record.state, record.cancelled_at, record.cancel_reason = EInvoiceState.CANCELLED, self.now(), remarks[:200]
        record.updated_at = self.now()
        self.db.commit()
        return record


def _irp_type(document_type: str) -> str:
    return IRP_DOC_TYPES[document_type]


def view_record(row: EInvoiceRecord) -> dict:
    """What a tenant sees: state, IRN, ack and the authority-signed QR. Never the GSTIN in full."""
    return {"id": row.id, "document_type": row.document_type, "document_id": row.document_id,
            "state": row.state.name, "financial_year": row.financial_year, "doc_number": row.doc_number,
            "seller_gstin_last4": row.seller_gstin_last4, "irn": row.irn, "ack_no": row.ack_no,
            "ack_date": row.ack_date, "signed_qr": row.signed_qr, "last_error_code": row.last_error_code,
            "attempts": row.attempts, "cancelled_at": row.cancelled_at}
