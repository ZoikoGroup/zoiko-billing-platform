"""R2-12: India and document screens' backend: the debit note list/detail/PDF routes, the invoice PDF, and what the
PDFs carry (CGST/SGST/IGST split from the governed snapshot, IRN/ack/signed QR when registered, a pending note
otherwise, nothing for a legacy invoice). Everything is organization scoped."""
import io
from decimal import Decimal

import pytest
from pypdf import PdfReader

from app.modules.billing.debit_note_models import DebitNoteTaxLine
from app.modules.tax import document_statutory as statutory
from app.modules.tax.governed_debit_service import GovernedDebitService
from app.modules.tax.quote_models import TaxQuoteComponent
from tests.conftest import make_organization
from tests.test_tax_india_einvoice import _cert_flags_off, _ready, fake, india, w  # noqa: F401  (fixtures)
from tests.test_tax_phase3a_governed import _user, finalize
from app.modules.auth.models import UserRole

DAY_NOTE = {"reason": "Additional usage"}
TAX = "/api/v1/tax"


def _text(pdf_bytes: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf_bytes)).pages)


def _qid(db, inv):
    from app.modules.tax.quote_models import TaxQuote

    return db.query(TaxQuote.id).filter(TaxQuote.document_id == inv.id).order_by(TaxQuote.id.desc()).first()[0]


def _relabel(db, table, where, **values):
    """Core UPDATE: the retention guard watches ORM edits of committed tax records; a test that needs another
    component mix writes it directly."""
    db.execute(table.update().where(where).values(**values))
    db.commit()


def _as_intra_state_gst(db, quote_id):
    """Re-label the world's single GB-VAT 20% component as CGST 10% + SGST 10% (an intra-state India sale)."""
    t = TaxQuoteComponent.__table__
    comp = db.query(TaxQuoteComponent).filter(TaxQuoteComponent.tax_quote_id == quote_id).one()
    row = {c.name: getattr(comp, c.name) for c in t.columns if c.name != "id"}
    db.execute(t.insert().values(**{**row, "component_code": "IN-SGST", "rate_percent": Decimal("10"),
                                    "tax_amount": Decimal("10.00")}))
    _relabel(db, t, t.c.id == comp.id, component_code="IN-CGST", rate_percent=Decimal("10"), tax_amount=Decimal("10.00"))


# ── split and facts helpers ─────────────────────────────────────────────

def test_split_groups_india_components_in_statutory_order_and_ignores_others():
    from types import SimpleNamespace as N

    rows = [N(component_code="IN-SGST", rate_percent=Decimal("9"), tax_amount=Decimal("9.00")),
            N(component_code="IN-CGST", rate_percent=Decimal("9"), tax_amount=Decimal("9.00")),
            N(component_code="IN-CGST", rate_percent=Decimal("9"), tax_amount=Decimal("1.50")),
            N(component_code="GB-VAT", rate_percent=Decimal("20"), tax_amount=Decimal("5.00"))]
    out = statutory.split_components(rows)
    assert [(e["label"], e["tax_amount"]) for e in out] == [("CGST", Decimal("10.50")), ("SGST", Decimal("9.00"))]
    assert statutory.split_components([N(component_code="GB-VAT", rate_percent=1, tax_amount=1)]) == []


# ── invoice PDF ─────────────────────────────────────────────────────────

def _without_uk_vat_number(india):
    """The shared company is a UK one lent to these tests. Without its VAT number it prints the layout under test."""
    india["entity"].primary_tax_id = None
    india["db"].commit()


def test_invoice_pdf_carries_the_split_irn_ack_and_signed_qr(india, fake, db_session):
    inv = _ready(india)
    _as_intra_state_gst(india["db"], _qid(india["db"], inv))
    issued = finalize(india, inv)
    _without_uk_vat_number(india)
    from app.modules.billing.services.pdf_service import generate_invoice_pdf

    customer = india["in_buyer"]
    pdf = generate_invoice_pdf(issued, customer, list(issued.items), None, db=india["db"])
    text = _text(pdf)
    assert "CGST 10%" in text and "SGST 10%" in text and "IGST" not in text
    rec = statutory.einvoice_facts(india["db"], india["org"].id, "invoice", inv.id)
    assert rec["state"] == "REGISTERED" and rec["irn"] in text.replace("\n", "") and "Ack No" in text
    assert "e-Invoice (IRP)" in text
    # the signed QR is drawn: the page has a vector drawing, and the payload is exactly what the record holds
    assert rec["signed_qr"]
    from app.modules.billing.services.pdf_service import _irp_flowables
    flowables = _irp_flowables(rec, 170 * 2.83)
    drawn = [c for row in flowables[1]._cellvalues for c in row if hasattr(c, "contents")]
    assert drawn and drawn[0].contents[0].value == rec["signed_qr"]


def test_invoice_pdf_without_irp_record_or_gst_split_is_unchanged(india, db_session):
    inv = _ready(india)                                   # GB-VAT only, no IRN record yet
    from app.modules.billing.services.pdf_service import generate_invoice_pdf

    text = _text(generate_invoice_pdf(inv, india["in_buyer"], list(inv.items), None, db=india["db"]))
    assert "e-Invoice" not in text and "CGST" not in text and "IGST" not in text


def test_pending_block_has_no_irn_and_no_qr_and_a_non_irn_document_has_no_block():
    from app.modules.billing.services.pdf_service import _irp_flowables

    facts = {"state": "PENDING", "irn": None, "ack_no": None, "ack_date": None, "signed_qr": None}
    assert _irp_flowables(None, 400) == []
    block = _irp_flowables(facts, 400)
    assert len(block) == 2 and not [c for row in block[1]._cellvalues for c in row if hasattr(c, "contents")]


def _pages(pdf_bytes):
    return [" ".join(p.extract_text().split()) for p in PdfReader(io.BytesIO(pdf_bytes)).pages]


@pytest.mark.parametrize("settings", ["older document settings", "status watermark", "typed watermark"])
@pytest.mark.parametrize("asked", [False, True])
def test_a_draft_waiting_for_its_e_invoice_says_draft_on_every_page(india, client_for, fake, settings, asked):
    """Tax Lead, 29 Dec 2026: DRAFT and not a tax invoice on every page, no IRN, no QR and no placeholder for either,
    whatever the company's watermark settings are, before and after the registration was asked for."""
    from app.modules.billing.models import InvoiceItem
    from app.modules.billing.services.settings_service import BillingConfigurationService

    db, org = india["db"], india["org"]
    inv = _ready(india)
    if asked:
        fake.mode = "timeout_before"
        with pytest.raises(Exception):
            finalize(india, inv)
        db.expire_all()
        assert statutory.einvoice_facts(db, org.id, "invoice", inv.id)["state"] == "PENDING"
    cfg = BillingConfigurationService(db).get_configuration(org.id)
    cfg.document_prefs_applied = settings != "older document settings"
    cfg.invoice_watermark = "COPY" if settings == "typed watermark" else None
    for n in range(2, 60):                                                       # several pages
        db.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=n, description=f"Line {n}", quantity=1,
                           unit_price=0, tax_percentage=0, tax_amount=0, total=0))
    db.commit()
    r = client_for(india["maker"]).get(f"{TAX}/invoices/{inv.id}/pdf")
    assert r.status_code == 200 and "draft-invoice-" in r.headers["content-disposition"]
    pages = _pages(r.content)
    assert len(pages) > 1
    for text in pages:
        assert "DRAFT - NOT A TAX INVOICE" in text and text.count("DRAFT") == 2 and "COPY" not in text
        assert "IRN" not in text and "QR" not in text and "Ack" not in text


def test_the_draft_mark_is_gone_once_registered_and_other_drafts_are_unchanged(india, client_for, fake):
    get = lambda i: client_for(india["maker"]).get(f"{TAX}/invoices/{i.id}/pdf")      # noqa: E731
    inv = finalize(india, _ready(india))
    r = get(inv)
    assert "DRAFT" not in _text(r.content) and "IRN" in _text(r.content) and "draft-" not in r.headers["content-disposition"]
    from tests.test_tax_phase3a_governed import buyer, draft

    other = draft(india, [(india["svc_product"], 100, 1, False)], customer=buyer(india, verified=False, code="NOGST"))
    assert "NOT A TAX INVOICE" not in _text(get(other).content)                  # no GSTIN: no e-invoice needed


def test_igst_shows_as_one_line(india, fake):
    inv = _ready(india)
    t = TaxQuoteComponent.__table__
    _relabel(india["db"], t, t.c.tax_quote_id == _qid(india["db"], inv), component_code="IN-IGST")
    issued = finalize(india, inv)
    _without_uk_vat_number(india)
    from app.modules.billing.services.pdf_service import generate_invoice_pdf

    text = _text(generate_invoice_pdf(issued, india["in_buyer"], list(issued.items), None, db=india["db"]))
    assert "IGST 20%" in text and "CGST" not in text


# ── debit note routes and PDF ───────────────────────────────────────────

def _debit(india, inv, net="50.00"):
    return GovernedDebitService(india["db"]).create(
        india["org"].id, india["maker"].id, inv.id,
        lines=[{"invoice_item_id": inv.items[0].id, "net_amount": Decimal(net)}], reason=DAY_NOTE["reason"])


def test_debit_note_list_detail_and_pdf_routes(india, fake, client_for):
    inv = _ready(india)
    _as_intra_state_gst(india["db"], _qid(india["db"], inv))
    issued = finalize(india, inv)
    note = _debit(india, issued)
    c = client_for(india["maker"])
    listing = c.get(f"{TAX}/debit-notes")
    assert listing.status_code == 200
    item = listing.json()["items"][0]
    assert item["id"] == note.id and item["invoice_number"] == issued.invoice_number and item["customer_name"]
    detail = c.get(f"{TAX}/debit-notes/{note.id}").json()
    assert [s["label"] for s in detail["tax_split"]] == ["CGST", "SGST"] and detail["einvoice"] is None
    assert detail["tax_lines"] and detail["status"] == "ISSUED"
    pdf = c.get(f"{TAX}/debit-notes/{note.id}/pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf" and pdf.content.startswith(b"%PDF")
    text = _text(pdf.content)
    assert note.debit_note_number in text and "CGST 10%" in text and "SGST 10%" in text and "Debit Note" in text


def test_debit_note_pdf_carries_its_irn_when_registered(india, fake, client_for):
    inv = _ready(india)
    issued = finalize(india, inv)
    note = _debit(india, issued)
    from app.modules.tax.einvoice_models import EInvoiceRecord, EInvoiceState
    from datetime import datetime, timezone

    src = india["db"].query(EInvoiceRecord).filter(EInvoiceRecord.document_id == inv.id).one()
    cols = {c.name: getattr(src, c.name) for c in EInvoiceRecord.__table__.columns if c.name != "id"}
    cols.update(document_type="debit_note", document_id=note.id, irn="f" * 64, ack_no="112233445566",
                state=EInvoiceState.REGISTERED, created_at=datetime.now(timezone.utc))
    india["db"].add(EInvoiceRecord(**cols))
    india["db"].commit()
    pdf = client_for(india["maker"]).get(f"{TAX}/debit-notes/{note.id}/pdf")
    text = _text(pdf.content)
    assert "e-Invoice (IRP)" in text and ("f" * 64) in text.replace("\n", "") and "112233445566" in text


def test_debit_note_and_invoice_pdf_are_organization_scoped(india, fake, client_for, db_session):
    inv = _ready(india)
    issued = finalize(india, inv)
    note = _debit(india, issued)
    other = make_organization(db_session, code="R212X", name="Other tenant")
    intruder = _user(db_session, "r212x@example.com", UserRole.ORG_ADMIN, other.id)
    c = client_for(intruder)
    assert c.get(f"{TAX}/debit-notes").json()["items"] == []
    assert c.get(f"{TAX}/debit-notes/{note.id}").status_code == 404
    assert c.get(f"{TAX}/debit-notes/{note.id}/pdf").status_code == 404
    assert c.get(f"{TAX}/invoices/{issued.id}/pdf").status_code == 404


def test_the_invoice_pdf_route_and_role_gate(india, fake, client_for):
    inv = _ready(india)
    issued = finalize(india, inv)
    ok = client_for(india["maker"]).get(f"{TAX}/invoices/{issued.id}/pdf")
    assert ok.status_code == 200 and ok.content.startswith(b"%PDF")
    auditor = _user(india["db"], "r212aud@example.com", UserRole.AUDITOR, india["org"].id)
    assert client_for(auditor).get(f"{TAX}/debit-notes").status_code == 403
    assert client_for(auditor).get(f"{TAX}/invoices/{issued.id}/pdf").status_code == 403


def test_debit_tax_lines_feed_the_split(india, fake):
    inv = _ready(india)
    issued = finalize(india, inv)
    note = _debit(india, issued)
    t = DebitNoteTaxLine.__table__
    _relabel(india["db"], t, t.c.debit_note_id == note.id, component_code="IN-IGST")
    split = statutory.debit_note_tax_split(india["db"], india["org"].id, note.id)
    assert [(e["label"], e["tax_amount"]) for e in split] == [("IGST", Decimal("10.00"))]
    assert statutory.debit_note_tax_split(india["db"], india["org"].id + 999, note.id) == []
