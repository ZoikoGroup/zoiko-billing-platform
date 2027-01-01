"""Australian tax invoices, quotations and credit notes (28 Dec 2026): the items of GST Act s 29-70(1) (AU-10) and the ATO
page (AU-03) are printed, and an invoice missing one the pilot needs is not issued. Synthetic data; see
docs/tax-implementation/AU_TAX_INVOICE_CHECK.md. Nothing here is a statement that the documents are compliant."""
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import InvoiceItem, InvoiceStatus
from app.modules.billing.services import au_gst_document as au, uk_vat_document as docs
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.pdf_service import generate_credit_note_pdf, generate_invoice_pdf, generate_quote_pdf
from tests.conftest import make_customer, make_invoice, make_organization, make_quotation, make_quotation_item
from tests.test_uk_vat_documents import _config, _text

D = Decimal
ABN, PRINTED = "51824753556", "ABN 51 824 753 556"
BUYER_ABN, BUYER_PRINTED = "53004085616", "ABN 53 004 085 616"


def world(db, code, *, abn=ABN, gst=10, net="100", buyer=None, description="Software subscription", **config):
    org = make_organization(db, code=code)
    cfg = _config(db, org.id, **{"company_name": "Kangaroo Apps Pty Ltd", "country": "Australia", "address_line1": "1 George St",
                                 "city": "Sydney", "postal_code": "2000", "base_currency": "AUD",
                                 "business_registration_number": abn, **config})
    cust = make_customer(db, org.id, code=f"{code}-C", currency="AUD")
    for k, v in {"billing_address": "2 Collins St, Melbourne", "tax_id": BUYER_ABN, **(buyer or {})}.items():
        setattr(cust, k, v)
    net, tax = D(net), (D(net) * gst / 100).quantize(D("0.01"))
    inv = make_invoice(db, org.id, cust.id, status=InvoiceStatus.DRAFT, invoice_number=f"{code}-1", currency="AUD")
    db.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1, description=description, quantity=1,
                       unit_price=net, tax_percentage=D(gst), tax_amount=tax, total=net + tax))
    inv.issue_date, inv.tax_date = date(2026, 12, 2), date(2026, 12, 1)
    inv.subtotal, inv.tax_amount, inv.total_amount, inv.balance_due, inv.paid_amount = net, tax, net + tax, net + tax, D(0)
    db.commit()
    db.refresh(inv)
    return SimpleNamespace(org=org, cfg=cfg, cust=cust, inv=inv)


def automatic(db, s, *, abn=None, registered=ABN, valid_from=date(2026, 1, 1), valid_to=None):
    """Put the seller on automatic (governed) Australian GST, registered under its ABN. Set directly: the switch-on itself is
    tested elsewhere."""
    from app.modules.tax.enums import EntityTaxRegime
    from app.modules.tax.legal_entity_service import LegalEntityService
    from app.modules.tax.models import EntityTaxRegistration
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition
    from app.modules.tax.registry_seed import seed_registry

    e = LegalEntityService(db).ensure_default_entity(s.org.id)
    e.country_code, e.primary_tax_id, e.tax_regime = "AU", abn, EntityTaxRegime.GOVERNED
    s.inv.seller_entity_id = e.id
    if registered:
        seed_registry(db)
        db.add(EntityTaxRegistration(
            organization_id=s.org.id, seller_entity_id=e.id, registration_number=registered, valid_from=valid_from,
            valid_to=valid_to, created_at=datetime(2026, 1, 1),
            jurisdiction_id=db.query(TaxJurisdiction).filter_by(code="AU").one().id,
            tax_type_id=db.query(TaxTypeDefinition).filter_by(code="GST").one().id))
    db.commit()
    return s


def warning(db, s):
    return InvoiceService(db).tax_invoice_warning(s.inv)


def refused(db, s):
    with pytest.raises(BadRequestException) as err:
        InvoiceService(db).finalize_invoice(s.inv.id, s.org.id, 1)
    db.rollback()
    db.refresh(s.inv)
    assert s.inv.status == InvoiceStatus.DRAFT
    return err.value.message


def issue(db, s):
    return InvoiceService(db).finalize_invoice(s.inv.id, s.org.id, 1)


# ── before issue ─────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("abn", [None, "12345678901", "5182475355"])
def test_automatic_gst_is_not_invoiced_without_a_valid_abn(db_session, abn):
    s = automatic(db_session, world(db_session, "AUI1", abn=abn))
    assert refused(db_session, s) == au.MISSING_ABN
    assert warning(db_session, s) == au.MISSING_ABN + ". It can't be issued until this is fixed."
    s.cfg.business_registration_number = "51 824 753 556"
    db_session.commit()
    assert warning(db_session, s) is None


@pytest.mark.parametrize("registration", [
    {"registered": BUYER_ABN}, {"registered": None}, {"valid_from": date(2026, 12, 2)}, {"valid_to": date(2026, 12, 1)}])
def test_automatic_gst_is_not_invoiced_under_an_abn_that_is_not_registered_on_the_tax_date(db_session, registration):
    """Tax Lead decision, 29 Dec 2026. The tax date is 1 December: another ABN, no registration, one that starts the day
    after, one that has just ended."""
    s = automatic(db_session, world(db_session, "AUG1"), abn=ABN, **registration)
    assert refused(db_session, s) == au.WRONG_ABN
    assert warning(db_session, s) == au.WRONG_ABN + ". It can't be issued until this is fixed."


def test_the_registered_abn_is_compared_by_its_digits(db_session):
    s = automatic(db_session, world(db_session, "AUG2"), abn="51 824 753 556", registered="51-824-753-556")
    assert warning(db_session, s) is None            # issued for real in test_au_pilot_evidence


@pytest.mark.parametrize("on_automatic", [True, False])
def test_a_company_without_an_address_is_warned_and_can_still_issue(db_session, on_automatic):
    """Tax Lead decision, 29 Dec 2026: the Act asks for the seller's identity and ABN, not its address."""
    s = world(db_session, "AUG3", address_line1=None, city=None, postal_code=None)
    if on_automatic:
        automatic(db_session, s, abn=ABN)
    assert warning(db_session, s) == au.MISSING_ADDRESS + ". You can still issue it."
    if not on_automatic:                             # automatic GST is issued for real in test_au_pilot_evidence
        assert issue(db_session, s).status == InvoiceStatus.SENT


@pytest.mark.parametrize("missing", ["abn", "description"])
def test_a_company_that_types_its_tax_is_warned_and_can_still_issue(db_session, missing):
    """Tax Lead decision C1: deploying never stops an existing customer from invoicing."""
    s = world(db_session, f"AUM{missing[:1].upper()}", **({"abn": None} if missing == "abn" else {"description": " "}))
    message = au.MISSING_ABN if missing == "abn" else au.MISSING_DESCRIPTION
    assert warning(db_session, s) == message + ". You can still issue it."
    assert issue(db_session, s).status == InvoiceStatus.SENT
    db_session.refresh(s.inv)
    assert warning(db_session, s) == message + "."
    s.inv.status = InvoiceStatus.PAID
    assert warning(db_session, s) is None


def test_the_invoice_page_carries_the_warning_and_lists_do_not(db_session):
    from app.modules.billing.schemas import InvoiceResponse

    s = world(db_session, "AUW2", abn=None)
    assert InvoiceResponse.model_validate(s.inv).tax_invoice_warning is None
    s.inv.tax_invoice_warning = warning(db_session, s)
    assert "ABN" in InvoiceResponse.model_validate(s.inv).tax_invoice_warning


def test_emailing_a_draft_is_refused_the_same_way(db_session):
    s = automatic(db_session, world(db_session, "AUI2", abn=None, buyer={"email": "buyer@example.test"}))
    with pytest.raises(BadRequestException) as err:
        InvoiceService(db_session).send_invoice_via_email(s.inv.id, s.org.id, 1)
    assert err.value.message == au.MISSING_ABN


def test_a_line_without_a_description_is_refused(db_session):
    assert refused(db_session, automatic(db_session, world(db_session, "AUI3", description=" "))) == au.MISSING_DESCRIPTION


def test_a_buyer_must_be_named_or_have_an_abn_from_one_thousand_dollars(db_session):
    s = world(db_session, "AUI4", net="1000")
    nameless = SimpleNamespace(id=None, display_name=" ", company_name="", tax_id=None)
    check = lambda c: au.missing_particular(db_session, s.org.id, s.inv, c, s.cfg)          # noqa: E731
    assert check(nameless) == au.MISSING_BUYER
    nameless.tax_id = BUYER_ABN
    assert check(nameless) is None and check(s.cust) is None
    s.inv.total_amount = D("999.99")
    nameless.tax_id = None
    assert check(nameless) is None


@pytest.mark.parametrize("kind", ["not_a_gst_seller", "other_country"])
def test_other_sellers_are_not_blocked(db_session, kind):
    s = world(db_session, f"AUO{kind[:1].upper()}", abn=None, gst=0 if kind == "not_a_gst_seller" else 10,
              **({} if kind == "not_a_gst_seller" else {"country": "India"}))
    assert warning(db_session, s) is None
    assert issue(db_session, s).status == InvoiceStatus.SENT


# ── printed ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_tax_invoice_shows_every_item(db_session):
    s = world(db_session, "AUP1", net="1000")
    t = _text(generate_invoice_pdf(s.inv, s.cust, s.inv.items, s.cfg, db_session))
    flat = " ".join(t.split())
    for item in ("TAX INVOICE", "Kangaroo Apps Pty Ltd", PRINTED, "02-12-2026", "Software subscription", "GST rate", "10%",
                 "Subtotal excluding GST", "1,100.00", "100.00", BUYER_PRINTED):
        assert item in flat, item
    assert "VAT" not in t and "GSTIN" not in t and "Tax point" not in t


def test_without_gst_it_is_an_invoice_not_a_tax_invoice(db_session):
    s = world(db_session, "AUP2", gst=0, gst_number=ABN)
    t = _text(generate_invoice_pdf(s.inv, s.cust, s.inv.items, s.cfg, db_session))
    assert "TAX INVOICE" not in t and "INVOICE" in t and PRINTED in t and "No GST is charged on this invoice." in t


def test_the_quotation_and_the_credit_note_use_gst_and_the_abn(db_session):
    s = world(db_session, "AUP3", gst_number=ABN)
    q = make_quotation(db_session, s.org.id, s.cust.id, currency="AUD", quote_number="AUP3-Q")
    q.issue_date, q.created_at = date(2026, 12, 2), datetime(2026, 12, 2)
    qi = make_quotation_item(db_session, s.org.id, q.id, description="Software subscription", unit_price="100.00",
                             total_amount="110.00")
    qi.tax_percentage, qi.tax_amount = D(10), D(10)
    q.subtotal, q.tax_amount, q.total_amount = D(100), D(10), D(110)
    db_session.commit()
    t = _text(generate_quote_pdf(q, s.cust, [qi], s.cfg, db_session))
    assert PRINTED in t and BUYER_PRINTED in t and "GST" in t and "110.00" in t and "VAT" not in t and "GSTIN" not in t
    assert "Tax Invoice" not in t and "HSN" not in t and "Total incl. GST" in t

    note = SimpleNamespace(id=1, organization_id=s.org.id, invoice_id=s.inv.id, currency="AUD", credit_note_type="adjustment",
                           status="issued", issue_date=date(2026, 12, 20), reason="Goodwill", subtotal=D(50), tax_amount=D(5),
                           discount_amount=D(0), total_amount=D(55), credit_note_number="CN-AU-1", seller_entity_id=None)
    t = _text(generate_credit_note_pdf(note, s.cust, s.cfg, db=db_session))
    assert PRINTED in t and "GST credited" in t and "VAT" not in t and s.inv.invoice_number in t


def credit_text(db, s, *, tax=5, number="CN-AU-9"):
    note = SimpleNamespace(id=1, organization_id=s.org.id, invoice_id=s.inv.id, currency="AUD", credit_note_type="adjustment",
                           status="issued", issue_date=date(2026, 12, 20), reason="Goodwill", subtotal=D(50), tax_amount=D(tax),
                           discount_amount=D(0), total_amount=D(50 + tax), credit_note_number=number, seller_entity_id=None)
    return _text(generate_credit_note_pdf(note, s.cust, s.cfg, db=db))


def test_a_credit_note_that_adjusts_gst_is_an_adjustment_note_with_every_required_item(db_session):
    """AU-19 (F2022L01272) s 4(1)(a)-(g), p.2; Tax Lead decision C5."""
    s = world(db_session, "AUC1", net="1000", gst_number=ABN)
    t = credit_text(db_session, s)
    lines = [line.strip() for line in t.splitlines()]
    assert lines[lines.index("Adjustment Note") + 1] == "Credit note CN-AU-9"          # (a), and our own number under it
    assert "Credit Note" not in t
    flat = " ".join(t.split())
    for item in ("GST credited AUD 5.00",                                              # (a) the effect, (f) the GST
                 "Kangaroo Apps Pty Ltd", PRINTED,                                     # (b)
                 s.cust.display_name or s.cust.company_name, BUYER_PRINTED,            # (c)
                 "Issue Date 20-12-2026",                                       # (d)
                 "Goodwill",                                                           # (e)
                 "Total credited AUD 55.00",                                           # (g)
                 f"Against invoice {s.inv.invoice_number} dated"):
        assert item in flat, item


def test_a_credit_note_that_adjusts_no_gst_stays_a_credit_note(db_session):
    s = world(db_session, "AUC2", gst=0, gst_number=ABN)                               # a sale with no GST
    t = credit_text(db_session, s, tax=0)
    assert "Credit Note CN-AU-9" in t and "Adjustment Note" not in t and PRINTED in t


def test_a_seller_without_an_abn_never_issues_an_adjustment_note(db_session):
    s = world(db_session, "AUC3", abn=None)
    t = credit_text(db_session, s)
    assert "Credit Note CN-AU-9" in t and "Adjustment Note" not in t


def test_the_public_page_gets_the_australian_words(db_session):
    s = world(db_session, "AUW1")
    issue(db_session, s)
    db_session.refresh(s.inv)
    payload = {"items": [{} for _ in s.inv.items]}
    out = InvoiceService(db_session)._with_uk_vat(payload, s.inv, list(s.inv.items), s.cfg, lambda v: f"{D(v):.2f}", str)
    assert out["uk_vat_layout"] is False and out["seller_vat_number"] is None          # the UK keys stay UK-only
    assert (out["tax_layout"], out["tax_word"], out["document_title"]) == ("AU", "GST", "Tax Invoice")
    assert out["seller_tax_number"] == PRINTED and out["buyer_tax_lines"] == [BUYER_PRINTED]
    assert out["items"][0]["tax_rate_label"] == "10%" and out["total_excluding_tax"] == "100.00"


# ── numbers ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_another_companys_abn_is_never_printed(db_session):
    """The billing configuration speaks for the default company only: a second Australian company has its own ABN or none."""
    from app.modules.tax.legal_entity_service import LegalEntityService

    s = world(db_session, "AUN1")
    second = LegalEntityService(db_session).create_entity(s.org.id, 1, entity_code="AU2", legal_name="Second Pty Ltd",
                                                          country_code="AU")
    from app.modules.tax.enums import EntityTaxRegime

    second.tax_regime = EntityTaxRegime.GOVERNED
    s.inv.seller_entity_id = second.id
    db_session.commit()
    seller = docs.seller(db_session, s.org.id, s.inv, s.cfg)
    assert seller.is_au and seller.vat_number is None and refused(db_session, s) == au.MISSING_ABN


def test_numbers_are_labelled_by_what_they_are():
    lines = lambda **k: au.buyer_lines(None, None, SimpleNamespace(**k))                    # noqa: E731
    assert lines(gst_number=BUYER_ABN, tax_id=BUYER_ABN) == [BUYER_PRINTED]                   # once
    assert lines(gst_number="29ABCDE1234F1Z5") == ["GSTIN: 29ABCDE1234F1Z5"]
    assert lines(gst_number="123", tax_id="X9") == ["GST No. 123", "Tax ID: X9"]
