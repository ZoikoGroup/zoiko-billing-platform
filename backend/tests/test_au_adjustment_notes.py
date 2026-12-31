"""Tax Lead decisions C6 and C7 (28 Dec 2026), from AU-19 (F2022L01272) s 4(1).

C6: an Australian credit note that adjusts GST needs a brief reason: refused on automatic GST, a warning on manual tax.
C7: a debit note that adds GST is an "Adjustment Note" with "Debit note ..." under it, and needs a brief reason too."""
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.debit_note_models import DebitNote, DocumentNumberSeries
from app.modules.billing.models import CreditNoteStatus, CreditNoteType
from app.modules.billing.services import au_gst_document as au
from app.modules.billing.services.credit_note_flow import flow_for
from app.modules.billing.services.credit_note_service import CreditNoteService
from app.modules.billing.services.pdf_service import generate_credit_note_pdf, generate_debit_note_pdf
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.tax.enums import RateKind
from app.modules.tax.governed_credit_service import GovernedCreditService
from app.modules.tax.governed_debit_service import GovernedDebitService
from tests.test_au_b5_digital_pack import ABN, issued, v3, w  # noqa: F401  (fixtures)
from tests.test_au_tax_invoice import world
from tests.test_tax_phase3b_packs import draft, issue, quote
from tests.test_tax_treatments import rate_row
from tests.test_uk_vat_documents import _text

D = Decimal
REASON = "Service not delivered"


@pytest.fixture(autouse=True)
def quiet(monkeypatch, fixed_fx_rate):
    monkeypatch.setattr(CreditNoteService, "_send_email_best_effort", lambda self, *a, **k: {})


def credit(v3, inv, reason):  # noqa: F811
    lines = [{"invoice_item_id": inv.items[0].id, "fraction": "0.5"}]
    return GovernedCreditService(v3["db"]).create(v3["org"].id, v3["maker"].id, inv.id, lines=lines, reason=reason)


def debit(v3, inv, reason=REASON, nets=("50.00",)):  # noqa: F811
    lines = [{"invoice_item_id": i.id, "net_amount": n} for i, n in zip(inv.items, nets)]
    return GovernedDebitService(v3["db"]).create(v3["org"].id, v3["maker"].id, inv.id, lines=lines, reason=reason)


def pdf_text(v3, note):  # noqa: F811
    cfg = BillingConfigurationService(v3["db"]).get_configuration(v3["org"].id)
    return _text(generate_debit_note_pdf(note, v3["sydney"], cfg, db=v3["db"]))


@pytest.mark.parametrize("reason,ok", [(None, False), ("", False), ("  ", False), ("x", False), ("cancelled", False),
                                       ("- 12", False), ("Price corrected", True), (REASON, True)])
def test_a_brief_reason_is_at_least_two_words(reason, ok):
    assert au.is_brief_reason(reason) is ok


# ── C6: credit notes ─────────────────────────────────────────────────────────────────────────────────────────────

def test_automatic_gst_credit_note_is_blocked_until_a_reason_is_given(v3, issued):  # noqa: F811
    svc, org, checker = CreditNoteService(v3["db"]), v3["org"].id, v3["checker"].id
    cn = credit(v3, issued, None)
    assert svc.adjustment_note_warning(cn) == au.MISSING_REASON + " It can't be approved or issued until a reason is added."
    with pytest.raises(BadRequestException) as err:
        svc.approve_credit_note(cn.id, org, checker, reason="checked and agreed")
    for part in (cn.credit_note_number, "reason is missing or too short", "(at least two words), e.g. 'Price corrected'",
                 "Australian adjustment notes must show it.", "Reject it and give this as the reason"):
        assert part in err.value.message, part                      # what the Finance Approver reads
    assert cn.status == CreditNoteStatus.DRAFT
    svc.update_credit_note(cn.id, org, v3["maker"].id, reason=REASON)
    svc.approve_credit_note(cn.id, org, checker, reason="checked and agreed")
    assert svc.issue_credit_note(cn.id, org, v3["maker"].id).status == CreditNoteStatus.ISSUED
    assert svc.adjustment_note_warning(cn) is None


def test_a_note_approved_earlier_without_a_reason_is_still_refused_at_issue(v3, issued):  # noqa: F811
    cn = credit(v3, issued, None)
    cn.status = CreditNoteStatus.APPROVED
    v3["db"].commit()
    with pytest.raises(BadRequestException, match="short reason.*Void this credit note"):
        CreditNoteService(v3["db"]).issue_credit_note(cn.id, v3["org"].id, v3["maker"].id)
    with pytest.raises(BadRequestException, match="short reason.*Void this credit note"):      # nor in one step
        CreditNoteService(v3["db"]).issue_and_apply(cn.id, v3["org"].id, v3["maker"].id)
    assert cn.status == CreditNoteStatus.APPROVED


def manual_note(db, s, *, tax=5, reason=None):
    cn = CreditNoteService(db).create_credit_note(
        s.org.id, None, s.cust.id, "auto", CreditNoteType.ADJUSTMENT, D(50 + tax), s.inv.issue_date,
        subtotal=D(50), tax_amount=D(tax), invoice_id=s.inv.id, currency="AUD", reason=reason)
    cn.status = CreditNoteStatus.APPROVED
    db.commit()
    return cn


def test_manual_tax_with_an_abn_is_warned_and_can_still_issue(db_session):
    s = world(db_session, "AUR1")
    svc, cn = CreditNoteService(db_session), None
    cn = manual_note(db_session, s)
    assert svc.adjustment_note_warning(cn) == au.MISSING_REASON + " You can still issue it."
    assert svc.issue_credit_note(cn.id, s.org.id, None).status == CreditNoteStatus.ISSUED
    assert svc.adjustment_note_warning(cn) == au.MISSING_REASON
    assert svc.adjustment_note_warning(manual_note(db_session, s, reason=REASON)) is None


@pytest.mark.parametrize("kind", ["no_abn", "no_gst", "other_country"])
def test_no_warning_when_it_is_not_an_adjustment_note(db_session, kind):
    s = world(db_session, "AUR2", **{"no_abn": {"abn": None}, "no_gst": {"gst": 0, "gst_number": ABN},
                                     "other_country": {"country": "India"}}[kind])
    cn = manual_note(db_session, s, tax=0 if kind == "no_gst" else 5)
    svc = CreditNoteService(db_session)
    assert svc.adjustment_note_warning(cn) is None
    assert svc.issue_credit_note(cn.id, s.org.id, None).status == CreditNoteStatus.ISSUED


# ── DEC-2026-12-29-AU-ADJUSTMENT-REASON ──

@pytest.mark.parametrize("note,shown,hidden", [(None, REASON, None), ("One seat removed", "One seat removed", REASON)])
def test_the_adjustment_note_prints_the_customer_note_or_else_the_reason(db_session, note, shown, hidden):
    s = world(db_session, "AUR3")
    cn = manual_note(db_session, s, reason=REASON)
    cn.customer_note = note
    text = " ".join(_text(generate_credit_note_pdf(cn, s.cust, s.cfg, db=db_session)).split())
    assert "Adjustment Note" in text and shown in text and (hidden is None or hidden not in text)
    assert flow_for(db_session, s.org.id, invoice_id=s.inv.id)["reason_is_printed"] is True      # so the form says it


@pytest.mark.parametrize("kind", ["no_abn", "United Kingdom", "India"])
def test_the_form_does_not_say_the_reason_is_printed_when_it_is_not(db_session, kind):
    s = world(db_session, "AUR4", **({"abn": None} if kind == "no_abn" else {"country": kind, "vat_number": "GB123456789"}))
    cn = manual_note(db_session, s, reason=REASON)
    assert flow_for(db_session, s.org.id, invoice_id=s.inv.id)["reason_is_printed"] is False
    assert flow_for(db_session, s.org.id, customer_id=s.cust.id)["reason_is_printed"] is False
    assert REASON not in " ".join(_text(generate_credit_note_pdf(cn, s.cust, s.cfg, db=db_session)).split())


# ── C7: debit notes ──────────────────────────────────────────────────────────────────────────────────────────────

def test_a_debit_note_that_adds_gst_is_an_adjustment_note_with_every_required_item(v3, issued):  # noqa: F811
    note = debit(v3, issued)
    assert note.tax_amount == D("5.00")
    t = pdf_text(v3, note)
    lines = [line.strip() for line in t.splitlines()]
    assert lines[lines.index("Adjustment Note") + 1] == f"Debit note {note.debit_note_number}"
    flat = " ".join(t.split())
    for item in ("ABN 51 824 753 556", "10%", "GST added AUD 5.00", "Total added AUD 55.00", REASON,
                 f"Original invoice {issued.invoice_number}", "Issue Date"):
        assert item in flat, item
    assert "Debit Note" not in t and "VAT" not in t


def test_a_debit_adjustment_note_is_headed_by_the_companys_legal_name_not_the_organizations(v3, issued):  # noqa: F811
    db, company = v3["db"], v3["au"]
    company.legal_name, company.display_name = "Wattle Cloud Pty Ltd", "NA Group"
    cfg = BillingConfigurationService(db).get_configuration(v3["org"].id)
    cfg.company_name, cfg.document_prefs_applied = "NA", True
    db.commit()
    t = pdf_text(v3, debit(v3, issued))
    lines = [line.strip() for line in t.splitlines()]
    assert lines[0] == "Wattle Cloud Pty Ltd" and lines[1] == "1 George Street", lines[:8]
    assert "NA Group" not in t and "NA via" not in t and "NA" not in lines        # heading, seller block and footer


def test_a_debit_note_on_automatic_gst_needs_a_brief_reason_and_uses_no_number(v3, issued):  # noqa: F811
    with pytest.raises(BadRequestException, match="Give a short reason for the adjustment"):
        debit(v3, issued, reason="usage")
    db = v3["db"]
    assert db.query(DebitNote).count() == 0
    assert db.query(DocumentNumberSeries).filter(DocumentNumberSeries.document_type == "debit_note").count() == 0


def test_a_debit_note_without_gst_or_without_an_abn_stays_a_debit_note(v3):  # noqa: F811
    db, aus = v3["db"], v3["aus"]
    rate_row(db, aus["component"], aus["source"], "GST_FREE", "GST_FREE", "0", RateKind.ZERO_RATED)
    db.commit()
    inv = draft(v3, [(v3["FRE"], 100, 1), (v3["DIG"], 100, 1)], buyer=v3["sydney"], currency="AUD", entity=v3["au"])
    quote(v3, inv)
    issue(v3, inv)
    db.refresh(inv)
    free = debit(v3, inv, reason="usage")                              # no GST: the short reason is still accepted
    assert free.tax_amount == 0
    t = pdf_text(v3, free)
    assert f"Debit Note {free.debit_note_number}" in t and "Adjustment Note" not in t
    v3["au"].primary_tax_id = None                                      # before it is issued: a note keeps its details (item 358)
    db.commit()
    taxed = GovernedDebitService(db).create(v3["org"].id, v3["maker"].id, inv.id, reason=REASON,
                                            lines=[{"invoice_item_id": inv.items[1].id, "net_amount": "50.00"}])
    t = pdf_text(v3, taxed)
    assert "Debit Note" in t and "Adjustment Note" not in t


def test_a_debit_note_is_rounded_once_like_the_invoice(v3, issued):  # noqa: F811
    """3 x 33.33 more: 9.999 -> 10.00; rounding each line gives 9.99 (s 9-90(2)(a), Tax Lead decision 1c)."""
    note = debit(v3, issued, nets=("33.33",) * 3)
    assert (note.tax_amount, note.total_amount) == (D("10.00"), D("109.99"))
    assert "GST added AUD 10.00" in " ".join(pdf_text(v3, note).split())


def test_a_held_debit_request_is_refused_before_it_reaches_the_approver(v3, issued, monkeypatch):  # noqa: F811
    from app.core import role_alignment
    from app.modules.tax import router

    monkeypatch.setattr(role_alignment, "must_hold", lambda *a, **k: True)
    data = SimpleNamespace(lines=[SimpleNamespace(model_dump=lambda mode=None: {
        "invoice_item_id": issued.items[0].id, "net_amount": "50.00"})], reason="usage", issue_date=None)
    with pytest.raises(BadRequestException, match="short reason"):
        router._create_or_hold_debit(v3["db"], GovernedDebitService(v3["db"]), v3["org"].id, v3["maker"], issued.id, data,
                                     "debit_note.approval", "debit_note")
