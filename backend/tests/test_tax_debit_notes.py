"""tests/test_tax_debit_notes.py
P1-6: governed debit notes (tax from the original snapshot) and gap-free, race-safe numbering per seller
entity, document type, series and period."""
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.modules.billing.debit_note_models import DebitNote, DebitNoteStatus, DocumentNumberSeries
from app.modules.billing.services import document_numbering as numbering
from app.modules.tax.enums import RegistrationStatus
from app.modules.tax.governed_debit_service import GovernedDebitService, view_debit_note
from app.modules.tax.models import EntityTaxRegistration
from app.modules.tax.registry_models import TaxJurisdiction
from tests.conftest import make_organization
from tests.test_tax_phase3a_governed import draft, finalize, quote
from tests.test_tax_phase3a_governed import w  # noqa: F401  (fixture)

DAY = date(2026, 6, 15)


def issued(w, price=100):
    inv = draft(w, [(w["svc_product"], price, 1, False)])
    quote(w, inv)
    return finalize(w, inv)


def create(w, inv, net="50.00", **kw):
    item = inv.items[0]
    return GovernedDebitService(w["db"]).create(
        w["org"].id, w["maker"].id, inv.id, lines=[{"invoice_item_id": item.id, "net_amount": Decimal(net)}],
        reason=kw.pop("reason", "Additional usage"), issue_date=kw.pop("issue_date", DAY), **kw)


# ── tax and linkage ─────────────────────────────────────────────────────

def test_tax_comes_from_the_original_snapshot_rate(w):
    inv = issued(w)
    note = create(w, inv, "50.00")
    assert (note.subtotal, note.tax_amount, note.total_amount) == (Decimal("50.00"), Decimal("10.00"), Decimal("60.00"))
    assert note.invoice_id == inv.id and note.tax_quote_id == inv.tax_quote_id and note.status == DebitNoteStatus.ISSUED
    view = view_debit_note(w["db"], note)
    assert view["tax_lines"][0]["component_code"] == "GB-VAT" and view["tax_lines"][0]["rate_percent"] == Decimal("20")


def test_preview_writes_nothing_and_matches_create(w):
    inv = issued(w)
    item = inv.items[0]
    svc = GovernedDebitService(w["db"])
    prev = svc.preview(w["org"].id, inv.id, lines=[{"invoice_item_id": item.id, "net_amount": Decimal("33.33")}])
    assert w["db"].query(DebitNote).count() == 0 and w["db"].query(DocumentNumberSeries).count() == 0
    note = create(w, inv, "33.33")
    assert (prev["subtotal"], prev["tax_amount"], prev["total_amount"]) == (note.subtotal, note.tax_amount, note.total_amount)
    assert note.tax_amount == Decimal("6.67")


@pytest.mark.parametrize("net", ["0", "-5", "10.001"])
def test_bad_amounts_are_refused_and_consume_no_number(w, net):
    inv = issued(w)
    with pytest.raises(BadRequestException):
        create(w, inv, net)
    assert w["db"].query(DocumentNumberSeries).count() == 0


def test_refusals_draft_unknown_line_duplicate_line_no_reason(w):
    draft_inv = draft(w, [(w["svc_product"], 100, 1, False)])
    svc = GovernedDebitService(w["db"])
    with pytest.raises(BadRequestException):
        svc.create(w["org"].id, w["maker"].id, draft_inv.id, lines=[{"invoice_item_id": 1, "net_amount": 1}], reason="x" * 5)
    inv = issued(w)
    with pytest.raises(BadRequestException):
        create(w, inv, reason=" ")
    with pytest.raises(BadRequestException):
        svc.create(w["org"].id, w["maker"].id, inv.id, lines=[{"invoice_item_id": 999999, "net_amount": 1}], reason="valid")
    item = inv.items[0].id
    with pytest.raises(BadRequestException):
        svc.create(w["org"].id, w["maker"].id, inv.id, reason="valid",
                   lines=[{"invoice_item_id": item, "net_amount": 1}, {"invoice_item_id": item, "net_amount": 2}])
    assert w["db"].query(DebitNote).count() == 0


def test_another_organization_cannot_see_or_debit_the_invoice(w, db_session):
    inv = issued(w)
    note = create(w, inv)
    other = make_organization(db_session, code="DBOTH", name="Other")
    svc = GovernedDebitService(db_session)
    with pytest.raises(NotFoundException):
        svc.preview(other.id, inv.id, lines=[{"invoice_item_id": inv.items[0].id, "net_amount": 1}])
    with pytest.raises(NotFoundException):
        svc.get(other.id, note.id)
    with pytest.raises(NotFoundException):                              # R3-14: 404, not an empty list
        svc.list_for_invoice(other.id, inv.id)


# ── numbering ───────────────────────────────────────────────────────────

def test_numbers_are_consecutive_per_series_and_period_and_reset_by_period(w):
    inv = issued(w)
    assert [create(w, inv, reason=f"Usage {n}").debit_note_number for n in range(2)] == ["DN/2026/00001", "DN/2026/00002"]
    assert create(w, inv, reason="January", issue_date=date(2027, 1, 5)).debit_note_number == "DN/2027/00001"
    assert create(w, inv, reason="Other series", issue_date=DAY, series_code="dx").debit_note_number == "DX/2026/00001"
    assert create(w, inv, reason="June", issue_date=DAY).debit_note_number == "DN/2026/00003"


def test_indian_seller_numbers_per_financial_year_within_the_irp_limit(w):
    db, entity, gstin = w["db"], w["entity"], "27AAPFU0939F1ZV"             # an Indian invoice is not issued without the seller's GSTIN
    entity.country_code, entity.subdivision_code, entity.primary_tax_id = "IN", "MH", gstin
    india = TaxJurisdiction(code="IN", name="India", level="country", country_code="IN", timezone="Asia/Kolkata")
    db.add(india)
    db.flush()
    db.add(EntityTaxRegistration(organization_id=w["org"].id, seller_entity_id=entity.id, jurisdiction_id=india.id, tax_type_id=w["vat"].id,
                                 registration_number=gstin, valid_from=date(2017, 7, 1), status=RegistrationStatus.ACTIVE,
                                 created_at=datetime(2017, 7, 1)))
    db.commit()
    inv = issued(w)
    a = create(w, inv, reason="March", issue_date=date(2026, 3, 31)).debit_note_number
    b = create(w, inv, reason="April", issue_date=date(2026, 4, 1)).debit_note_number
    assert (a, b) == ("DN/2025-26/00001", "DN/2026-27/00001") and len(b) <= 16


def test_each_seller_entity_has_its_own_counter(w):
    db = w["db"]
    assert numbering.allocate(db, w["org"].id, 1, "debit_note", "DN", "2026") == 1
    assert numbering.allocate(db, w["org"].id, 2, "debit_note", "DN", "2026") == 1
    assert numbering.allocate(db, w["org"].id, 1, "debit_note", "DN", "2026") == 2
    assert numbering.allocate(db, w["org"].id, 1, "credit_note", "DN", "2026") == 1


def test_a_failure_after_allocation_gives_the_number_back_no_gap(w, monkeypatch):
    inv = issued(w)
    svc = GovernedDebitService(w["db"])
    real = svc.audit.log_no_commit

    def boom(*a, **k):
        raise RuntimeError("audit down")
    monkeypatch.setattr(svc.audit, "log_no_commit", boom)
    with pytest.raises(RuntimeError):
        svc.create(w["org"].id, w["maker"].id, inv.id, lines=[{"invoice_item_id": inv.items[0].id, "net_amount": Decimal("5")}],
                   reason="will fail", issue_date=DAY)
    assert w["db"].query(DebitNote).count() == 0
    monkeypatch.setattr(svc.audit, "log_no_commit", real)
    ok = svc.create(w["org"].id, w["maker"].id, inv.id, lines=[{"invoice_item_id": inv.items[0].id, "net_amount": Decimal("5")}],
                    reason="retry", issue_date=DAY)
    assert ok.debit_note_number == "DN/2026/00001"                 # the failed attempt consumed nothing


def test_a_voided_number_is_kept_and_never_reused(w):
    inv = issued(w)
    first = create(w, inv)
    voided = GovernedDebitService(w["db"]).void(w["org"].id, w["checker"].id, first.id, "Raised in error")
    assert voided.status == DebitNoteStatus.VOIDED and voided.debit_note_number == "DN/2026/00001"
    assert create(w, inv).debit_note_number == "DN/2026/00002"
    with pytest.raises(BadRequestException):
        GovernedDebitService(w["db"]).void(w["org"].id, w["checker"].id, first.id, "Raised in error again")


def test_a_void_needs_a_reason_and_the_audit_row_names_both_people(w):
    from app.modules.billing.models import BillingAuditLog
    note = create(w, issued(w))
    svc = GovernedDebitService(w["db"])
    for short in (None, "   ", "too short", "short     "):
        with pytest.raises(BadRequestException):
            svc.void(w["org"].id, w["checker"].id, note.id, short)
    assert note.status == DebitNoteStatus.ISSUED
    svc.void(w["org"].id, w["checker"].id, note.id, "Raised in error")
    rows = [r for r in w["db"].query(BillingAuditLog).filter_by(entity_type="DebitNote", entity_id=note.id)
            if (r.new_values or {}).get("status") == "VOIDED"]
    assert len(rows) == 1 and rows[0].actor_id == w["checker"].id
    assert rows[0].new_values == {"status": "VOIDED", "requested_by": w["maker"].id, "voided_by": w["checker"].id, "reason": "Raised in error"}


def test_nobody_voids_the_debit_note_they_asked_for(w):
    """A Billing Admin who asked for it and became a Finance Approver later is refused, by the service and over HTTP."""
    from fastapi.testclient import TestClient

    from app.core.dependencies import get_current_user, get_db
    from app.main import app
    from app.modules.auth.models import UserRole
    note = create(w, issued(w))
    with pytest.raises(ForbiddenException):
        GovernedDebitService(w["db"]).void(w["org"].id, w["maker"].id, note.id, "Raised in error")
    w["maker"].role = UserRole.FINANCE_APPROVER
    w["db"].commit()
    app.dependency_overrides.update({get_current_user: lambda: w["maker"], get_db: lambda: w["db"]})
    try:
        answer = TestClient(app).post(f"/api/v1/tax/debit-notes/{note.id}/void", json={"reason": "Raised in error"})
        assert TestClient(app).post(f"/api/v1/tax/debit-notes/{note.id}/void", json={"reason": "short"}).status_code == 422
    finally:
        app.dependency_overrides.clear()
    assert answer.status_code == 403 and "different Finance Approver" in answer.text
    assert w["db"].get(DebitNote, note.id).status == DebitNoteStatus.ISSUED


def test_the_database_refuses_a_duplicate_number_for_a_seller(w):
    from sqlalchemy.exc import IntegrityError
    inv = issued(w)
    note = create(w, inv)
    db = w["db"]
    db.add(DebitNote(organization_id=note.organization_id, seller_entity_id=note.seller_entity_id,
                     customer_id=note.customer_id, invoice_id=inv.id, tax_quote_id=note.tax_quote_id,
                     debit_note_number=note.debit_note_number, series_code="ZZ", period_key="2026", sequence_number=99,
                     reason="dup", currency="GBP", subtotal=1, tax_amount=0, total_amount=1, issue_date=DAY,
                     created_at=note.created_at))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_a_uk_debit_note_has_the_same_total_lines_as_the_invoice(w):
    """Item 394: Total excluding VAT, VAT, Total; the page gets the word VAT."""
    import io

    from pypdf import PdfReader

    from app.modules.billing.services.pdf_service import generate_debit_note_pdf

    w["entity"].country_code = "GB"
    note = create(w, issued(w), "50.00")
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(generate_debit_note_pdf(note, note.invoice.customer if hasattr(note, "invoice") else None, db=w["db"]))).pages)
    assert text.count("Total excluding VAT") == 1 and "Subtotal" not in text and "Net amount\n" not in text
    assert view_debit_note(w["db"], note)["tax_name"] == "VAT"
    w["entity"].country_code = "IN"
    assert view_debit_note(w["db"], note)["tax_name"] is None
