"""tests/test_tax_india_einvoice.py
P1-5: IRP gateway contract with a fake: IRN, QR, ack, cancel window, STATUTORY_PENDING, fail closed, live OFF.
The finalize flow runs in the GB governed test world with Indian facts layered on (the payload builder is
unit-tested separately against hand-made quote lines)."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from app.core.exceptions import BadRequestException
from app.modules.billing.models import InvoiceStatus
from app.modules.tax import irp_contract
from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
from app.modules.tax.classification_service import ClassificationService
from app.modules.tax.einvoice_models import EInvoiceRecord, EInvoiceState
from app.modules.tax.einvoice_service import (
    EInvoiceService, StatutoryPending, StatutoryRejected, expected_irn, financial_year,
)
from app.modules.tax.enums import VerificationStatus
from app.modules.tax.india_gst import gstin_check_char
from app.modules.tax.operation_models import OperationState, TaxOperation
from app.modules.tax.policy_models import TaxCode
from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.conftest import make_customer, make_organization
from tests.fixtures.irp_fake_gateway import FakeIrpGateway
from tests.test_tax_phase3a_governed import buyer, draft, finalize, quote
from tests.test_tax_phase3a_governed import w  # noqa: F401  (fixture)


def _gstin(state="27", pan="AAPFU0939F", entity="1"):
    body = f"{state}{pan}{entity}Z"
    return body + gstin_check_char(body)


SELLER = _gstin("27", "AAPFU0939F")
BUYER = _gstin("29", "ABCDE1234F")


@pytest.fixture(autouse=True)
def _cert_flags_off(monkeypatch):
    """R2-2: these tests exercise the IRP flow itself; the E_INVOICE certification flag has its own tests
    (test_cert_flag_enforcement.py). E_INVOICE defaults to enforce, so switch it off here."""
    monkeypatch.setenv("TAX_CERT_ENFORCE_E_INVOICE", "off")


@pytest.fixture()
def fake():
    gateway = FakeIrpGateway()
    irp_contract.register_gateway(gateway)
    yield gateway
    irp_contract.register_gateway(None)


def _canned_payload(self, organization_id, invoice, quote_, document_type="invoice", form=None):
    """Stands in for build_payload in flow tests (the GB world's quote has GB components); the seller GSTIN and
    document identity are still the real ones."""
    seller = self._seller_gstin(organization_id, invoice.seller_entity_id, invoice.issue_date)
    payload = {"Version": "1.1", "DocType": "INV", "DocNo": invoice.invoice_number.upper(),
               "DocDate": invoice.issue_date.isoformat(), "FinancialYear": financial_year(invoice.issue_date),
               "SellerGstin": seller, "BuyerGstin": BUYER, "Items": [{"HsnCd": "998314"}]}
    from app.modules.tax.einvoice_service import _digest
    payload["Digest"] = _digest(payload)
    return payload


@pytest.fixture()
def india(w, monkeypatch):                                  # noqa: F811
    """GB governed world + an Indian seller GSTIN registration, a GSTIN buyer and an approved obligation."""
    db = w["db"]
    monkeypatch.setattr(EInvoiceService, "build_payload", _canned_payload)
    inj = TaxJurisdiction(code="IN", name="India", level="country", country_code="IN", timezone="Asia/Kolkata")
    gst = TaxTypeDefinition(code="GST", name="GST")
    db.add_all([inj, gst])
    db.flush()
    TenantTaxService(db).create_registration(w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id,
                                             jurisdiction_id=inj.id, tax_type_id=gst.id, registration_number=SELLER,
                                             valid_from=date(2020, 1, 1))
    customer = buyer(w, verified=False, code="INB")
    BuyerEvidenceService(db).add_tax_id(w["org"].id, w["maker"].id, customer.id, value=BUYER, id_type="GSTIN",
                                        country_code="IN")
    svc = EInvoiceService(db)
    ob = svc.propose_obligation(w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id,
                                effective_from=date(2020, 1, 1), document_types=["invoice"],
                                turnover_evidence_ref="EV-PAN-TURNOVER-FY2425")
    svc.decide_obligation(w["org"].id, w["checker"].id, ob.id, approve=True)
    w["in_buyer"], w["obligation"] = customer, ob
    return w


def _ready(india):
    inv = draft(india, [(india["svc_product"], 100, 1, False)], customer=india["in_buyer"])
    quote(india, inv)
    return inv


def _op(india):
    return india["db"].query(TaxOperation).filter(TaxOperation.organization_id == india["org"].id).one()


def _record(india, inv):
    india["db"].expire_all()
    return EInvoiceService(india["db"]).record_for(india["org"].id, "invoice", inv.id)


# ── flow ────────────────────────────────────────────────────────────────

def test_no_gateway_configured_fails_closed_and_stays_statutory_pending(india):
    inv = _ready(india)
    with pytest.raises(StatutoryPending):
        finalize(india, inv)
    india["db"].expire_all()
    assert india["db"].get(type(inv), inv.id).status == InvoiceStatus.DRAFT
    assert _op(india).state == OperationState.STATUTORY_PENDING


def test_accepted_invoice_is_issued_only_after_the_irn_is_stored(india, fake):
    inv = _ready(india)
    issued = finalize(india, inv)
    assert issued.status == InvoiceStatus.SENT
    rec = _record(india, inv)
    assert rec.state == EInvoiceState.REGISTERED and len(rec.irn) == 64 and rec.ack_no and rec.ack_date
    assert rec.irn == expected_irn(SELLER, rec.financial_year, "INV", rec.doc_number)
    assert rec.signed_qr and rec.signed_invoice and rec.response_digest and rec.attempts == 1
    assert _op(india).state == OperationState.ISSUED


def test_seller_gstin_is_encrypted_at_rest_and_never_in_the_view(india, fake):
    inv = _ready(india)
    finalize(india, inv)
    stored = india["db"].execute(sa.text("SELECT seller_gstin FROM einvoice_records")).scalar()
    assert stored.startswith("enc:v1:") and SELLER not in stored
    from app.modules.tax.einvoice_service import view_record
    view = view_record(_record(india, inv))
    assert SELLER not in str(view) and view["seller_gstin_last4"] == SELLER[-4:]


def test_rejection_holds_then_a_corrected_retry_issues_with_the_same_operation(india, fake):
    inv = _ready(india)
    fake.mode = "reject_hsn"
    with pytest.raises(StatutoryRejected):
        finalize(india, inv)
    op = _op(india)
    assert op.state == OperationState.HELD and op.hold_code == "IRP_2176"
    assert _record(india, inv).state == EInvoiceState.REJECTED
    assert india["db"].get(type(inv), inv.id).status == InvoiceStatus.DRAFT
    fake.mode = "accept"
    assert finalize(india, inv).status == InvoiceStatus.SENT
    assert _op(india).operation_id == op.operation_id and _op(india).state == OperationState.ISSUED


def test_timeout_after_acceptance_recovers_by_lookup_without_resubmitting(india, fake):
    inv = _ready(india)
    fake.mode = "timeout_after_accept"
    assert finalize(india, inv).status == InvoiceStatus.SENT
    assert [c[0] for c in fake.calls] == ["generate", "lookup"]                      # no second generate
    assert _record(india, inv).state == EInvoiceState.REGISTERED


def test_timeout_before_acceptance_stays_pending_then_retry_looks_up_first(india, fake):
    inv = _ready(india)
    fake.mode = "timeout_before"
    with pytest.raises(StatutoryPending):
        finalize(india, inv)
    assert _op(india).state == OperationState.STATUTORY_PENDING
    assert india["db"].get(type(inv), inv.id).status == InvoiceStatus.DRAFT
    fake.mode, fake.calls = "accept", []
    assert finalize(india, inv).status == InvoiceStatus.SENT
    assert [c[0] for c in fake.calls] == ["lookup", "generate"]                      # asked before resubmitting
    assert _record(india, inv).attempts == 2


def test_authority_unreachable_for_lookup_blocks_resubmission(india, fake):
    inv = _ready(india)
    fake.mode = "timeout_before"
    with pytest.raises(StatutoryPending):
        finalize(india, inv)
    fake.mode, fake.calls = "lookup_down", []
    with pytest.raises(StatutoryPending):
        finalize(india, inv)
    assert all(c[0] != "generate" for c in fake.calls)


def test_signed_qr_mismatch_is_held_for_review_and_never_issued(india, fake):
    inv = _ready(india)
    fake.mode = "qr_mismatch"
    with pytest.raises(StatutoryRejected):
        finalize(india, inv)
    rec = _record(india, inv)
    assert rec.state == EInvoiceState.REVIEW_REQUIRED and rec.last_error_code == "QR_MISMATCH"
    assert rec.irn is None and india["db"].get(type(inv), inv.id).status == InvoiceStatus.DRAFT
    assert _op(india).state == OperationState.HELD


def test_duplicate_submission_adopts_the_existing_registration(india, fake):
    inv = _ready(india)
    num = inv.invoice_number.upper()
    fake._register({"SellerGstin": SELLER, "FinancialYear": financial_year(inv.issue_date), "DocType": "INV",
                    "DocNo": num, "Digest": "x"})                                    # registered earlier elsewhere
    assert finalize(india, inv).status == InvoiceStatus.SENT
    assert _record(india, inv).state == EInvoiceState.REGISTERED


def test_the_payload_cannot_change_while_an_attempt_may_be_registered(india, fake, monkeypatch):
    inv = _ready(india)
    fake.mode = "timeout_before"
    with pytest.raises(StatutoryPending):
        finalize(india, inv)
    original = _record(india, inv).payload_digest

    def changed(self, *a, **k):
        p = _canned_payload(self, *a, **k)
        p["Items"] = [{"HsnCd": "998315"}]
        from app.modules.tax.einvoice_service import _digest
        p["Digest"] = _digest(p)
        return p
    monkeypatch.setattr(EInvoiceService, "build_payload", changed)
    with pytest.raises(StatutoryPending) as exc:
        finalize(india, inv)
    assert exc.value.code == "IRP_PAYLOAD_FROZEN" and _record(india, inv).payload_digest == original


def test_without_an_approved_obligation_nothing_is_sent(india, fake):
    from app.modules.tax.enums import TenantApprovalStatus
    india["obligation"].status = TenantApprovalStatus.WITHDRAWN
    india["db"].commit()
    inv = _ready(india)
    assert finalize(india, inv).status == InvoiceStatus.SENT
    assert fake.calls == [] and _record(india, inv) is None


def test_a_buyer_without_a_gstin_is_not_an_irn_invoice(india, fake):
    inv = draft(india, [(india["svc_product"], 100, 1, False)], customer=buyer(india, verified=False, code="B2CX"))
    quote(india, inv)
    assert finalize(india, inv).status == InvoiceStatus.SENT and fake.calls == []


def test_a_not_valid_buyer_gstin_holds_the_invoice(india, fake):
    cust = buyer(india, verified=False, code="BADG")
    BuyerEvidenceService(india["db"]).add_tax_id(india["org"].id, india["maker"].id, cust.id,
                                                 value="27AAPFU0939F1ZX", id_type="GSTIN", country_code="IN")
    inv = draft(india, [(india["svc_product"], 100, 1, False)], customer=cust)
    quote(india, inv)
    with pytest.raises(StatutoryRejected) as exc:
        finalize(india, inv)
    assert exc.value.code == "BUYER_GSTIN_NOT_VALID" and fake.calls == []
    assert _op(india).state == OperationState.HELD


# ── obligations ─────────────────────────────────────────────────────────

def test_obligation_needs_a_different_approver_evidence_and_is_effective_dated(india):
    svc = EInvoiceService(india["db"])
    org, entity = india["org"].id, india["entity"].id
    with pytest.raises(BadRequestException):
        svc.propose_obligation(org, india["maker"].id, seller_entity_id=entity, effective_from=date(2026, 1, 1),
                               document_types=["invoice"], turnover_evidence_ref=" ")
    with pytest.raises(BadRequestException):
        svc.propose_obligation(org, india["maker"].id, seller_entity_id=entity, effective_from=date(2026, 1, 1),
                               document_types=["receipt"], turnover_evidence_ref="EV")
    ob = svc.propose_obligation(org, india["maker"].id, seller_entity_id=entity, effective_from=date(2030, 1, 1),
                                document_types=["credit_note"], turnover_evidence_ref="EV")
    with pytest.raises(BadRequestException):
        svc.decide_obligation(org, india["maker"].id, ob.id, approve=True)
    assert not svc.obligation_applies(org, entity, "credit_note", date(2029, 12, 31))
    svc.decide_obligation(org, india["checker"].id, ob.id, approve=True)
    assert svc.obligation_applies(org, entity, "credit_note", date(2030, 1, 1))
    assert not svc.obligation_applies(org, entity, "debit_note", date(2030, 1, 1))


def test_obligations_and_records_are_organization_scoped(india, fake, db_session):
    inv = _ready(india)
    finalize(india, inv)
    other = make_organization(db_session, code="OTHIN", name="Other")
    svc = EInvoiceService(db_session)
    assert svc.record_for(other.id, "invoice", inv.id) is None
    with pytest.raises(Exception):
        svc.decide_obligation(other.id, 1, india["obligation"].id, approve=True)
    assert not svc.obligation_applies(other.id, india["entity"].id, "invoice", date(2026, 6, 1))


# ── cancel ──────────────────────────────────────────────────────────────

def test_cancel_inside_the_window_then_the_identity_is_never_reused(india, fake):
    inv = _ready(india)
    finalize(india, inv)
    svc = EInvoiceService(india["db"])
    rec = svc.cancel(india["org"].id, "invoice", inv.id, reason_code="1", remarks="Duplicate")
    assert rec.state == EInvoiceState.CANCELLED and rec.cancelled_at is not None
    with pytest.raises(StatutoryRejected) as exc:
        svc.register(india["org"].id, None, india["db"].get(type(inv), inv.id), None)
    assert exc.value.code == "IRN_CANCELLED_IDENTITY"


def test_cancel_after_the_window_is_refused_locally(india, fake):
    inv = _ready(india)
    finalize(india, inv)
    late = EInvoiceService(india["db"], now=lambda: datetime.now(timezone.utc) + timedelta(hours=25))
    with pytest.raises(BadRequestException) as exc:
        late.cancel(india["org"].id, "invoice", inv.id, reason_code="1", remarks="Too late")
    assert "credit or debit note" in str(exc.value.message if hasattr(exc.value, "message") else exc.value)
    assert _record(india, inv).state == EInvoiceState.REGISTERED and ("cancel", _record(india, inv).irn) not in fake.calls


def test_authority_refusal_of_a_cancel_leaves_the_irn_registered(india, fake):
    inv = _ready(india)
    finalize(india, inv)
    fake.cancelled.add(_record(india, inv).irn)                 # the authority already considers it cancelled
    with pytest.raises(BadRequestException):
        EInvoiceService(india["db"]).cancel(india["org"].id, "invoice", inv.id, reason_code="1", remarks="Retry")
    assert _record(india, inv).state == EInvoiceState.REGISTERED


# ── payload builder ─────────────────────────────────────────────────────

def _quote(prod_id, item_id, components, supply="IN-MH"):
    line = SimpleNamespace(line_number=1, document_line_id=item_id, product_id=prod_id, quantity=Decimal("1"),
                           taxable_base=Decimal("1000.00"), line_total=Decimal("1180.00"), components=components)
    return SimpleNamespace(lines=[line], supply_address={"subdivision_code": supply}, currency="INR")


def _comps(*pairs):
    return [SimpleNamespace(component_code=c, rate_percent=Decimal(r), tax_amount=Decimal(t)) for c, r, t in pairs]


def test_payload_builder_maps_the_statutory_fields(w, monkeypatch):                # noqa: F811
    db = w["db"]
    inj = TaxJurisdiction(code="IN", name="India", level="country", country_code="IN", timezone="Asia/Kolkata")
    gst = TaxTypeDefinition(code="GST", name="GST")
    db.add_all([inj, gst])
    db.flush()
    TenantTaxService(db).create_registration(w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id,
                                             jurisdiction_id=inj.id, tax_type_id=gst.id, registration_number=SELLER,
                                             valid_from=date(2020, 1, 1))
    cust = buyer(w, verified=False, code="PAYB")
    BuyerEvidenceService(db).add_tax_id(w["org"].id, w["maker"].id, cust.id, value=BUYER, id_type="GSTIN",
                                        country_code="IN")
    inv = draft(w, [(w["svc_product"], 1000, 1, False)], customer=cust, number="DN/2026-27/00001")
    item = inv.items[0]
    ClassificationService(db)                                   # SAC goes on a new approved classification
    tc = db.query(TaxCode).filter(TaxCode.id == ClassificationService(db).current(w["org"].id, item.product_id).tax_code_id).one()
    cls = ClassificationService(db)
    row = cls.propose(w["org"].id, w["maker"].id, product_id=item.product_id, tax_code_id=tc.id, hsn_sac_code="998314")
    cls.decide(w["org"].id, w["checker"].id, row.id, approve=True, reason="Checked and agreed")
    svc = EInvoiceService(db)
    q = _quote(item.product_id, item.id, _comps(("IN-CGST", "9", "90.00"), ("IN-SGST", "9", "90.00")))
    payload = svc.build_payload(w["org"].id, inv, q)
    assert payload["SellerGstin"] == SELLER and payload["BuyerGstin"] == BUYER and payload["PlaceOfSupply"] == "27"
    assert payload["DocType"] == "INV" and payload["DocNo"] == "DN/2026-27/00001"
    assert payload["Items"][0]["HsnCd"] == "998314" and payload["Items"][0]["CgstAmt"] == "90.00"
    assert payload["Totals"] == {"AssVal": "1000.00", "CgstVal": "90.00", "SgstVal": "90.00", "IgstVal": "0.00",
                                 "TotInvVal": "1180.00"}
    assert svc.build_payload(w["org"].id, inv, q)["Digest"] == payload["Digest"]          # deterministic

    bad_component = _quote(item.product_id, item.id, _comps(("GB-VAT", "20", "200.00")))
    with pytest.raises(StatutoryRejected) as exc:
        svc.build_payload(w["org"].id, inv, bad_component)
    assert exc.value.code == "COMPONENT_NOT_GST"
    with pytest.raises(StatutoryRejected) as exc:
        svc.build_payload(w["org"].id, inv, _quote(item.product_id, item.id, _comps(("IN-IGST", "18", "180.00")), supply=None))
    assert exc.value.code == "PLACE_OF_SUPPLY_MISSING"
    inv.invoice_number = "THIS-NUMBER-IS-FAR-TOO-LONG-FOR-IRP"
    with pytest.raises(StatutoryRejected) as exc:
        svc.build_payload(w["org"].id, inv, q)
    assert exc.value.code == "DOC_NUMBER_INVALID"


# ── contract, live switch, FY ───────────────────────────────────────────

def test_live_switch_is_off_by_construction(monkeypatch):
    irp_contract.register_gateway(None)
    monkeypatch.setenv("IRP_LIVE_ENABLED", "true")
    with pytest.raises(irp_contract.IrpUnavailable):
        irp_contract.resolve_gateway()                           # the env var alone creates no gateway
    live = FakeIrpGateway()
    live.live = True
    monkeypatch.delenv("IRP_LIVE_ENABLED")
    with pytest.raises(RuntimeError):
        irp_contract.register_gateway(live)


def test_fake_cancel_window_and_irn_rule():
    clock = {"now": datetime(2026, 6, 1, tzinfo=timezone.utc)}
    gw = FakeIrpGateway(clock=lambda: clock["now"])
    ack = gw._register({"SellerGstin": SELLER, "FinancialYear": "2026-27", "DocType": "INV", "DocNo": "A1", "Digest": "d"})
    assert ack.irn == expected_irn(SELLER, "2026-27", "INV", "A1")
    clock["now"] += timedelta(hours=25)
    with pytest.raises(irp_contract.IrpCancelRefused):
        gw.cancel_irn(ack.irn, "1", "late")


def test_financial_year_boundaries():
    assert financial_year(date(2026, 3, 31)) == "2025-26" and financial_year(date(2026, 4, 1)) == "2026-27"
